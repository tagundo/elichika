"""Turn the hosted song and stage files into the verified packs an installation publishes.

A unit is a file the user has, or a download from archive.org that a stop or a lost connection does
not throw away. It is opened only once its size and SHA-256 are the catalog's. Its timeline or stage
gets the correction of the kit, and every bundle is converted for iOS. The results wait in
.sifac-incoming/ready until sifac_install publishes them together with their rows.
"""
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import hashlib
import json
import os
from pathlib import Path
import shutil
import stat
import tempfile
import threading
import time
import zipfile

import archive_profile_download as archive
from sifac_catalog import EFFECT, need

HOSTS = {"songs": "elichika-sifac-songs", "stages": "elichika-sifac-stages"}
INCOMING = ".sifac-incoming"
KEPT = ".sifac-charts"  # sifac_charts: the catalog charts that converted charts stand in for, and its own work files
SPACE_RESERVE = 256 << 20

NO_SPACE = "There is not enough free space for the SIFAC files."
NO_FILE = "These SIFAC files are missing or damaged. Add them, or allow the download."
WRONG_FILE = "This SIFAC file does not have the expected contents."
UNSAFE = "The SIFAC download folder is not safe to use."
UNFINISHED = "Some SIFAC files are not finished. The finished ones are kept: run it again to continue."


def verified(path, sha256, size):
    path = Path(path)
    try:
        if not path.is_file() or path.is_symlink() or path.stat().st_size != size:
            return False
        with open(path, "rb") as stream:
            return hashlib.file_digest(stream, "sha256").hexdigest() == sha256
    except OSError:
        return False


def incoming(root):
    folder = Path(root).resolve() / INCOMING
    need(not folder.is_symlink(), UNSAFE)
    folder.mkdir(mode=0o700, exist_ok=True)
    return folder


def places(root, name):
    """Where an installed file can be. The server moves packs from static/ into its pack folder.

    While a converted chart (sifac_charts) has the place of a song's Advanced chart, the catalog's chart is kept
    aside under the same name. It is still the installed file: it is checked, replaced and removed there. A kept
    chart whose place is empty stands for nothing (the server data was reset): the song needs the file at its place.
    While a change of the charts is cut off, the place can be empty until sifac_charts goes on.
    """
    from mv_studio_manage import _pack_roots
    folder, _, pack = name.partition("/")
    if folder == "static":
        return [place / pack for place in _pack_roots(root)]
    place, work = Path(root).resolve() / name, Path(root).resolve() / KEPT
    kept = work / name
    aside = kept.is_file() and not kept.is_symlink() and (place.is_file() or (work / "journal.json").is_file())
    return [kept if aside else place]


def present(root, name, sha256, size):
    """Whether the copy the server would serve is the right one."""
    found = [path for path in places(root, name) if path.is_file()]
    return bool(found) and verified(found[-1], sha256, size)


def ios_name(pack, stage=False):
    """The name of the iOS form of an Android pack.

    The first form of the stages had shaders that end the game (sifac_metal_shaders.channel_mask). The second
    has a name of its own, because a client keeps a pack it has already downloaded under the old one.
    """
    return pack + ("_i2" if stage else "_i")


class Converter:
    """Makes the iOS packs with the modules that do nothing else."""

    def __init__(self):
        import sifac_ios_bodies
        import sifac_ios_pack
        import sifac_metal_shaders
        self._build, self._convert, self._shaders = sifac_ios_bodies.build, sifac_ios_pack.to_ios_file, sifac_metal_shaders
        self._repair = sifac_ios_pack.repair_file

    def pack(self, source, target):
        """The iOS form of an Android pack as (SHA-256, size)."""
        return self._convert(source, target, shaders=self._shaders)

    def body(self, row, source, difference, target, *, ios):
        """The corrected timeline or stage for one platform. Its original stays as it is."""
        return self._build(row, source, difference, target, ios=ios, shaders=self._shaders)

    def repair(self, source, target):
        """The second form of a stage from its first one as (SHA-256, size), or None if both are the same."""
        return self._repair(source, target, shaders=self._shaders)


