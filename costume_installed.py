"""Installed costumes and the two games: which game has which version, and adding one that is missing.

Both games share the list of costumes, but each has catalogs of its own, four of them. A costume works in a
game when every model that came with it has a row in that game's catalogs, and a file made for that game. The
header of a file says for which game it was made, because earlier installers also registered the wrong one.

The rows of an added version are those of the other game with another file: paths, links to the face and the
shaders, and the list of downloads are the same in both games. Works in the folder of the server.

Run directly, it makes the installed costumes work in both games (menu of Termux).
"""
from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import sqlite3
import tempfile
import zlib

import addon_store
import sifac_ios_pack as packs
import unity_platforms
from unity_platforms import CannotFit, other

PLACES = [("gl", "en"), ("gl", "ko"), ("gl", "zh"), ("jp", "ja")]
MASTERS = {region: f"assets/db/{region}/masterdata.db" for region in ("gl", "jp")}
DICTIONARIES = {language: f"assets/db/{region}/dictionary_{language}_k.db" for region, language in PLACES}
MODEL = "SELECT pack_name,head,size,key1,key2 FROM member_model WHERE asset_path=?"
LINKS = "SELECT dependency FROM member_model_dependency WHERE asset_path=?"


def catalog(platform, place):
    return f"assets/db/{place[0]}/asset_{platform[0]}_{place[1]}.db"


CATALOGS = [catalog(platform, place) for place in PLACES for platform in unity_platforms.NUMBERS]


def readable():
    return all(map(os.path.isfile, (*CATALOGS, *MASTERS.values())))


@contextmanager
def reading():
    """query(database, sql, *values) -> rows, without writing anything."""
    connections = {}

    def query(path, sql, *values):
        if path not in connections:
            # The iOS app gives a relative path only to functions that open files.
            connections[path] = sqlite3.connect(Path(os.path.abspath(path)).as_uri() + "?mode=ro", uri=True)
        return connections[path].execute(sql, values).fetchall()
    try:
        yield query
    finally:
        for connection in connections.values():
            connection.close()


def writing(path, sql, *values):
    """The same in the transaction of addon_store."""
    with addon_store.database(path) as connection:
        return connection.execute(sql, values).fetchall()


# ---- files

def _once(function):
    """Read a file once, as long as it does not change."""
    known = {}

    def cached(path):
        info = os.stat(path)
        key = path, info.st_size, info.st_mtime_ns
        if key not in known:
            known[key] = function(path)
        return known[key]
    return cached


made_for = _once(unity_platforms.platform_of)


@_once
def _check(path):
    with open(path, "rb") as stream:
        return f"{zlib.crc32(stream.read()):08x}"


find = addon_store.find_pack


def added(row):
    """Whether an installer wrote the row: the packs of the game are encrypted with keys (reset._ADDED_KEYS)."""
    return row is not None and int(row[3] or 0) == int(row[4] or 0) == 0


def condition(row, platform):
    """"missing", "game" (a pack of the game), "lost" (its file is gone), "good", or "wrong" (made for the other game)."""
    if row is None:
        return "missing"
    if not added(row):
        return "game"
    path = find(row[0])
    if path is None or os.path.getsize(path) < int(row[1] or 0) + int(row[2] or 0):
        return "lost"
    return "good" if int(row[1] or 0) or made_for(path) == platform else "wrong"


# ---- costumes

class Suit:
    """One costume of the list, with the models it names in each region."""

    def __init__(self, number, member, key, picture):
        self.id, self.member, self.key, self.picture, self.roots, self.scene = number, member, key, picture, {}, {}
        self.made_from = None  # see same()


def suits(query, where="1", *values):
    """{number: Suit} of the costumes for which the condition on m_suit holds. The unmasked model of Rina counts as one of hers."""
    found = {}
    for region, master in MASTERS.items():
        views = {}
        if query(master, "SELECT 1 FROM sqlite_master WHERE name='m_suit_view'"):
            for number, model in query(master, "SELECT suit_master_id,model_asset_path FROM m_suit_view ORDER BY view_status DESC"):
                views.setdefault(number, []).append(model)
        for number, member, key, picture, model in query(
                master, f"SELECT id,member_m_id,name,thumbnail_image_asset_path,model_asset_path FROM m_suit WHERE {where}", *values):
            suit = found.setdefault(number, Suit(number, member, key, picture))
            suit.roots[region] = list(dict.fromkeys(path for path in [model, *views.get(number, ())] if path))
    from costume_management import scene_models
    for number, paths in scene_models().items():
        if number in found:
            suit = found[number]
            suit.scene = paths
            suit.roots = {region: list(dict.fromkeys(roots + paths.get(region, []))) for region, roots in suit.roots.items()}
    return found


