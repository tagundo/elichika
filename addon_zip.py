"""Read the settings text and the files of an add-on ZIP (costume, live, card, tower).

The text is a list of ``name = value`` lines in Python's spelling. The installers used to run it, so
a downloaded add-on could do anything the server can. Here it is only read: text, numbers, None,
True, False, lists, tuples, sets and dicts of such values, names set earlier (or preset by the
installer), and what authors build from them: "a" + "b", f"body.{chara_id}", str(chara_id), 100 * 5,
[1, 2] + [5], list(range(1, 30)). A line that sets nothing ("Author: name") is skipped. Anything else in
a settings text is refused with the file and the line.
"""
import ast
import glob
import json
import lzma
import os
import re
import shutil
import sqlite3
import struct
import threading
import warnings
import zipfile
import zlib

MAX_TEXT = 128 << 10    # one settings text; those of real add-ons have a few hundred letters
MAX_VALUES = 1 << 20    # the letters and values one text can build, and the bytes of all texts of a ZIP
SPARE_BYTES = 64 << 20  # left free on the disk when a ZIP is unpacked
OLD_FOLDER = "assets/data/temp/"  # early installers wanted it in front of every file name; tower still does

UNREADABLE = "{file}, line {line}: “{code}” cannot be read. Only text, numbers and lists can be used there."
ENCODING = "{file} is not saved as UTF-8 text."
TOO_LONG = "{file} is too long for a settings text."
NO_SETTINGS = "No .txt in this ZIP sets {field}."
NO_FILE = "{field}: the ZIP has no file named “{name}”."
DAMAGED = "This ZIP cannot be opened. It is damaged, has a password or uses an unknown compression."
UNPACK = "This ZIP cannot be unpacked: {reason}"
NO_SPACE = "This ZIP needs {need} MB, but only {free} MB are free."
SAME_NAME = "Two files of this ZIP are named “{name}”. Give every file its own name."
TWICE = "{first} and {second} name the same file, “{name}”."
NO_SOUND = "“{name}” is not a sound file (ACB) the game can use."
BAD_TEXT = "{field} must be a text, not {value}."
BAD_WHOLE = "{field} must be a whole number from {low} to {high}, not {value}."
BAD_NUMBER = "{field} must be a number from {low} to {high}, not {value}."
BAD_CHOICE = "{field} must be one of these: {choices}. It is {value}."
BAD_LIST = "{field} must be a list whose entries have {names}."
BAD_NUMBERS = "{field} must be a list of whole numbers."
BAD_NAME = "“{name}”: a file name can only have small letters and numbers here."
BAD_CHART = "“{name}” is not a chart: it needs live_notes with an id and a call_time each."
UNKNOWN = "{field}: the game has no {value}."
SQL_FAILED = "The SQL could not be applied, and nothing was changed: {reason}"
SQL_PARTLY = "The SQL could not be applied to {files}: {reason}. The other databases were changed."
FAILED = "This add-on could not be installed, and nothing was changed ({reason})."
BUSY = "The game data is in use, so nothing was changed. Stop the Elichika server first, then try again."
UNFINISHED = "The disk or the game data failed halfway ({reason}). This add-on is installed only in part; the next installation finishes it first."
TAKEN = "“{name}” is already used by the game or an installed mod. Nothing was installed."


class AddonError(ValueError):
    """A sentence for the user. ``text`` and ``values`` let the admin page translate it."""

    def __init__(self, text, **values):
        super().__init__(text.format(**values))
        self.text, self.values = text, values


def whole(value):
    """5, 5.0 and "5" as 5; None for what is no whole number."""
    try:
        number = int(value) if isinstance(value, (int, float, str)) else None
    except (ValueError, OverflowError):
        return None
    return number if isinstance(value, str) or number == value else None


class _Unreadable(Exception):
    def __init__(self, line):
        self.line = line


def _number(value):
    return isinstance(value, (int, float))


def on_big_stack(function, *arguments):
    """Python's own parser needs the stack of its thread. An app gives a thread 1 MB, and a text of a few KB with
    thousands of nested parts ended the whole app there; with 16 MB it is an error like any other."""
    result = []

    def run():
        try:
            result.append((function(*arguments), None))
        except BaseException as error:
            result.append((None, error))

    before = threading.stack_size(16 << 20)
    try:
        thread = threading.Thread(target=run)
        thread.start()
    finally:
        threading.stack_size(before)
    thread.join()
    value, error = result.pop()
    if error is not None:
        raise error
    return value