def check(stopped):
    if stopped():
        raise archive.Cancelled()


class Transfer(archive.Progress):
    """The shared retry loop, with the position in a kept .part file."""

    def __init__(self, report, unit, stopped):
        super().__init__(None, stopped)
        self.report, self.unit, self.window = report, unit, None

    def check(self):
        check(self.cancelled)

    def position(self, count):
        now = time.monotonic()
        if self.window is None or count < self.window[0]:
            self.window = count, now
        elapsed = now - self.window[1]
        self.report.position(self.unit, count, (count - self.window[0]) / elapsed if elapsed > .5 else None)

    def retry(self, attempt, limit, pause, reason):
        self.window = None
        self.report.retry(self.unit, attempt, limit, pause, reason)


def local(unit, folders, files):
    """The user's own copy of a unit: its file, or the pieces <sha256>.sifasmv.partNNN, as a list."""
    names = [Path(folder) / name for folder in folders for name in (unit["file"], unit["sha256"] + ".sifasmv")]
    for path in [*files, *names]:
        pieces = [path] if path.is_file() else sorted(path.parent.glob(path.name + ".part[0-9]*"))
        if pieces and sum(piece.stat().st_size for piece in pieces) == unit["size"]:
            digest = hashlib.sha256()
            for piece in pieces:
                for block in _blocks(piece):
                    digest.update(block)
            if digest.hexdigest() == unit["sha256"]:
                return pieces
    return None


def _blocks(path):
    with open(path, "rb") as stream:
        while block := stream.read(1 << 20):
            yield block


def fetch(unit, folder, http, report, stopped):
    """Download a unit. A partial file is continued, whichever run left it."""
    target, part = folder / unit["file"], folder / (unit["file"] + ".part")
    need(target.parent == folder and not target.is_symlink() and not part.is_symlink(), UNSAFE)
    if verified(target, unit["sha256"], unit["size"]):
        return target
    flags = os.O_RDWR | os.O_CREAT | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)
    with os.fdopen(os.open(part, flags, 0o600), "r+b") as out:
        state = os.fstat(out.fileno())
        need(stat.S_ISREG(state.st_mode) and state.st_nlink == 1, UNSAFE)
        archive.fetch(http, archive.archive_url(HOSTS[unit["kind"]], unit["file"]), out, unit["size"],
                      Transfer(report, unit, stopped), size=unit["size"], sha256=unit["sha256"],
                      label=unit["file"], resume=True)
    os.replace(part, target)
    return target


def _copy(source, target, sha256, size):
    """Copy a stream into a new file and check it on the way."""
    digest, count = hashlib.sha256(), 0
    with open(target, "xb") as out:
        while block := source.read(1 << 20):
            out.write(block)
            digest.update(block)
            count += len(block)
    need(count == size and digest.hexdigest() == sha256, WRONG_FILE, Path(target).name)


def _open(unit, pieces, folder, files):
    """{member: path} of a verified unit. A song is a stored ZIP, a stage is the pack itself."""
    source = pieces[0]
    if len(pieces) > 1:
        source = folder / "unit"
        with open(source, "xb") as out:
            for piece in pieces:
                for block in _blocks(piece):
                    out.write(block)
    if unit["kind"] == "stages":
        return {unit["members"][0]: source}
    result = {}
    with zipfile.ZipFile(source) as pack:
        need(pack.namelist() == unit["members"], WRONG_FILE, unit["file"])
        for name in unit["members"]:
            _, _, sha256, size = files[name]
            entry = pack.getinfo(name)
            need(entry.compress_type == zipfile.ZIP_STORED and entry.file_size == size, WRONG_FILE, name)
            with pack.open(entry) as stream:
                _copy(stream, folder / Path(name).name, sha256, size)
            result[name] = folder / Path(name).name
    return result