def models(suit, place, query):
    """{path: {platform: row or None}} of the models that came with the costume: its own and its private face."""
    found, todo = {}, list(suit.roots.get(place[0], ()))
    while todo:
        path = todo.pop(0)
        if path in found:
            continue
        rows = {platform: next(iter(query(catalog(platform, place), MODEL, path)), None) for platform in unity_platforms.NUMBERS}
        if any(map(added, rows.values())):
            found[path] = rows
            todo += [linked for platform in rows for linked, in query(catalog(platform, place), LINKS, path)]
    return found


def name(suit, language=None):
    """The name of the costume in the page's language."""
    first = {"ko": "gl/dictionary_ko_k", "ja": "jp/dictionary_ja_k"}.get(str(language or "")[:2].lower(), "gl/dictionary_en_k")
    with reading() as query:
        # The costume of a card has the name of the awakened card, which many authors leave empty.
        for key in (str(suit.key).removeprefix("k."), f"card_name_{suit.id}"):
            for file in (first, "gl/dictionary_en_k", "jp/dictionary_ja_k"):
                try:
                    for text, in query(f"assets/db/{file}.db", "SELECT message FROM m_dictionary WHERE id=?", key):
                        if text:
                            return text
                except sqlite3.Error:
                    pass
    return str(suit.id)


# ---- the same costume

class _Head(packs.Bundle):
    """Reads without unpacking a whole LZMA block."""

    def read(self, offset, size):
        packed = self.blocks[self.find(offset)][2] & 63 == 1
        return super().peek(offset, size) if packed else super().read(offset, size)


@_once
def _kinds(path):
    """How many objects of each kind a file has. Takes a few milliseconds."""
    try:
        with open(path, "rb") as stream:
            return Counter(file.kind(number) for file in _Head(packs.Source(stream)).files() for number in file.objects)
    except unity_platforms._errors():
        return None


def _same_file(path, row, faces):
    """Whether an installed pack is the file or another version of it; None when nobody can say."""
    pack, _, size, *_ = row
    if pack.startswith(_check(path)) and int(size) == os.path.getsize(path):
        return True  # also when the installed file is gone
    installed = find(pack)
    if installed is None:
        return None
    if _kinds(installed) != _kinds(path):
        return False
    try:
        return unity_platforms.same_costume(installed, path, faces=faces)
    except CannotFit:
        return False


FACE = "costume_facedynamic_file"


def _parts(suit, place, query):
    """{role: (path, {platform: row})} of a costume from an ordinary ZIP; {} for others."""
    rows, roots = models(suit, place, query), suit.roots.get(place[0], ())
    faces = [path for path in rows if path not in roots]
    if not rows or len(roots) > 2 or len(faces) > 1 or any(path not in rows for path in roots):
        return {}
    parts = dict(zip(unity_platforms.ROLES, roots)) | ({FACE: faces[0]} if faces else {})
    return {role: (path, rows[path]) for role, path in parts.items()}


def _faces(parts, files, platform):
    """The private faces of an installed costume and of a ZIP, whose names a tool chose."""
    face = parts[FACE][1][platform] if FACE in parts else None
    return find(face[0]) if added(face) else None, files.get(FACE, {}).get(platform)


def _is(parts, files, own):
    """Whether an installed costume has the files. Each is compared with the installed one for its own game, and with
    the other game's where nobody can say: that one is missing, or it was converted."""
    if not parts or parts.keys() != files.keys():
        return False
    for platform in own:
        faces = _faces(parts, files, platform)
        for role, (_, rows) in parts.items():
            if platform not in files[role]:
                continue  # a ZIP with a private face for one game only
            verdict = None
            for row in (rows[platform], rows[other(platform)]):
                if verdict is None and added(row):
                    verdict = _same_file(files[role][platform], row, faces)
            if not verdict:
                return False
    return True


def _made_from(parts, files, convert):
    """The game from whose file of a ZIP both installed versions are, when the user had the other one of the ZIP made anew;
    or None. The other version still has the file name of the ZIP."""
    if not parts or parts.keys() != files.keys() or any(len(found) < 2 for found in files.values()):
        return None
    for source in unity_platforms.NUMBERS:
        target, made = other(source), 0
        for role, (_, rows) in parts.items():
            mine, wanted = files[role][source], files[role][target]
            if not all(map(added, rows.values())) or not _same_file(mine, rows[source], _faces(parts, files, source)):
                break
            if _same_file(wanted, rows[target], _faces(parts, files, target)):
                continue
            there = find(rows[target][0])
            if there is None or rows[target][0][8:] != Path(wanted).stem[8:]:
                break
            try:
                new = convert(Path(mine).read_bytes(), target, Path(wanted).read_bytes())
            except CannotFit:
                break
            if not unity_platforms.same_content(new, Path(there).read_bytes()):
                break
            made += 1
        else:
            if made:
                return source
    return None