class _Room:
    """What a text may still build. Checked before the next part is built, not after the whole line."""

    def __init__(self):
        self.left = MAX_VALUES

    def take(self, amount, node):
        self.left -= amount
        if self.left < 0:
            raise _Unreadable(node.lineno)


def _joined(node, left, right, room):
    """left <operator> right, without a way to build something huge out of a small text."""
    operator = type(node.op)
    if operator is ast.Add and isinstance(left, str) and isinstance(right, str):
        room.take(len(left) + len(right), node)
        result = left + right
    elif operator is ast.Add and type(left) is type(right) and isinstance(left, (list, tuple)):
        room.take(len(left) + len(right), node)
        result = left + right
    elif _number(left) and _number(right):
        try:
            result = {ast.Add: lambda: left + right, ast.Sub: lambda: left - right,
                      ast.Mult: lambda: left * right, ast.Div: lambda: left / right,
                      ast.FloorDiv: lambda: left // right, ast.Mod: lambda: left % right}[operator]()
        except (KeyError, ArithmeticError):
            raise _Unreadable(node.lineno) from None
    else:
        raise _Unreadable(node.lineno)
    if isinstance(result, int) and result.bit_length() > 256:
        raise _Unreadable(node.lineno)
    return result


def _weight(value, limit):
    """How many values and letters ``value`` holds, counted as often as they appear, up to a little over ``limit``."""
    count, todo = 0, [value]
    while todo and count <= limit:
        item = todo.pop()
        count += 1 + (len(item) if isinstance(item, str) else 0)
        if isinstance(item, dict):
            todo += [*item.keys(), *item.values()]
        elif isinstance(item, (list, tuple, set)):
            todo += item
    return count


def _value(node, names, room):
    if isinstance(node, ast.Constant) and (node.value is None or isinstance(node.value, (str, int, float))):
        return node.value
    if isinstance(node, ast.Name) and node.id in names:
        return names[node.id]
    if isinstance(node, (ast.List, ast.Tuple, ast.Set)):
        return {ast.List: list, ast.Tuple: tuple, ast.Set: set}[type(node)](_value(item, names, room) for item in node.elts)
    if isinstance(node, ast.Dict) and None not in node.keys:
        return {_value(key, names, room): _value(value, names, room) for key, value in zip(node.keys, node.values)}
    if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
        value = _value(node.operand, names, room)
        if _number(value):
            return -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.BinOp):
        return _joined(node, _value(node.left, names, room), _value(node.right, names, room), room)
    if isinstance(node, ast.JoinedStr):
        parts = [part.value if isinstance(part, ast.Constant) else _value(part.value, names, room)
                 for part in node.values
                 if isinstance(part, ast.Constant) or part.conversion == -1 and part.format_spec is None]
        if len(parts) == len(node.values) and all(isinstance(part, str) or _number(part) for part in parts):
            parts = [str(part) for part in parts]
            room.take(sum(map(len, parts)), node)
            return "".join(parts)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("str", "int")
            and node.func.id not in names and len(node.args) == 1 and not node.keywords):
        value = _value(node.args[0], names, room)
        if isinstance(value, str) or _number(value):
            return str(value) if node.func.id == "str" else int(value)
    if (isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in ("range", "list", "tuple")
            and node.func.id not in names and 1 <= len(node.args) <= 3 and not node.keywords):
        parts = [_value(item, names, room) for item in node.args]
        if node.func.id == "range":
            numbers = range(*parts)
            room.take(len(numbers), node)
            return list(numbers)
        if len(parts) == 1 and isinstance(parts[0], (list, tuple)):
            return {"list": list, "tuple": tuple}[node.func.id](parts[0])
    raise _Unreadable(node.lineno)


def _assign(target, value, names, found):
    """Returns the value, for its weight."""
    if isinstance(target, ast.Name):
        names[target.id] = found[target.id] = value
    elif (isinstance(target, (ast.Tuple, ast.List)) and isinstance(value, (tuple, list))
            and len(target.elts) == len(value)):
        for item, part in zip(target.elts, value):
            _assign(item, part, names, found)
    else:
        raise _Unreadable(target.lineno)
    return value


