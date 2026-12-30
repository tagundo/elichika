"""Costume ZIPs that work in both games, for every installer.

An add-on is completed (unity_platforms.complete_zip) before the server stops, because that takes seconds for
each costume. The installer finds it again by its bytes: it unpacks ZIPs inside a ZIP and reads every add-on by
itself. In the menu of Termux and in the window on a PC it is completed at that moment. Installers that read their
ZIP in their own way (cards, Rina costumes with a shared board) ask for the version of each model.
"""
from collections import namedtuple
from contextlib import contextmanager
import errno
import hashlib
import io
import os
import shutil
import tempfile
import zipfile

from addon_store import WORK, pack_folder
from addon_zip import DAMAGED, NO_FILE, OLD_FOLDER, SPARE_BYTES, AddonError, read_settings
from costume_installer_defaults import COSTUME_DEFAULTS, costume_settings, unused_costume_files
from unity_platforms import NUMBERS, ONLY, CannotFit, _fits, _with_original, both_of, complete_zip, differences, games, other, platform_of, sentence, text

_session = None


class Ready:
    """One add-on: the ZIP to unpack (None: the author's own), what there is to say, or why it cannot be installed."""

    def __init__(self, path=None, notes=(), problem=None):
        self.path, self.notes, self.problem = path, list(notes), problem

    @property
    def games(self):
        return games(self.notes)

    @property
    def own(self):
        """The games whose models are the author's, and not made from the other one's."""
        for note in self.notes:
            if note["kind"] in ONLY | {"made", "remade"} and "A" in note:
                return (note["A"],)
        return self.games