def same(member, files, own, named=None, convert=None):
    """The installed costume of the member with the same files, or None. Content decides, not the names.

    `files` are {role: {platform: path}}, `own` the games whose files are the author's. With `named` only a costume
    with this English name counts. Costumes with a record of their installation do not: clones, and those with a
    private face, are copies on purpose. The costume of a card does not either: only the Japanese game has it, and
    only players with the card. Of a ZIP with two different models one version can have been made from the other with
    `convert(model, game, the ZIP's own model for it)`; `made_from` of the costume then names the game of that model.
    """
    from costume_management import recorded_suits
    skip = recorded_suits()
    with reading() as query:
        for suit in sorted(suits(query, "member_m_id=?", member).values(), key=lambda suit: suit.id):
            if suit.id in skip or is_card(suit, query) or named is not None and name(suit) != named:
                continue
            parts = [_parts(suit, place, query) for place in (PLACES[0], PLACES[-1])]
            if not any(_is(found, files, own) for found in parts):
                suit.made_from = next(filter(None, (convert and _made_from(found, files, convert) for found in parts)), None)
                if suit.made_from is None:
                    continue
            for region in MASTERS:  # rest() adds it to the list of a game that lacks it
                suit.roots.setdefault(region, next(iter(suit.roots.values())))
            return suit
    return None


def rest(suit, names):
    """What an installation that ended halfway did not write: the costume in the list of one game, its name, its owners
    and its list of downloads. `names` are {language: name}. Returns whether anything was missing."""
    from costume_scene_installer import _display
    changes = Changes()
    for region, master in MASTERS.items():
        twin = MASTERS["jp" if region == "gl" else "gl"]
        if not writing(master, "SELECT 1 FROM m_suit WHERE id=?", suit.id):
            with addon_store.database(master) as connection:
                order = _display(connection, suit.member)
            for row in _rows(twin, "m_suit", "id", suit.id):
                changes.insert(master, "m_suit", {**row, "display_order": order})
            for row in _rows(twin, "m_suit_view", "suit_master_id", suit.id) if len(suit.roots[region]) > 1 else ():
                changes.insert(master, "m_suit_view", row)
    key = str(suit.key).removeprefix("k.")
    for language, path in DICTIONARIES.items():
        if not writing(path, "SELECT 1 FROM m_dictionary WHERE id=?", key):
            changes.insert(path, "m_dictionary", {"id": key, "message": names[language] or (f"suit:{suit.id}" if language == "en" else "")})
    if not writing("userdata.db", "SELECT 1 FROM u_suit WHERE suit_master_id=?", suit.id):
        for user, in writing("userdata.db", "SELECT user_id FROM u_status"):
            changes.insert("userdata.db", "u_suit", {"user_id": user, "suit_master_id": suit.id, "is_new": 0})
    package = f"suit:{suit.id}"
    for place in PLACES:
        for platform in unity_platforms.NUMBERS:
            own = catalog(platform, place)
            rows = [rows[platform] for rows in models(suit, place, writing).values() if added(rows[platform])]
            if rows and not writing(own, "SELECT 1 FROM m_asset_package_mapping WHERE package_key=?", package):
                for pack, _, size, *_ in rows:
                    changes.insert(own, "m_asset_package_mapping", {"package_key": package, "pack_name": pack, "file_size": size,
                                                                    "metapack_name": None, "metapack_offset": 0, "category": 3})
                _version(own, package, changes)
    return bool(changes)


def lacking(suit, files, replace=False):
    """{(path, platform): (role, condition)} of the models of an installed costume that need the file of a ZIP.
    `replace`: the user wants to have these files, whatever is installed."""
    found = {}
    with reading() as query:
        for place in PLACES:
            for role, (path, rows) in _parts(suit, place, query).items():
                for platform, file in files.get(role, {}).items():
                    state = condition(rows[platform], platform)
                    if state in ("missing", "wrong", "lost") or (
                            replace and state == "good" and _same_file(file, rows[platform], (None, None)) is not True):
                        found[path, platform] = role, state
    return found


def works_in(suit):
    """The games that have a file of their own for each of its models. Without the private face a game shows the normal one,
    but it cannot use that of the other game."""
    with reading() as query:
        return tuple(platform for platform in unity_platforms.NUMBERS if all(
            condition(rows[platform], platform) in ("good", "game", *(() if path in suit.roots[place[0]] else ("missing",)))
            for place in PLACES for path, rows in models(suit, place, query).items()))


def verdict(suit, notes):
    """What to say about a costume after it was completed, as far as that was possible. `notes` are those of make()."""
    whole = len(works_in(suit)) == 2
    with reading() as query:
        card = [{"kind": "card"}] if is_card(suit, query) else []
    return [{"kind": "finished"}] * whole + [note for note in notes if note["kind"] in (
        {"face"} if whole else unity_platforms.ONLY | {"face"})] + card


def has_picture(suit, pack):
    """Sees the rows that wait for commit(), too."""
    return any(writing(path, "SELECT 1 FROM texture WHERE asset_path=? AND pack_name=?", suit.picture, pack) for path in CATALOGS)