def _sets_nothing(node, names, settings_known):
    """Words that Python takes for code ("Author: name", "www.example.com", "Enjoy"), and an unknown name that gets
    another unknown one. Nothing is lost without them; a line with a call or an import is never among them."""
    if isinstance(node, ast.Expr):
        words, targets = node.value, []
    elif isinstance(node, ast.AnnAssign) and node.value is None:
        words, targets = node.annotation, [node.target]
    elif isinstance(node, ast.Assign) and settings_known:
        words, targets = node.value, node.targets
    else:
        return False
    return (all(isinstance(target, ast.Name) and target.id not in names for target in targets)
            and all(isinstance(part, (ast.Name, ast.Attribute, ast.Constant, ast.Tuple, ast.expr_context))
                    for part in ast.walk(words)))


def _statement(node, names, found, room):
    if isinstance(node, ast.Assign):
        value = _value(node.value, names, room)
        for target in node.targets:
            _assign(target, value, names, found)
        return value
    if isinstance(node, ast.AnnAssign) and node.value is not None:
        return _assign(node.target, _value(node.value, names, room), names, found)
    if isinstance(node, ast.AugAssign) and isinstance(node.target, ast.Name) and node.target.id in names:
        value = _joined(node, names[node.target.id], _value(node.value, names, room), room)
        return _assign(node.target, value, names, found)
    if not (isinstance(node, ast.Pass) or isinstance(node, ast.Expr) and (
            isinstance(node.value, ast.Constant)  # a comment written as a text
            or isinstance(node.value, ast.Call) and isinstance(node.value.func, ast.Name)
            and node.value.func.id == "print")):  # skipped, never run
        raise _Unreadable(node.lineno)


def _decoded(raw):
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16")
    return raw.decode("utf-8-sig")


def parse_settings(raw, file="modinstall.txt", names=None, log=None):
    """{name: value} of one settings text (bytes or str). ``names`` can be used in it and is extended."""
    if len(raw) > MAX_TEXT:
        raise AddonError(TOO_LONG, file=file)
    return on_big_stack(_parse_settings, raw, file, {} if names is None else names, log or (lambda line: None))


def _parse_settings(raw, file, names, log):
    found, room, settings_known = {}, _Room(), bool(names)
    try:
        text = raw if isinstance(raw, str) else _decoded(raw)
    except UnicodeDecodeError:
        raise AddonError(ENCODING, file=file) from None
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    lines = text.split("\n")

    def quoted(line):
        return lines[min(line, len(lines)) - 1].strip().replace("\0", " ")[:80]

    try:
        with warnings.catch_warnings():
            warnings.simplefilter("ignore")  # "C:\mods" is a text like any other
            tree = ast.parse(text)
        for node in tree.body:
            try:
                room.take(_weight(_statement(node, names, found, room), room.left), node)  # a = [a, a], and again
            except (ValueError, OverflowError, TypeError):  # int("x"), {[]: 1}
                raise _Unreadable(node.lineno) from None
            except _Unreadable:
                if not _sets_nothing(node, names, settings_known):
                    raise
                log(f"{file}, line {node.lineno}: “{quoted(node.lineno)}” sets nothing and was skipped.")
    except _Unreadable as error:
        line, cause = error.line, None
    except SyntaxError as error:
        line, cause = error.lineno or 1, error
    except (ValueError, RecursionError, MemoryError) as error:  # NUL bytes, thousands of brackets
        line, cause = 1, error
    else:
        return found
    # ``cause``: Python cannot read the text either, so it is no settings text or a broken one.
    raise AddonError(UNREADABLE, file=file, line=line, code=quoted(line)) from cause


def _sets(raw, fields):
    """Whether a text that cannot be read has a line that sets one of ``fields``."""
    pattern = rb"(?m)^[^\w\n]*(?:" + b"|".join(re.escape(name.encode()) for name in fields) + rb")[^\w\n]*="
    return re.search(pattern, raw.replace(b"\0", b"").replace(b"\r", b"\n")) is not None