class Session:
    """One run of an installer. `make_from`: the game whose model counts where an author's two are different, for the
    ZIP with the name `only` when it is one of several inside a ZIP. `asks` allows to ask for it. `copies`: a costume with
    another name is wanted even when its files are installed."""

    def __init__(self, folder, make_from=None, only=None, language=None, asks=False, copies=False):
        self.folder, self.make_from, self.only, self.language, self.asks, self.copies = folder, make_from, only, language, asks, copies
        self.told, self.file = [], None  # what tell() was told, and the file that is being installed
        self.found, self.pending, self.find, self.made = {}, 0, None, {}

    def original(self, data, target):
        from unity_platforms import originals
        self.find = self.find or originals(os.getcwd())
        return self.find(data, target)

    def space(self):
        """Bytes for files that only pass through the work folder."""
        return min(shutil.disk_usage(_existing(folder)).free for folder in (self.folder, pack_folder())) - SPARE_BYTES

    def room(self, size):
        """Bytes the added versions may have: they need space in the finished ZIP, when it is unpacked, and as packs."""
        work, packs = map(_existing, (self.folder, pack_folder()))
        free = shutil.disk_usage(work).free - SPARE_BYTES - size
        if os.stat(work).st_dev == os.stat(packs).st_dev:
            return (free - size - self.pending) // 3
        return min(free // 2, shutil.disk_usage(packs).free - size - self.pending)

    def version(self, data, target):
        """(a model for one game, notes), like unity_platforms.fit with originals. Made once; it waits in the work folder."""
        key = hashlib.sha256(data).hexdigest() + target
        path = os.path.join(self.folder, key)
        if key not in self.made:
            try:
                new, notes = _with_original(data, target, self.original)
                if new is not data:
                    with open(path, "wb") as out:
                        out.write(new)
                self.made[key] = new is not data, notes
            except CannotFit as error:
                self.made[key] = error
        if isinstance(self.made[key], CannotFit):
            raise self.made[key]
        changed, notes = self.made[key]
        if not changed:
            return data, notes
        with open(path, "rb") as source:
            return source.read(), notes

    def models(self, files):
        """unity_platforms.both_of with versions that are made once, when there is space for all of them."""
        room, sizes = self.space(), {game: sum(len(data) for data in files.values() if platform_of(data) == game) for game in NUMBERS}

        def make(data, target):
            if platform_of(data) == other(target):
                _fits(sizes[other(target)], room, other(target))
            return self.version(data, target)
        return both_of(files, make=make)

    def prepare(self, path, fields):
        """Make the versions of the models that these fields of a ZIP name, before the server stops. The installer says best what is
        wrong with a ZIP, so nothing is refused here."""
        try:
            with zipfile.ZipFile(path) as archive:
                values = read_settings(archive, dict.fromkeys(fields, ""), fields[:1], log=lambda line: None)
                for name in values.values():
                    if name:
                        self.models({name: archive.read(str(name).removeprefix("./").removeprefix(OLD_FOLDER))})
        except (AddonError, CannotFit, zipfile.BadZipFile, KeyError, RuntimeError, EOFError, OSError, ValueError, NotImplementedError):
            pass

    def differences(self, android, ios, role, faces):
        """The notes about the two versions of an author, found once, too."""
        key = tuple(data and hashlib.sha256(data).digest() for data in (android, ios, *faces))
        if key not in self.made:
            self.made[key] = differences(android, ios, role, faces=faces)
        return self.made[key]

    def wish(self, name):
        """The game whose model counts for this ZIP, or None."""
        return self.make_from if self.only in (None, name) else None

    def complete(self, data, make_from=None):
        """Ready for the bytes of a costume ZIP."""
        digest = hashlib.sha256(data).hexdigest()
        key = digest, make_from
        if key not in self.found:
            try:
                self.found[key] = self._complete(data, os.path.join(self.folder, digest[:32] + (make_from or "") + ".zip"), make_from)
            except (AddonError, CannotFit) as error:
                self.found[key] = Ready(problem=error)
        return self.found[key]

    def _complete(self, data, path, make_from):
        try:
            with zipfile.ZipFile(io.BytesIO(data)) as archive:
                check_settings(archive)
                size = sum(info.file_size for info in archive.infolist())
        except AddonError:
            raise
        except (zipfile.BadZipFile, RuntimeError, EOFError, OSError, ValueError):
            raise AddonError(DAMAGED) from None
        for room in (self.room(size), 0):
            try:
                new, notes = complete_zip(data, make_from=make_from, original=self.original, defaults=COSTUME_DEFAULTS, room=room)
            except CannotFit as error:
                if error.reason == "missing":  # the installers' own sentence
                    raise AddonError(NO_FILE, field=error.note["field"], name=error.note["name"]) from error
                raise
            if new is data:
                self.pending += size
                return Ready(notes=notes)
            try:
                with open(path, "wb") as out:
                    out.write(new)
                self.pending += size + max(0, len(new) - len(data))
                return Ready(path, notes)
            except OSError as error:
                if error.errno not in (errno.ENOSPC, errno.EDQUOT) or not room:
                    raise
        raise AssertionError("not reached")


def _existing(folder):
    folder = os.path.abspath(folder)
    while not os.path.isdir(folder):
        folder = os.path.dirname(folder)
    return folder


def check_settings(archive):
    """Read the settings of a costume ZIP as the installer does; it says best what is wrong with them."""
    try:
        values = read_settings(archive, COSTUME_DEFAULTS, ("costume_file",), log=lambda line: None)
    except AddonError as error:
        try:  # only the field for iOS is set: the model finds its place by its header
            values = read_settings(archive, COSTUME_DEFAULTS, ("costume_file_ios",), log=lambda line: None)
        except AddonError:
            raise error from None
        values["costume_file"] = values["costume_file_ios"]
    values["rina_unmask_costume_file"] = values["rina_unmask_costume_file"] or values["rina_unmask_costume_file_ios"]
    costume_settings({**values, **dict.fromkeys(unused_costume_files(values), "")})


def addons(path):
    """(name, bytes) of every add-on of a file: itself, or the ZIPs inside it."""
    with zipfile.ZipFile(path) as archive:
        inside = [info for info in archive.infolist() if info.filename.endswith(".zip")]
        for info in inside:
            yield os.path.basename(info.filename), archive.read(info)
    if not inside:
        with open(path, "rb") as source:
            yield os.path.basename(path), source.read()


@contextmanager
def session(**options):
    """The running session, or a new one, whose files are gone afterwards."""
    global _session
    if _session is not None:
        yield _session
        return
    shutil.rmtree(WORK, ignore_errors=True)  # of a run that was killed
    os.makedirs(WORK, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="zip-", dir=WORK) as folder:
        _session = Session(folder, **options)
        try:
            yield _session
        finally:
            _session = None


def language():
    """The language of the page, or of the terminal."""
    return _session and _session.language or os.environ.get("SIFAS_LANG") or os.environ.get("LANG")


def part_result(part, notes, language):
    """What there is to say about the parts of an add-on that are not the same file for both games. A note can name its part;
    `part` is that of the others."""
    parts = {}
    for note in notes:
        if note["kind"] != "finished":
            parts.setdefault(None if note["kind"] == "resumed" else note.get("part", part), []).append(note)
    lines = [(name, sentence(found, language)) for name, found in parts.items()]
    return "\n".join((f"{text(name, language)}: " if name else "") + words for name, words in lines if words)


def card_result(notes, language):
    return "\n".join(filter(None, (text("card", language), part_result("card_costume", notes, language))))


Told = namedtuple("Told", "name notes file inside")


def tell(name, notes, inside=False):
    """Keep the notes about an add-on for the result of the job. `inside`: it is one of the ZIPs inside a ZIP."""
    if _session is not None:
        _session.told.append(Told(name, list(notes), _session.file or name, inside))


def installing(file):
    """The file of the user from which the next add-ons come."""
    if _session is not None:
        _session.file = file


def wish(name):
    return _session and _session.wish(name)