# ---- another version of an installed costume

def pack_name(plain, stored):
    """A name that follows from the content, so the same version made twice is the same file."""
    return f"{zlib.crc32(plain):08x}v{hashlib.sha256(stored).hexdigest()[:22]}"


class Missing:
    """What a costume needs to work in both games: files that are there already, and files to make from the other game's.
    `card`: the pictures and sounds of its card that a game lacks, {game: [(table, row of the other game)]}."""

    def __init__(self, suit):
        self.suit, self.there, self.make, self.lost, self.card = suit, {}, {}, False, {}

    def __bool__(self):
        return bool(self.there or self.make or self.card)

    def games(self):
        return {platform for _, platform in (*self.there, *self.make)} | self.card.keys()


CARD_PICTURES = """SELECT image_asset_path FROM m_card_appearance WHERE card_m_id=:card UNION SELECT thumbnail_asset_path FROM m_card_appearance WHERE card_m_id=:card
    UNION SELECT still_thumbnail_asset_path FROM m_card_appearance WHERE card_m_id=:card UNION SELECT d.asset_path FROM m_card_appearance a
    JOIN m_card_trimming_live_deck d ON d.id=a.live_deck_asset_path_id WHERE a.card_m_id=:card"""
CARD_SOUNDS = "SELECT active_skill_voice_path FROM m_card WHERE id=:card UNION SELECT voice FROM m_gacha_card_performance WHERE card_master_id=:card"


def is_card(suit, query):
    """Whether the costume came with an added card, which only the Japanese game has. The game's own cards are in both."""
    return bool(query(MASTERS["jp"], "SELECT 1 FROM m_suit WHERE id=? AND CAST(suit_release_route AS INTEGER)=1", suit.id)) and not query(
        MASTERS["gl"], "SELECT 1 FROM m_suit WHERE id=?", suit.id)


def _card(suit, query):
    """Missing.card. Earlier installers added a card to the Android game alone; its pictures and sounds are the same files
    for both games."""
    place, found = PLACES[-1], {}
    if not is_card(suit, query):
        return found
    names = {table: [name for name, in query(MASTERS[place[0]], sql.replace(":card", str(int(suit.id)))) if name]
             for table, sql in (("texture", CARD_PICTURES), ("m_asset_sound", CARD_SOUNDS))}
    for target in unity_platforms.NUMBERS:
        own, twin = catalog(target, place), catalog(other(target), place)
        for table, column, keys in (("texture", "asset_path", "key1,key2"), ("m_asset_sound", "sheet_name", "0,0")):
            for name in names[table]:
                row = query(twin, f"SELECT {keys} FROM {table} WHERE {column}=?", name)
                if row and not any(int(key or 0) for key in row[0]) and not query(own, f"SELECT 1 FROM {table} WHERE {column}=?", name):
                    found.setdefault(target, []).append((table, column, name))
    return found


def _write_card(suit, changes):
    place = PLACES[-1]
    for target, rows in _card(suit, writing).items():
        own, twin = catalog(target, place), catalog(other(target), place)
        for table, column, name in rows:
            for row in _rows(twin, table, column, name):
                changes.insert(own, table, row)
                for pack in filter(None, (row.get(field) for field in ("pack_name", "acb_pack_name", "awb_pack_name"))):
                    _register(own, pack, changes)
                    _in_main(own, twin, pack, changes)
        _version(own, "main", changes)


def missing(suit, query):
    """Missing of one costume. Nothing is unpacked but headers."""
    result, files = Missing(suit), {}
    for place in PLACES:
        found = models(suit, place, query)
        roots = [found[path] for path in suit.roots.get(place[0], ()) if path in found]
        # With a shared board, the face and what it uses can have names of their own in each game.
        separate = suit.scene and all(all(rows.values()) for rows in roots)
        for path, rows in found.items():
            if separate and path not in suit.roots[place[0]] and not all(rows.values()):
                rows = {platform: row for platform, row in rows.items() if row}
            for platform, row in rows.items():
                files.setdefault(path, {}).setdefault(platform, set()).add(row)
    for path, rows in files.items():
        whole = {}
        for platform, found in rows.items():
            for row in found:
                if condition(row, platform) in ("good", "wrong") and not int(row[1] or 0):
                    whole.setdefault(made_for(find(row[0])), (row[0], int(row[2])))
        for platform, found in rows.items():
            states = {condition(row, platform) for row in found}
            if states <= {"good", "game"}:
                continue
            if platform in whole:
                result.there[path, platform] = whole[platform]
            elif whole:
                result.make[path, platform] = whole.get(other(platform)) or whole[None]
            elif "lost" in states:
                result.lost = True
    result.card = _card(suit, query)
    if not (result.there or result.make):
        for place in PLACES:
            key = f"suit:{suit.id}"
            having = [platform for platform in unity_platforms.NUMBERS
                      if query(catalog(platform, place), "SELECT 1 FROM m_asset_package WHERE package_key=?", key)]
            if len(having) == 1:  # the rows of another costume with the same model were completed before
                result.there.update({(path, other(having[0])): (row[0], int(row[2])) for path, rows in models(suit, place, query).items()
                                     for row in [rows[other(having[0])]] if added(row)})
    return result