def read_settings(archive, defaults, required, names=None, log=print):
    """The settings of an open add-on ZIP: ``defaults`` with what its .txt files set, in their order.

    A .txt without settings (a readme) is ignored, as before. ``names``: more names a text can use.
    """
    names = {**(names or {}), **defaults}
    values, broken, room = dict(defaults), None, MAX_VALUES
    fields = {*defaults, *required}
    for info in archive.infolist():
        path = info.filename.split("/")
        if not path[-1].lower().endswith(".txt") or path[0] == "__MACOSX" or path[-1].startswith("._"):
            continue
        with archive.open(info) as stream:
            raw = stream.read(min(MAX_TEXT, room) + 1)
        if len(raw) > min(MAX_TEXT, room):
            if _sets(raw, fields):
                broken = broken or AddonError(TOO_LONG, file=info.filename)
            log(TOO_LONG.format(file=info.filename))
            continue
        room -= len(raw)
        try:
            found = parse_settings(raw, info.filename, names, log)
        except AddonError as error:
            if _sets(raw, fields):
                if error.__cause__ is None and error.text is UNREADABLE:
                    raise  # a settings text with a line that would have been run
                broken = broken or error
            log(f"Ignored {info.filename}: it is no settings text.")
            continue
        values.update((name, value) for name, value in found.items() if name in fields)
    for field in required:
        if values.get(field) in (None, ""):
            raise broken or AddonError(NO_SETTINGS, field=field)
    return values


def unpack(archive, folder):
    """Unpack into ``folder`` when it fits. zipfile itself keeps every name inside and makes no links."""
    os.makedirs(folder, exist_ok=True)
    need = sum(info.file_size for info in archive.infolist())
    free = shutil.disk_usage(os.path.abspath(folder)).free
    if need + SPARE_BYTES > free:
        raise AddonError(NO_SPACE, need=(need + SPARE_BYTES) >> 20, free=free >> 20)
    try:
        archive.extractall(folder)
    except OSError as error:  # a file and a folder of one name, a name of 300 letters
        raise AddonError(UNPACK, reason=error.strerror or error) from error


def member(folder, name, field):
    """The path of an unpacked file that a settings text names; never one outside ``folder``."""
    if name in (None, ""):
        raise AddonError(NO_SETTINGS, field=field)
    path = os.path.join(folder, str(name))
    outside = not isinstance(name, str) or re.search(r"[\\\0]|^/|^[A-Za-z]:|(^|/)\.\.(/|$)", name)
    if outside or not os.path.isfile(path):
        raise AddonError(NO_FILE, field=field, name=name)
    return path


def load_addon(path, folder, defaults, required, files, names=None, log=print, unused=lambda values: (), shared=()):
    """Read and unpack one add-on. Returns its settings; every file they name is in ``folder``.

    ``unused(values)``: those of ``files`` this add-on does not need. Authors leave such lines in from a template, so
    what they name can be missing. ``shared``: those of ``files`` that can name one file together.
    """
    shutil.rmtree(folder, ignore_errors=True)
    try:
        with zipfile.ZipFile(path) as archive:
            values = read_settings(archive, defaults, required, names, log)
            unpack(archive, folder)
    except AddonError:
        raise
    except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, ValueError, zlib.error, lzma.LZMAError, struct.error):
        raise AddonError(DAMAGED) from None
    for field in unused(values):
        if values.get(field):
            log(f"{field} is not used for this add-on and was ignored.")
        values[field] = ""
    used = {}
    for field in files:
        name = values[field] = "" if values.get(field) is None else values[field]
        if isinstance(name, str):
            values[field] = name = name.removeprefix("./").removeprefix(OLD_FOLDER)
        if name != "":
            first = used.setdefault(os.path.normpath(member(folder, name, field)), field)
            if first != field and field not in shared:
                raise AddonError(TWICE, first=first, second=field, name=name)
    return values


# ---- values: the databases take any value, but the server stops at its start when a number is a text or too large.
# A kind gets (field, value) and returns what is written, or refuses with the name of the field.

LARGEST = (1 << 31) - 1  # the server reads 32-bit numbers


def _shown(value):
    shown = repr(value)
    return shown if len(shown) <= 40 else shown[:40] + "…"


def text(field, value):
    if value is None:
        return ""
    if isinstance(value, (str, int, float)):
        words = str(value)
        if not re.search("[\ud800-\udfff]", words):  # half of a character pair cannot be written
            return words
    raise AddonError(BAD_TEXT, field=field, value=_shown(value))


def number(low=0, high=LARGEST, optional=False):
    def kind(field, value):
        if optional and value is None:
            return None
        result = whole(value)
        if result is None or not low <= result <= high:
            raise AddonError(BAD_WHOLE, field=field, low=low, high=high, value=_shown(value))
        return result
    return kind