class Preparation:
    """What a set of units puts on disk, and the work to get there.

    ``packs`` are the ones of the current installation, Android pack -> [iOS pack, SHA-256, size].
    """

    def __init__(self, root, kit, codes, *, android, packs=None, converter=None):
        self.root, self.kit, self.catalog, self.codes = Path(root).resolve(), kit, kit.catalog, list(codes)
        self.bank = self.catalog.part(self.codes)
        self.android, self.known, self.converter = android, packs or {}, converter
        self.folder = incoming(self.root)
        self.ready = self.folder / "ready"
        self.packs, self.files, self.staged = {}, {}, {}
        self._stages = self.catalog.stage_packs()
        self._working = threading.Lock()  # One conversion in memory at a time.
        self.missing = [code for code in self.codes if not self._reuse(code)]

    def ios_name(self, pack):
        return ios_name(pack, pack in self._stages)

    def android_files(self, code):
        """{pack: [SHA-256, size]} of the Android packs the rows of a unit name."""
        effect, *entry = self.kit.effect()
        patch = self.kit.patch(code)
        known = {effect: entry, patch["pack"]: [patch["sha256"], patch["size"]]}
        return {pack: known[pack] if pack in known else self.catalog.files["static/" + pack][2:]
                for pack in sorted(self.catalog.packs[code])}

    def charts(self, code):
        return {name: self.catalog.files[name][2:] for name in self.catalog.units[code]["members"]
                if not name.startswith("static/")}

    def _outputs(self, code, packs):
        """Every file of a unit once the iOS packs are known."""
        files = self.charts(code)
        for pack, entry in self.android_files(code).items():
            name, *ios = packs[pack]
            files["static/" + name] = ios
            if self.android:
                files["static/" + pack] = entry
        return files

    def _accept(self, code, packs, files, staged):
        self.packs.update(packs)
        self.files.update(files)
        self.staged.update(staged)

    def _reuse(self, code):
        """Whether the installation, or an earlier run that stopped before publishing, has all of a unit."""
        android = self.android_files(code)
        if android.keys() <= self.known.keys():
            packs = {pack: self.known[pack] for pack in android}
            files = self._outputs(code, packs)
            if all(present(self.root, name, *entry) for name, entry in files.items()):
                self._accept(code, packs, files, {})
                return True
        try:
            packs = json.loads((self.ready / (code + ".json")).read_text())["packs"]
            need(packs.keys() == android.keys() and all(
                entry[0] in (pack, self.ios_name(pack)) for pack, entry in packs.items()), "")
            files = self._outputs(code, packs)
        except (OSError, ValueError, KeyError, TypeError, IndexError):
            return False
        staged = {}
        for name, entry in files.items():
            if verified(self.ready / name, *entry):
                staged[name] = self.ready / name
            elif not present(self.root, name, *entry):
                return False
        self._accept(code, packs, files, staged)
        return True

    def space(self, workers=1):
        """Bytes the missing units need: the files that stay, and the units while they are worked on."""
        sizes = [self.catalog.units[code]["size"] for code in self.missing]
        kept = sum(size for code in self.missing for _, size in self.android_files(code).values())
        return kept * (2 if self.android else 1) + (min(workers, len(sizes)) + 2) * max(sizes, default=0)

    def make(self, code, pieces, stopped):
        """Correct, convert and stage one unit. ``pieces`` is its file, never changed here."""
        unit, android = self.catalog.units[code], self.android_files(code)
        with tempfile.TemporaryDirectory(dir=self.folder) as work:
            work = Path(work)
            members = _open(unit, pieces, work, self.catalog.files)
            sources = {Path(name).name: path for name, path in members.items()}
            effect, patch = self.kit.effect()[0], self.kit.patch(code)
            if effect in android:
                sources[effect] = work / effect
                sources[effect].write_bytes(self.kit.read(EFFECT))
            staged, packs = {}, {}
            for pack, entry in android.items():
                result = work / (pack + ".ios")
                with self._working:
                    check(stopped)
                    if pack == patch["pack"]:
                        source, difference = sources[patch["source"]], self.kit.difference(code)
                        made = list(self.converter.body(patch, source, difference, result, ios=True))
                        if self.android:
                            sources[pack] = work / pack
                            self.converter.body(patch, source, difference, sources[pack], ios=False)
                    else:
                        need(verified(sources[pack], *entry), WRONG_FILE, pack)
                        made = list(self.converter.pack(sources[pack], result))
                if made == entry:
                    # Audio and images: both platforms use the same file, as the game's own catalogs do.
                    packs[pack] = [pack, *made]
                    staged["static/" + pack] = result
                    continue
                packs[pack] = [self.ios_name(pack), *made]
                staged["static/" + self.ios_name(pack)] = result
                if self.android:
                    staged["static/" + pack] = sources[pack]
            for name in self.charts(code):
                staged[name] = members[name]
            for name, path in staged.items():
                target = self.ready / name
                target.parent.mkdir(parents=True, exist_ok=True)
                path.chmod(0o644)
                os.replace(path, target)
            note = work / "note"
            note.write_text(json.dumps({"packs": packs}))
            os.replace(note, self.ready / (code + ".json"))
        files = self._outputs(code, packs)
        with self._working:
            self._accept(code, packs, files, {name: self.ready / name for name in staged})

    def run(self, report, *, folders=(), files=(), download=True, http=None, workers=1, stopped=lambda: False):
        """Get, check, correct and convert every missing unit; finished units survive a stop."""
        if not self.missing:
            return self
        own = {code: local(self.catalog.units[code], folders, files) for code in self.missing}
        absent = [self.catalog.units[code]["file"] for code in self.missing if not own[code]
                  and not verified(self.folder / self.catalog.units[code]["file"], self.catalog.units[code]["sha256"],
                                   self.catalog.units[code]["size"])]
        need(download or not absent, NO_FILE, ", ".join(absent))
        need(shutil.disk_usage(self.folder).free >= self.space(workers) + SPACE_RESERVE, NO_SPACE)
        self.converter = self.converter or Converter()
        self.ready.mkdir(mode=0o700, exist_ok=True)
        report.begin([self.catalog.units[code] for code in self.missing], min(workers, len(self.missing)))
        halt = threading.Event()

        def ended():
            return halt.is_set() or stopped()

        def receive(code):
            unit = self.catalog.units[code]
            check(ended)
            report.start(unit, self.folder, bool(own[code]))
            pieces = own[code] or [fetch(unit, self.folder, http, report, ended)]
            report.working(unit)
            self.make(code, pieces, ended)
            if not own[code]:
                pieces[0].unlink()
            report.verified(unit)

        failed, todo, active = {}, list(self.missing), {}
        with ThreadPoolExecutor(max_workers=report.workers, thread_name_prefix="sifac") as pool:
            try:
                while todo or active:
                    check(ended)
                    while todo and len(active) < report.limit():
                        code = todo.pop(0)
                        active[pool.submit(receive, code)] = code
                    for task in wait(active, timeout=1, return_when=FIRST_COMPLETED).done:
                        code = active.pop(task)
                        try:
                            task.result()
                        except (archive.StorageError, archive.Cancelled):
                            raise
                        except (archive.DownloadError, ValueError) as error:
                            failed[code] = error
                            report.failed(self.catalog.units[code], str(error))
            except BaseException:
                halt.set()
                raise
        if failed:
            raise ValueError("\n".join([UNFINISHED, *(f"{code}: {failed[code]}" for code in sorted(failed))]))
        self.missing = []
        return self


def discard(root):
    """Drop prepared files nobody published. Partial downloads stay for the next run."""
    folder = Path(root).resolve() / INCOMING
    shutil.rmtree(folder / "ready", ignore_errors=True)
    try:
        folder.rmdir()
    except OSError:
        pass