_whole = None, []  # the state of the catalogs, and what gaps() found then
_hopeless = set()  # [(pack, game)] for which this device cannot make a version; nobody has to be asked about it again
HOPELESS = ".costume-management/one-game-packs.json"  # the same for a later start, where the file itself is the reason
RULES = 1  # what is written there counts until unity_platforms can do more


def _device():
    """What decides which files can be converted, besides the file."""
    return [RULES, *(unity_platforms._have(module) for module in ("UnityPy", "PIL", "texture2ddecoder"))]


def hopeless():
    try:
        with open(HOPELESS, encoding="utf-8") as source:
            noted = json.load(source)
        if noted["device"] == _device():
            return _hopeless | {tuple(entry) for entry in noted["packs"]}
    except (OSError, ValueError, KeyError, TypeError):
        pass
    return _hopeless


def _give_up(pack, game):
    _hopeless.add((pack, game))
    os.makedirs(os.path.dirname(HOPELESS), exist_ok=True)
    with open(HOPELESS + ".tmp", "w", encoding="utf-8") as out:
        json.dump({"device": _device(), "packs": sorted(hopeless())}, out)
    os.replace(HOPELESS + ".tmp", HOPELESS)


def gaps(again=False):
    """[Missing] of all installed costumes that do not work in both games, but can, or whose files are gone.

    Takes a few milliseconds for each costume that was added, and nothing while the catalogs stay as they are.
    `again` looks at the files anew.
    """
    global _whole
    if not readable():
        return []  # the server was not started yet
    state = [(path, os.stat(path).st_size, os.stat(path).st_mtime_ns) for path in (*CATALOGS, *MASTERS.values())]
    if again or _whole[0] != state:
        found = []
        with reading() as query:
            own = {path for database in CATALOGS for path, in query(
                database, "SELECT asset_path FROM member_model WHERE CAST(key1 AS INTEGER)=0 AND CAST(key2 AS INTEGER)=0")}
            for number, suit in sorted(suits(query).items()):
                if any(path in own for roots in suit.roots.values() for path in roots):
                    needed = missing(suit, query)
                    if needed or needed.lost:
                        found.append(needed)
        _whole = state, found
    known = hopeless()
    return [needed for needed in _whole[1] if needed.lost or needed.games() - {
        game for (_, game), (pack, _) in needed.make.items() if (pack, game) in known}]


def make(needed, folder, original, *, room=None, done=None):
    """Convert what is missing: ({(path, platform): (pack name, size)}, {pack name: (file, folder for it)}, notes).

    The files wait in `folder`. A game for which one of the models cannot be made gets none of them. `done` is a
    dictionary for several calls, because costumes can share a model.
    """
    new, files, notes, failed, done, sizes = dict(needed.there), {}, [], set(), {} if done is None else done, Counter()
    for pack, size, target in {(pack, size, target) for (_, target), (pack, size) in needed.make.items()}:
        sizes[target] += size  # what is missing is said once for the whole costume
    for (path, target), (pack, size) in sorted(needed.make.items()):
        if target in failed:
            continue
        try:
            if (pack, target) not in done:
                unity_platforms._fits(sizes[target], room, other(target))
                source, draft = find(pack), Path(folder, secrets.token_hex(8))
                notes += _convert(source, draft, target, original)
                stored = draft.read_bytes()
                name = pack_name(packs.crypt(stored), stored)
                os.replace(draft, Path(folder, name))
                done[pack, target] = name, len(stored), (str(Path(folder, name)), os.path.dirname(source))
            name, size, files[name] = done[pack, target]
            new[path, target] = name, size
        except CannotFit as error:
            failed.add(target)
            if error.reason not in ("original", "space"):
                _give_up(pack, target)
            whole = all((root, target) not in needed.make for roots in needed.suit.roots.values() for root in roots)
            notes.append({"kind": "face", "B": target} if whole else unity_platforms._why_not(error, target))
    new = {key: value for key, value in new.items() if key[1] not in failed}
    used = {pack for pack, _ in new.values()}
    return new, {pack: place for pack, place in files.items() if pack in used}, notes


def _convert(source, draft, target, original):
    try:
        return unity_platforms.convert_stored(source, draft, target)[2]
    except CannotFit as error:
        if error.reason not in ("shader", "unread") or original is None:
            raise
        problem = error
    try:
        found = original(source, target)
    except (OSError, sqlite3.Error) as error:
        raise CannotFit("original", name=problem.note["name"], A=other(target), B=target) from error
    if not found:
        raise problem
    return unity_platforms.convert_stored(source, draft, target, native=found)[2]