def amount(low, high):
    """A number that can have a fraction."""
    def kind(field, value):
        if not _number(value) or not low <= value <= high:
            raise AddonError(BAD_NUMBER, field=field, low=low, high=high, value=_shown(value))
        return value
    return kind


def choice(*options, optional=False):
    def kind(field, value):
        if optional and value is None:
            return None
        for found in (value, whole(value)):
            if isinstance(found, (str, int)) and found in options:
                return found
        raise AddonError(BAD_CHOICE, field=field, choices=", ".join(map(str, options)), value=_shown(value))
    return kind


def numbers(field, value):
    if isinstance(value, (list, tuple, set)):
        return [number()(field, item) for item in value]
    raise AddonError(BAD_NUMBERS, field=field)


def entries(kinds, optional=True):
    """A list of dicts with at least the keys of ``kinds``, or of tuples in their order."""
    def kind(field, value):
        if optional and value is None:
            return None
        refused = AddonError(BAD_LIST, field=field, names=", ".join(kinds))
        if not isinstance(value, (list, tuple)):
            raise refused
        result = []
        for item in value:
            if isinstance(item, (list, tuple)):
                item = dict(zip(kinds, item))
            if not isinstance(item, dict) or not kinds.keys() <= item.keys():
                raise refused
            result.append({name: check(f"{field} {name}", item[name]) for name, check in kinds.items()})
        return result
    return kind


def checked(values, kinds):
    """``values`` with every field of ``kinds`` as the databases and the server expect it."""
    return {**values, **{field: kind(field, values[field]) for field, kind in kinds.items()}}


def _found(path, query, *values):
    connection = sqlite3.connect(path)
    try:
        return connection.execute(query, values).fetchone()
    finally:
        connection.close()


def check_known(field, value, paths, table, column, shown=None):
    """Refuse a value that none of the databases has. Returns the paths of those that have it."""
    having = [path for path in paths if _found(path, f"SELECT 1 FROM {table} WHERE {column}=?", value)]
    if not having:
        raise AddonError(UNKNOWN, field=field, value=shown or f"{column} {value}")
    return having


def check_free(field, value, paths, table, column):
    """Refuse an ID or name that the game or a mod uses already."""
    if value is not None and any(_found(path, f"SELECT 1 FROM {table} WHERE {column}=?", value) for path in paths):
        raise AddonError(TAKEN, name=f"{field} {value}".strip())


def pack_name(file):
    """The pack name of a file: the game only takes small letters and numbers."""
    name = os.path.splitext(os.path.basename(file))[0]
    if not name.isalnum() or not name.islower():
        raise AddonError(BAD_NAME, name=os.path.basename(file))
    return name


def read_chart(path):
    try:
        with open(path, encoding="utf-8-sig") as source:
            chart = json.load(source)
        if chart["live_notes"] and all(whole(note[key]) is not None for note in chart["live_notes"]
                                       for key in ("id", "call_time")):
            return chart
    except (ValueError, KeyError, TypeError, RecursionError):
        pass
    raise AddonError(BAD_CHART, name=os.path.basename(path))


def acb_sheet_name(path):
    """The cue sheet name of a sound file, as the installers have always found it."""
    with open(path, "rb") as sound:
        sound.seek(1438)
        name, end, _ = sound.read(1024).partition(b"\0")
    try:
        if end:
            return name.decode("utf-8")
    except UnicodeDecodeError:
        pass
    raise AddonError(NO_SOUND, name=os.path.basename(path))


def check_new_packs(names, catalogs=None):
    """Refuse pack names that would replace a file of the game or of another mod. Call it before writing."""
    seen = set()
    for name in names:
        if name in seen:
            raise AddonError(SAME_NAME, name=name)
        seen.add(name)
    marks = ",".join("?" * len(seen))
    for catalog in sorted(glob.glob("assets/db/*/asset_?_*.db")) if catalogs is None else catalogs:
        connection = sqlite3.connect(catalog)
        try:
            taken = connection.execute(f"SELECT pack_name FROM m_asset_pack WHERE pack_name IN ({marks})",
                                       sorted(seen)).fetchone()
        finally:
            connection.close()
        if taken:
            raise AddonError(TAKEN, name=taken[0])