class Changes(list):
    """What was written, as (kind, database, table, row before, row after): the record of the installation needs it."""

    def insert(self, path, table, row):
        writing(path, f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' * len(row))})", *row.values())
        self.append(("insert", path, table, None, row))

    def update(self, path, table, row, **values):
        where = " AND ".join(f"{column} IS ?" for column in row)
        writing(path, f"UPDATE {table} SET {','.join(column + '=?' for column in values)} WHERE {where}", *values.values(), *row.values())
        self.append(("update", path, table, row, {**row, **values}))

    def delete(self, path, table, row):
        writing(path, f"DELETE FROM {table} WHERE {' AND '.join(f'{column} IS ?' for column in row)}", *row.values())
        self.append(("delete", path, table, row, None))


def _rows(path, table, column, value):
    with addon_store.database(path) as connection:
        cursor = connection.execute(f"SELECT * FROM {table} WHERE {column}=?", (value,))
        names = [field[0] for field in cursor.description]
        return [dict(zip(names, row)) for row in cursor]


def write(suit, new):
    """The rows of `new` {(path, platform): (pack name, size)}, in the transaction of addon_store. Returns Changes."""
    changes = Changes()
    for place in PLACES:
        for target in unity_platforms.NUMBERS:
            found = models(suit, place, writing)
            wanted = {path: new[path, target] for path in found if (path, target) in new}
            if wanted:
                _write(suit, found, wanted, catalog(target, place), catalog(other(target), place), target, changes)
    _write_card(suit, changes)
    return changes


def _write(suit, found, wanted, own, twin, target, changes):
    replaced, fresh = {}, set()
    for path, (pack, size) in wanted.items():
        row = found[path][target]
        if row is None:
            changes.insert(own, "member_model", {**_rows(twin, "member_model", "asset_path", path)[0],
                                                 "pack_name": pack, "head": 0, "size": size, "key1": 0, "key2": 0})
            fresh.add(path)
        elif (row[0], int(row[2])) != (pack, size):
            changes.update(own, "member_model", _rows(own, "member_model", "asset_path", path)[0], pack_name=pack, head=0, size=size)
            replaced[row[0]] = pack, size
        _register(own, pack, changes)
    for path in found:
        links, others = ({linked for linked, in writing(database, LINKS, path)} for database in (own, twin))
        # A link to a face that this game lacked until now takes the place of the one to the normal face.
        if path in fresh or (others - links) & fresh:
            for row in _rows(twin, "member_model_dependency", "asset_path", path):
                if row["dependency"] not in links:
                    changes.insert(own, "member_model_dependency", row)
            for row in _rows(own, "member_model_dependency", "asset_path", path):
                if row["dependency"] not in others:
                    changes.delete(own, "member_model_dependency", row)
    _picture(suit, own, twin, changes)
    _downloads(suit, found, wanted, own, twin, target, replaced, changes)
    for pack in replaced:
        if not any(writing(own, f"SELECT 1 FROM {table} WHERE pack_name=?", pack) for table in ("member_model", "texture", "m_asset_package_mapping")):
            for row in _rows(own, "m_asset_pack", "pack_name", pack):
                changes.delete(own, "m_asset_pack", row)


def _register(own, pack, changes):
    if not writing(own, "SELECT 1 FROM m_asset_pack WHERE pack_name=?", pack):
        changes.insert(own, "m_asset_pack", {"pack_name": pack, "auto_delete": 0})


def _version(own, key, changes):
    """A new version makes the game look at the list of downloads again."""
    (count,), = writing(own, "SELECT count(*) FROM m_asset_package_mapping WHERE package_key=?", key)
    values = {"version": hashlib.sha1(secrets.token_bytes(20)).hexdigest(), "pack_num": count}
    rows = _rows(own, "m_asset_package", "package_key", key)
    if rows:
        changes.update(own, "m_asset_package", rows[0], **values)
    else:
        changes.insert(own, "m_asset_package", {"package_key": key, **values})


def _picture(suit, own, twin, changes):
    """The picture in the lists is one file for both games."""
    if writing(own, "SELECT 1 FROM texture WHERE asset_path=?", suit.picture):
        return
    for row in _rows(twin, "texture", "asset_path", suit.picture):
        if int(row["key1"] or 0) or int(row["key2"] or 0):
            continue
        changes.insert(own, "texture", row)
        _register(own, row["pack_name"], changes)
        if _in_main(own, twin, row["pack_name"], changes):
            _version(own, "main", changes)


def _in_main(own, twin, pack, changes):
    """The game downloads such a file with its first download."""
    rows = [row for row in _rows(twin, "m_asset_package_mapping", "pack_name", pack) if row["package_key"] == "main"]
    if rows and not writing(own, "SELECT 1 FROM m_asset_package_mapping WHERE package_key='main' AND pack_name=?", pack):
        changes.insert(own, "m_asset_package_mapping", rows[0])
        return True
    return False


def _downloads(suit, found, wanted, own, twin, target, replaced, changes):
    key = f"suit:{suit.id}"
    rows, changed = _rows(own, "m_asset_package_mapping", "package_key", key), False
    there = {row["pack_name"] for row in rows}
    for row in rows:
        if row["pack_name"] in replaced:
            pack, size = replaced[row["pack_name"]]
            changes.delete(own, "m_asset_package_mapping", row)
            if pack not in there:
                changes.insert(own, "m_asset_package_mapping", {**row, "pack_name": pack, "file_size": size})
                there.add(pack)
            changed = True
    packs_of_twin = {row[0]: path for path, versions in found.items() for row in [versions[other(target)]] if row}
    for row in _rows(twin, "m_asset_package_mapping", "package_key", key):
        path = packs_of_twin.get(row["pack_name"])
        if path in wanted:
            row = {**row, "pack_name": wanted[path][0], "file_size": wanted[path][1]}
        elif path is not None:
            continue  # its row is there already
        elif not rows:
            row = _counterpart(row, own, twin)
        else:
            continue
        if row and row["pack_name"] not in there:
            changes.insert(own, "m_asset_package_mapping", row)
            there.add(row["pack_name"])
            changed = True
    if changed or there and not writing(own, "SELECT 1 FROM m_asset_package WHERE package_key=?", key):
        _version(own, key, changes)


def _counterpart(row, own, twin):
    """The same download for the other game. A pack of the game has another name there, a picture has not."""
    for table in ("member_model", "shader"):
        for path, in writing(twin, f"SELECT asset_path FROM {table} WHERE pack_name=?", row["pack_name"]):
            for pack, in writing(own, f"SELECT pack_name FROM {table} WHERE asset_path=?", path):
                for mapping in _rows(own, "m_asset_package_mapping", "pack_name", pack):
                    return {**mapping, "package_key": row["package_key"]}
            return None
    return row


def put(suit, new, files, picture=None):
    """Store the files and write the rows of one costume, all or nothing. Returns the games it was added to.

    `files` are {pack name: (file, folder)}, `picture` (pack name, size) takes the place of a lost one. The record of the
    installation, if there is one, gets the rows and files, too, so that Remove Costume finds them.
    """
    import costume_management

    root = os.getcwd()
    costume_management.finish_versions(root)  # what an interrupted run left
    try:
        stored = []
        for pack, (file, folder) in files.items():
            target = os.path.join(folder, pack)
            if os.path.isfile(file):  # or another costume with this model brought it already
                addon_store.store_file(target, source=file)
            stored.append(target)
        changes = write(suit, new)
        if picture:
            write_picture(suit, *picture, changes)
        costume_management.plan_versions(suit.id, changes, stored, root)
        addon_store.commit()
    finally:
        addon_store.undo()
        costume_management.finish_versions(root)
    roots = {path for paths in suit.roots.values() for path in paths}
    return [target for target in unity_platforms.NUMBERS if any((path, target) in new for path in roots)]


def picture_lost(suit, query):
    return any(added((None, None, None, *keys)) and find(pack) is None for path in CATALOGS
               for pack, *keys in query(path, "SELECT pack_name,key1,key2 FROM texture WHERE asset_path=?", suit.picture))


def write_picture(suit, pack, size, changes):
    """Name another file as the picture of the costume where its own one is gone. The same ZIP can bring another one,
    because the picture is made from the model by some versions of the app."""
    for own in CATALOGS:
        for row in _rows(own, "texture", "asset_path", suit.picture):
            old = row["pack_name"]
            if int(row["key1"] or 0) or int(row["key2"] or 0) or old == pack or find(old):
                continue
            changes.update(own, "texture", row, pack_name=pack, size=size)
            _register(own, pack, changes)
            for mapping in _rows(own, "m_asset_package_mapping", "pack_name", old):
                key = mapping["package_key"]
                changes.delete(own, "m_asset_package_mapping", mapping)
                if not writing(own, "SELECT 1 FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?", key, pack):
                    changes.insert(own, "m_asset_package_mapping", {**mapping, "pack_name": pack, "file_size": size})
                _version(own, key, changes)
            for unused in _rows(own, "m_asset_pack", "pack_name", old):
                changes.delete(own, "m_asset_pack", unused)


def complete(suit, original, *, before=lambda: None):
    """Make what one installed costume lacks and add it: (games it was added to, notes). The server is stopped, and
    `before` is called before anything is written."""
    with reading() as query:
        needed = missing(suit, query)
    os.makedirs(addon_store.WORK, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=addon_store.WORK) as folder:
        new, files, notes = make(needed, folder, original)
        if new or needed.card:
            before()
        return (put(suit, new, files) if new or needed.card else []), notes


def gone(suit):
    """Whether a file of the costume is no longer on this device, as after the Clear Pack Cache of earlier versions."""
    with reading() as query:
        return picture_lost(suit, query) or any(
            condition(row, platform) == "lost" for place in PLACES for rows in models(suit, place, query).values() for platform, row in rows.items())


def renew(suit, plan, paths, before):
    """Give a costume with a record the files of `plan`, which were made from its ZIP once more. They have other names each
    time, so its rows name them from now on. `paths`: {model of the plan: the installed one it replaces}."""
    new, picture = {}, None
    for item in plan.rows:
        row, platform = item["row"], "ios" if "/asset_i_" in item["db"] else "android"
        if item["table"] == "member_model" and row["asset_path"] in paths:
            new[paths[row["asset_path"]], platform] = row["pack_name"], row["size"]
        elif item["table"] == "texture":
            picture = row["pack_name"], row["size"]
    with reading() as query:
        picture = picture if picture_lost(suit, query) else None
    wanted, files = {pack for pack, _ in (*new.values(), *filter(None, [picture]))}, {}
    os.makedirs(addon_store.WORK, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=addon_store.WORK) as folder:
        for value in plan.files.values():
            name = Path(value["path"]).name
            if name in wanted:
                Path(folder, name).write_bytes(value["data"])
                files[name] = os.path.join(folder, name), str(Path(value["path"]).parent)
        before()
        put(suit, new, files, picture)


def installed_again(digest, root):
    """(record, Suit) of the costume that was installed from the ZIP with this SHA-256 and is still in the lists, or None."""
    import costume_management
    with reading() as query:
        for receipt in costume_management.find_packages(digest, root):
            for suit in suits(query, "id=?", receipt["suit_ids"][0]).values():
                return receipt, suit
    return None


def again(root, digest, do_backup, rebuild, wish=None, differences=list):
    """The same ZIP once more, for installers that keep a record: what its costume lacks is added to it. None when it has
    to be installed anew, because it is not in the lists any more or cannot be repaired.

    `wish`: the game whose model of the ZIP the user wants for both. `rebuild(receipt, suit, wish, before)` makes the files
    from the ZIP and puts them in where they are gone or differ; it returns notes. `differences()` are the notes about the
    two models of the ZIP.
    """
    import costume_management
    import costume_prepare
    costume_management.finish_versions(root)
    if Path(root) != Path.cwd().resolve():
        return None
    receipt, suit = installed_again(digest, root) or (None, None)
    if suit is None:
        return None
    done, notes, said, saved, title = (), [], [], [], name(suit, costume_prepare.language())

    def before():
        if do_backup and not saved:
            saved.append(back_up())
    with costume_prepare.session() as versions:
        lost = gone(suit)
        if lost or wish:
            notes += rebuild(receipt, suit, wish, before)
        if lost:
            said.append({"kind": "restored", "name": title})
        with reading() as query:
            lacks = missing(suit, query)
        if lacks:
            done, more = complete(suit, versions.original, before=before)
            notes += more
    if gone(suit) or not works_in(suit):
        return None
    said = said or [{"kind": "added", "B": platform, "name": title} for platform in done]
    changed = bool(said) or any(note["kind"] == "remade" for note in notes)
    if not changed:
        source = receipt["source"].get("made_from")
        said = [{"kind": "installed" if len(works_in(suit)) == 2 else "known", "name": title}]
        said += [{"kind": "made_before", "A": source, "B": other(source)}] if source else differences()
    return {"installed": changed, "suit_id": suit.id, "notes": said + notes, "platforms": works_in(suit),
            "receipt_path": str(Path(root, ".costume-management/receipts", receipt["install_id"] + ".json"))}


def back_up():
    import database_backup
    if not database_backup.backup_database_files():
        raise RuntimeError("Backup failed; nothing was changed.")


def main():
    import costume_management
    import costume_prepare
    language = costume_prepare.language()

    def say(*kinds, **values):
        print("\n".join(unity_platforms.text(kind, language, **values) for kind in kinds))
    costume_management.finish_versions()
    found = gaps()
    lost = [name(needed.suit, language) for needed in found if needed.lost and not needed]
    found = [needed for needed in found if needed]
    if lost:
        say("gone", name=lost)
    if not found:
        return say("all_both")
    say("repair", n=len(found))
    print("\n".join("- " + name(needed.suit, language) for needed in found))
    if input(unity_platforms.text("repair_button", language) + "? (y/n): ").strip().lower() not in ("y", "yes"):
        return None
    if input("would you like backup database? (y/n): ").strip().lower() == "y":
        back_up()
    addon_store.alone()
    with costume_prepare.session(language=language) as versions:
        for needed in found:
            notes = verdict(needed.suit, complete(needed.suit, versions.original)[1])
            print(f"{name(needed.suit, language)}: {unity_platforms.sentence(notes, language)}")
    return None


if __name__ == "__main__":
    main()
