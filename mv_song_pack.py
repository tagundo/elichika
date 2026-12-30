"""Install a single data-only MV package into the local Elichika catalog.

The package holds the files of the Android game. Its Unity bundles are converted for the iOS game too
(<pack>_i, as the SIFAC songs do it) and the iOS catalogs name the converted files; audio and images
are the same file for both. A song with a bundle that cannot be converted is installed for Android only.
"""

from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import sqlite3
import stat
import sys
from tempfile import TemporaryDirectory
import zipfile
from zlib import error as ZlibError

from adminui.addon_files import _rename_no_replace
from database_maintenance import guard
from live_install_core import encrypt_bytes
from mv_song_catalog_delta import (IOS_CATALOGS, MAX_PREDECESSORS, UNITY_TABLES, apply_delta, installed_catalog_digest,
                                   ios_name, ios_references, validate_delta)
import mv_song_ledger
import mv_song_stage_review
from mv_studio_native_assets import jacket_format


SCHEMA = "elichika.mv-song-pack/1"
SIFAC_0540_SCHEMA = "elichika.sifac-0540-mod/1"
TARGETS = ("editor", "standalone")
MAX_ARCHIVE = 512 << 20
MAX_JSON = 2 << 20
MAX_ASSET = 128 << 20
MAX_MOTION = 5 << 20
CHUNK = 128 << 10
PACK_PATH = re.compile(r"static/mvstudio_[0-9a-f]{16}_[0-9a-f]{12}")
SHA256 = re.compile(r"[0-9a-f]{64}")
# Packet versions share this identity prefix. The native bridge advertises which it can read.
STAGE_MOTION_HEADER = re.compile(rb"MVSTG(0[1-9]|[1-9][0-9])\0")
EXTRA_FILES = {
    "README.ko.md", "README.md", "receipts/stage.json",
    "receipts/editor-catalog.json", "receipts/editor-prop.json",
    "receipts/standalone-catalog.json", "receipts/standalone-prop.json",
}
LEGACY_FILES = {"install.py", "database_maintenance.py", "stage_0540_catalog_delta.py", "LICENSE-Elichika.txt"}
# What a target can require of the installer ("requires" in its profile). An installer without one of
# these refuses the package: older ones reject any unknown profile key ("The MV target is incomplete.").
# retired-costume-repair/1: the update retires a costume, and every saved use of it in every song's MV
# deck, live deck, HOME costume and last-play deck must get the original costume back
# (mv_song_catalog_delta._repair_mv_deck_costumes).
CAPABILITIES = frozenset({"retired-costume-repair/1"})
NEWER = "This MV needs a newer Elichika."
NO_IOS = "This MV cannot be converted for the iPhone game, so it was not installed."


class PackError(ValueError):
    """The MV archive could not be installed safely."""


@dataclass(frozen=True)
class Content:
    bytes: int
    sha256: str


@dataclass(frozen=True)
class Profile:
    catalog: Content
    files: dict
    replaces: Content | tuple[Content, ...] | None = None


@dataclass(frozen=True)
class Package:
    name: str
    live_id: int
    asset_id: int
    stage_id: int
    region: str
    profiles: dict
    stage_reviews: dict


def _require(condition, message):
    if not condition:
        raise PackError(message)


def _json(raw):
    def unique(pairs):
        result = {}
        for key, value in pairs:
            _require(key not in result, "The MV archive repeats a JSON property.")
            result[key] = value
        return result

    def invalid_number(value):
        raise PackError("The MV archive has a non-finite JSON number.")

    try:
        return json.loads(raw.decode("utf-8"), object_pairs_hook=unique, parse_constant=invalid_number)
    except (UnicodeError, ValueError, RecursionError) as error:
        if isinstance(error, PackError):
            raise
        raise PackError("The MV archive contains invalid JSON.") from error


def _entry(archive, name, limit):
    try:
        info = archive.getinfo(name)
    except KeyError:
        raise PackError(f"The MV archive is missing {name}.") from None
    mode = stat.S_IFMT(info.external_attr >> 16)
    _require(mode in (0, stat.S_IFREG) and not info.is_dir() and not (info.flag_bits & 1)
             and 0 < info.file_size <= limit, f"Invalid MV archive entry: {name}.")
    return info


def _manifest(archive):
    info = _entry(archive, "manifest.json", MAX_JSON)
    with archive.open(info) as data:
        return _json(data.read(MAX_JSON + 1))


@contextmanager
def _archive(path, expected_sha256=None):
    try:
        with Path(path).open("rb") as source:
            info = os.fstat(source.fileno())
            _require(stat.S_ISREG(info.st_mode) and 0 < info.st_size <= MAX_ARCHIVE,
                     "Choose a regular MV ZIP under 512 MiB.")
            if expected_sha256 is not None:
                _require(isinstance(expected_sha256, str) and SHA256.fullmatch(expected_sha256)
                         and file_digest(source, "sha256").hexdigest() == expected_sha256,
                         "The selected MV package has changed. Open it again to review it.")
                source.seek(0)
            directory = zipfile._EndRecData(source)
            _require(directory and 0 < directory[zipfile._ECD_ENTRIES_TOTAL] <= 128
                     and 0 < directory[zipfile._ECD_SIZE] <= MAX_JSON, "The MV ZIP directory is invalid.")
            source.seek(0)
            with zipfile.ZipFile(source) as archive:
                _require(0 < len(archive.infolist()) <= 128, "The MV archive has too many entries.")
                seen = set()
                for entry in archive.infolist():
                    name = entry.filename.casefold()
                    _require(name not in seen, "The MV archive repeats a ZIP entry.")
                    seen.add(name)
                yield archive
    except (zipfile.BadZipFile, NotImplementedError, EOFError, ZlibError) as error:
        raise PackError("The MV ZIP is damaged or uses an unsupported compression method.") from error


def is_song_pack(path):
    """Recognize the manifest without reading any payload data."""
    try:
        with _archive(path) as archive:
            manifest = _manifest(archive)
            return isinstance(manifest, dict) and manifest.get("schema") in (SCHEMA, SIFAC_0540_SCHEMA)
    except (OSError, PackError):
        return False


def _content(value, limit):
    _require(isinstance(value, dict) and set(value) == {"bytes", "sha256"}
             and type(value["bytes"]) is int and 0 < value["bytes"] <= limit
             and isinstance(value["sha256"], str) and SHA256.fullmatch(value["sha256"]),
             "The MV archive has an invalid file descriptor.")
    return Content(value["bytes"], value["sha256"])


def _previous_entries(target, replaces):
    if isinstance(replaces, Content):
        return [(f"catalog/{target}.previous.json", replaces)]
    return [(f"catalog/{target}.previous.{item.sha256}.json", item) for item in replaces or ()]


def _read_package(archive):
    raw = _manifest(archive)
    _require(isinstance(raw, dict) and raw.get("schema") in (SCHEMA, SIFAC_0540_SCHEMA),
             "Choose a full MV installation ZIP.")
    name, live_id, asset_id = (raw.get(key) for key in ("name", "liveId", "assetId"))
    _require(isinstance(name, str) and 0 < len(name.strip()) <= 160 and name.isprintable(),
             "The MV title is invalid.")
    _require(type(live_id) is int and 93_000 <= live_id <= 200_000
             and type(asset_id) is int and asset_id == live_id * 100 + 1
             and raw.get("nativeAssetPlatform") == "android" and raw.get("region") == "gl",
             "The MV package needs an allocated GL Android song slot.")
    legacy = raw["schema"] == SIFAC_0540_SCHEMA
    _require(not legacy or (live_id, asset_id) == (93000, 9300001), "Invalid SIFAC 0540 song slot.")
    stage_id = live_id * 1000 + 301
    chart = f"assets/stages/{stage_id}.json"
    motion = f"native-stage-motion/{asset_id}.bin"
    targets = raw.get("targets")
    _require(isinstance(targets, dict) and targets and set(targets) <= set(TARGETS),
             "The MV archive has no compatible playback target.")

    profiles = {}
    members = {"manifest.json"}
    expanded = {}
    for target, profile in targets.items():
        _require(isinstance(profile, dict)
                 and {"catalog", "files"} <= set(profile) <= {"catalog", "files", "replaces", "requires"},
                 "The MV target is incomplete.")
        if "requires" in profile:
            requires = profile["requires"]
            _require(isinstance(requires, list) and 0 < len(requires) <= 16
                     and all(isinstance(item, str) and 0 < len(item) <= 64 for item in requires)
                     and len(set(requires)) == len(requires), "The MV target is incomplete.")
            _require(set(requires) <= CAPABILITIES, NEWER)
        catalog = _content(profile["catalog"], MAX_JSON)
        catalog_path = f"catalog/{target}.json"
        _require(_entry(archive, catalog_path, MAX_JSON).file_size == catalog.bytes, "The MV catalog size differs.")
        members.add(catalog_path)
        expanded[catalog_path] = catalog.bytes
        replaces = None
        if "replaces" in profile:
            previous = profile["replaces"]
            if isinstance(previous, list):
                _require(2 <= len(previous) <= MAX_PREDECESSORS, "Invalid number of previous MV catalogs.")
                replaces = tuple(_content(item, MAX_JSON) for item in previous)
                _require(len({item.sha256 for item in replaces}) == len(replaces), "The MV repeats a previous catalog.")
            else:
                replaces = _content(previous, MAX_JSON)
            for prior_path, descriptor in _previous_entries(target, replaces):
                _require(descriptor.sha256 != catalog.sha256 and _entry(archive, prior_path, MAX_JSON).file_size == descriptor.bytes,
                         "The previous MV catalog is unchanged or its size differs.")
                members.add(prior_path)
                expanded[prior_path] = descriptor.bytes
        rows = profile["files"]
        _require(isinstance(rows, dict) and 4 <= len(rows) <= 48 and chart in rows
                 and ((motion in rows) == (target == "editor")),
                 "The MV target is missing its stage or required editor motion.")
        files = {}
        for relative, value in rows.items():
            _require(relative in {chart, motion} or PACK_PATH.fullmatch(relative), "Invalid MV asset destination.")
            limit = MAX_JSON if relative == chart else MAX_MOTION if relative == motion else MAX_ASSET
            item = _content(value, limit)
            source = f"payload/{item.sha256}"
            _require(_entry(archive, source, limit).file_size == item.bytes, "The MV asset size differs.")
            members.add(source)
            expanded[source] = item.bytes
            files[relative] = item
        profiles[target] = Profile(catalog, files, replaces)

    expected = members | EXTRA_FILES | (LEGACY_FILES if legacy else set())
    _require(set(archive.namelist()) <= expected and sum(expanded.values()) <= MAX_ARCHIVE,
             "Unexpected files or excessive payload size in the MV archive.")
    reviews = raw.get("stageReview", {})
    _require(isinstance(reviews, dict) and reviews.keys() <= profiles.keys(),
             "The SIFAC stage review has an unknown playback target.")
    for review in reviews.values():
        try:
            mv_song_stage_review.encode(review)
        except ValueError as error:
            raise PackError(str(error)) from error
    return Package(name.strip(), live_id, asset_id, stage_id, "gl", profiles, reviews)


def describe(path, *, include_sha256=False):
    with _archive(path) as archive:
        package = _read_package(archive)
        result = {"name": package.name, "liveId": package.live_id, "assetId": package.asset_id,
                  "region": package.region, "platform": "android", "targets": tuple(package.profiles)}
        if include_sha256:
            archive.fp.seek(0)
            result["sha256"] = file_digest(archive.fp, "sha256").hexdigest()
    return result


def _editor_version():
    try:
        from java import jclass
    except ImportError:
        return 0
    try:
        bridge = jclass("com.tagundo.elichika.mv.OriginalMvEditorBridge")
        return int(bridge.stageMotionFormatVersion())
    except Exception:  # An ordinary server build has no original Android worker.
        return 0


def _supports_versioned_stage_motion():
    try:
        from java import jclass

        return bool(jclass("com.tagundo.elichika.mv.OriginalMvEditorBridge").supportsVersionedStageMotion())
    except Exception:  # Non-Android and older workers retain the legacy file layout.
        return False


def _destination(root, relative):
    path = root / relative
    _require(path.is_relative_to(root) and path.resolve() == path and not path.is_symlink(),
             f"Invalid MV install destination: {relative}.")
    return path


def _copy_verified(archive, name, content, write):
    digest = sha256()
    remaining = content.bytes
    with archive.open(name) as reader:
        while remaining:
            data = reader.read(min(CHUNK, remaining))
            _require(data, f"An MV archive entry is truncated: {name}.")
            digest.update(data)
            write(data)
            remaining -= len(data)
        _require(not reader.read(1), f"An MV archive entry exceeded its declared size: {name}.")
    _require(digest.hexdigest() == content.sha256, f"An MV archive entry failed its hash check: {name}.")


def _raw_catalog(archive, name, descriptor):
    data = bytearray()
    _copy_verified(archive, name, descriptor, data.extend)
    return bytes(data)


def _read_catalog(archive, name, descriptor):
    return _json(_raw_catalog(archive, name, descriptor))


def _catalog(archive, package, target, profile):
    delta = _read_catalog(archive, f"catalog/{target}.json", profile.catalog)
    packs = {Path(name).name for name in profile.files if PACK_PATH.fullmatch(name)}
    scope = {"live_id": package.live_id, "asset_id": package.asset_id, "pack_names": packs}
    identity = validate_delta(delta, **scope)
    review = package.stage_reviews.get(target)
    if review is not None:
        _require({key: review[key] for key in ("stagePack", "timelinePack")} == identity.get("stageReviewPacks"),
                 "The SIFAC stage review does not match this MV's stage and timeline.")
    jacket = identity.get("jacket")
    if jacket:
        content = profile.files[f"static/{jacket['pack']}"]
        _require(content.bytes == jacket["size"], "The jacket payload differs from its catalog entry.")
        data = bytearray()
        _copy_verified(archive, f"payload/{content.sha256}", content, data.extend)
        jacket_format(encrypt_bytes(data))
    chartless = identity.get("chartlessDifficultyIds", ())
    _require(not chartless or target == "standalone", "Chartless MV difficulty aliases require the standalone target.")
    _require(package.stage_id in identity["difficultyIds"] and package.stage_id not in chartless,
             "The MV catalog lacks its installed chart.")
    previous = {descriptor.sha256: _read_catalog(archive, name, descriptor)
                for name, descriptor in _previous_entries(target, profile.replaces)}
    if len(previous) == 1:
        (digest, snapshot), = previous.items()
        scope.update(previous_sha256=digest, previous=snapshot)
    elif previous:
        scope["predecessors"] = previous
    scope["catalog_sha256"] = profile.catalog.sha256
    return delta, scope, identity["pickerStageId"]


def _motion_version(archive, package, profile):
    item = profile.files[f"native-stage-motion/{package.asset_id}.bin"]
    with archive.open(f"payload/{item.sha256}") as source:
        header = source.read(12)
    version = STAGE_MOTION_HEADER.fullmatch(header[:8])
    _require(len(header) == 12 and version is not None, "The native editor motion has an invalid header.")
    _require(int.from_bytes(header[8:12], "little") == package.asset_id,
             "The native editor motion does not belong to this MV.")
    return int(version[1])


def _installed_target(root, archive, package):
    available = package.profiles
    receipt = installed_catalog_digest(root, package.live_id)
    known = [name for name, profile in available.items() if receipt == profile.catalog.sha256 or any(
        receipt == descriptor.sha256 for _, descriptor in _previous_entries(name, profile.replaces))]
    if len(known) == 1:
        return known[0]
    installed = [name for name, profile in available.items()
                 if all(_destination(root, relative).is_file() for relative in profile.files)]
    if len(installed) == 1:
        return installed[0]
    for target, profile in available.items():
        for name, descriptor in _previous_entries(target, profile.replaces):
            snapshot = _read_catalog(archive, name, descriptor)
            base = validate_delta(snapshot, live_id=package.live_id, asset_id=package.asset_id)
            if all(_destination(root, f"static/{name}").is_file() for name in base["packNames"]):
                installed.append(target)
                break
    return installed[0] if len(set(installed)) == 1 else None


def _selected_target(root, archive, package, requested):
    available = package.profiles
    _require(requested is None or (isinstance(requested, str) and requested in available),
             "The MV archive has no such playback target.")
    target = requested or _installed_target(root, archive, package)
    if target == "standalone" or "editor" not in available:
        return "standalone"
    version = _motion_version(archive, package, available["editor"])
    if _editor_version() >= version:
        return "editor"
    if target is None and "standalone" in available:
        return "standalone"
    raise PackError(f"This MV requires an Android original-engine build with native stage motion version {version}.")


def _file_content(path):
    with path.open("rb") as source:
        return Content(os.fstat(source.fileno()).st_size, file_digest(source, "sha256").hexdigest())


def _installed(path, item):
    if not path.exists():
        return False
    _require(path.is_file() and path.stat().st_size == item.bytes, f"An installed MV file differs: {path.name}.")
    _require(_file_content(path) == item, f"An installed MV file differs: {path.name}.")
    return True


def _stage_payload(root, archive, package, profile, workspace, destinations):
    staged = []
    for relative, item in sorted(profile.files.items()):
        dest = _destination(root, destinations[relative])
        payload = "payload/" + item.sha256
        if relative == f"assets/stages/{package.stage_id}.json":
            chart = bytearray()
            _copy_verified(archive, payload, item, chart.extend)
            document = _json(chart)
            _require(isinstance(document, dict) and document.get("live_difficulty_id") == package.stage_id,
                     "The chart does not belong to this MV.")
        if _installed(dest, item):
            _copy_verified(archive, payload, item, lambda _: None)
            continue
        stage = workspace / str(len(staged))
        with stage.open("xb") as output:
            _copy_verified(archive, payload, item, output.write)
            output.flush()
            os.fsync(output.fileno())
        staged.append((stage, dest))
    return staged


def _convert(source, target, content, references):
    """The iOS file made from an Android bundle, or None for a file that is the same for both games."""
    import sifac_ios_pack
    import sifac_metal_shaders

    unity = [row for table, row in references if table in UNITY_TABLES]
    with source.open("rb") as stream:
        if not sifac_ios_pack.Source(stream).bundle:
            _require(not unity, "This is not a Unity bundle.")
            return None
    digest, size = sifac_ios_pack.to_ios_file(source, target, shaders=sifac_metal_shaders)
    if digest == content.sha256:
        target.unlink()  # an iOS bundle already
        return None
    _require(all((row["head"], row["size"], row["key1"], row["key2"]) == (0, content.bytes, 0, 0) for row in unity),
             "The catalog names a part of this bundle.")
    target.chmod(0o644)
    return Content(size, digest)


def _ios_files(root, delta, profile, staged, workspace):
    """({Android pack: Content of its iOS file}, [(new file, destination)], why not every bundle has one or None).

    A file that an earlier install recorded is used again. When a bundle cannot be converted, the song
    keeps only the iOS files that are there already: another MV can share a stage with it.
    """
    references, sources = ios_references(delta), {dest: stage for stage, dest in staged}
    recorded = mv_song_ledger.published_files(root)
    files, made, present = {}, {}, {}
    for pack in references:
        relative = f"static/{ios_name(pack)}"
        dest = _destination(root, relative)
        if dest.is_file():
            content = present[pack] = _file_content(dest)
            if (content.bytes, content.sha256) in recorded.get(relative, ()):
                files[pack] = content
    if not IOS_CATALOGS <= delta.get("catalogs", {}).keys():
        return files, [], "The MV has no rows for the iOS game."
    try:
        for pack in sorted(references.keys() - files.keys()):
            source = _destination(root, f"static/{pack}")
            content = _convert(sources.get(source, source), workspace / ios_name(pack), profile.files[f"static/{pack}"],
                               references[pack])
            if content is not None:
                made[pack] = content
    except Exception as error:  # noqa: BLE001 - whatever stops a conversion, the Android song can be installed
        for path in workspace.glob("mvstudio_*"):
            path.unlink()
        return files, [], f"{pack}: {error or type(error).__name__}"
    return {**files, **made}, [(workspace / ios_name(pack), _destination(root, f"static/{ios_name(pack)}"))
                               for pack, content in made.items() if content != present.get(pack)], None


def _publish(root, staged, files, converted=()):
    """Put the files in their places. A converted file replaces an earlier conversion of the same pack."""
    folders = {path.parent for path, _ in staged}
    # Earlier interrupted installs can leave verified files in place. Flush
    # their directories too before the catalog starts pointing at those files.
    for relative in files:
        folders.update(parent for parent in (root / relative).parents if parent.is_relative_to(root))

    if os.name == "nt":
        for stage, dest in staged:
            dest.parent.mkdir(parents=True, exist_ok=True)
            os.rename(stage, dest)  # Windows refuses an existing destination.
        for stage, dest in converted:
            os.replace(stage, dest)
        return

    root_fd = os.open(root, os.O_RDONLY | os.O_DIRECTORY)
    try:
        for stage, dest in staged:
            dest.parent.mkdir(parents=True, exist_ok=True)
            _rename_no_replace(root_fd, stage.relative_to(root), dest.relative_to(root))
        for stage, dest in converted:
            os.replace(stage, dest)
        for path in sorted(folders, key=lambda folder: len(folder.parts), reverse=True):
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
    finally:
        os.close(root_fd)


def _publish_stage_review(root, workspace, package, target, profile):
    review = package.stage_reviews.get(target)
    if review is None:
        return
    raw = mv_song_stage_review.encode(review)
    destination = _destination(root, mv_song_stage_review.relative_path(package.asset_id, profile.catalog.sha256))
    if destination.is_file():
        with destination.open("rb") as stream:
            if stream.read(len(raw) + 1) == raw:
                return
    staged = workspace / "stage-review.json"
    with staged.open("xb") as output:
        output.write(raw)
        output.flush()
        os.fsync(output.fileno())
    destination.parent.mkdir(parents=True, exist_ok=True)
    _destination(root, destination.relative_to(root))
    os.replace(staged, destination)
    _publish(root, (), [destination.relative_to(root)])


def _revision(delta):
    try:
        entry = delta["catalogs"]["masterdata.db"]["_elichika_mv_studio_song"]
        revision = dict(zip(entry["columns"], entry["rows"][0][1])).get("revision")
    except (KeyError, IndexError, TypeError):
        return None
    return revision if type(revision) is int else None


def _install_record(archive, path, package, target, profile, destinations, delta, expected_sha256, ios):
    """What Remove MV needs later: the exact catalogs and every file this install publishes."""
    if expected_sha256 is None:
        archive.fp.seek(0)
        expected_sha256 = file_digest(archive.fp, "sha256").hexdigest()
    files = {destinations[relative]: [item.bytes, item.sha256] for relative, item in profile.files.items()}
    files.update({f"static/{ios_name(pack)}": [item.bytes, item.sha256] for pack, item in ios.items()})
    review = package.stage_reviews.get(target)
    if review is not None:
        raw = mv_song_stage_review.encode(review)
        relative = mv_song_stage_review.relative_path(package.asset_id, profile.catalog.sha256).as_posix()
        files[relative] = [len(raw), sha256(raw).hexdigest()]
    return {"catalog": _raw_catalog(archive, f"catalog/{target}.json", profile.catalog),
            "predecessors": {descriptor.sha256: _raw_catalog(archive, name, descriptor)
                             for name, descriptor in _previous_entries(target, profile.replaces)},
            "pack_sha256": expected_sha256, "pack_file": Path(path).name[:400], "pack_name": package.name,
            "target": target, "revision": _revision(delta), "files": files}


def _recover_removals(root):
    """Finish an MV removal that stopped before its clean-up, before files are published again."""
    import mv_song_remove

    try:
        mv_song_remove.recover_interrupted(root, log=None)
    except (OSError, ValueError, RuntimeError, sqlite3.Error):
        pass  # The install does not depend on it; Remove MV finishes it next time.


def install_package(root, path, *, target=None, expected_sha256=None):
    """Install the selected archive while the calling application holds the server stopped.

    The result names the ``platforms`` whose game can play the song. Without iOS, ``iosProblem`` says why;
    the iPhone app has no Android game, so there such an MV is refused before anything is written.
    """
    root = Path(root).resolve(strict=True)
    with _archive(path, expected_sha256) as archive, guard(root):
        _recover_removals(root)
        reviewed_stat = os.fstat(archive.fp.fileno()) if expected_sha256 is not None else None
        package = _read_package(archive)
        target = _selected_target(root, archive, package, target)
        profile = package.profiles[target]
        delta, scope, picker_stage = _catalog(archive, package, target, profile)
        destinations = {relative: relative for relative in profile.files}
        if target == "editor":
            if _supports_versioned_stage_motion():
                motion = f"native-stage-motion/{package.asset_id}.bin"
                digest = profile.files[motion].sha256
                destinations[motion] = f"native-stage-motion/{package.asset_id}/{digest}.bin"
                scope["stage_motion_sha256"] = digest
        else:
            scope["stage_motion_sha256"] = ""
        with TemporaryDirectory(prefix=".mv-song-install-", dir=root) as directory:
            staged = _stage_payload(root, archive, package, profile, Path(directory), destinations)
            ios, converted, problem = _ios_files(root, delta, profile, staged, Path(directory))
            if problem and sys.platform == "ios":
                refused = PackError(NO_IOS)
                refused.labels = (problem,)
                raise refused
            scope["ios_packs"] = {pack: item.bytes for pack, item in ios.items()}
            apply_delta(root, delta, dry_run=True, **scope)
            if reviewed_stat is not None:
                current = os.fstat(archive.fp.fileno())
                _require((current.st_size, current.st_mtime_ns, current.st_ctime_ns) ==
                         (reviewed_stat.st_size, reviewed_stat.st_mtime_ns, reviewed_stat.st_ctime_ns),
                         "The selected MV package has changed. Open it again to review it.")
            record = _install_record(archive, path, package, target, profile, destinations, delta, expected_sha256, ios)
            # Remembered before any file appears, so an install that stops halfway can still be removed.
            mv_song_ledger.record_pending(root, package.live_id, profile.catalog.sha256, record)
            # Commit catalog references only after every asset is in place.
            # A retry reuses already-published assets after an interrupted install.
            _publish(root, staged, destinations.values(), converted)
            _publish_stage_review(root, Path(directory), package, target, profile)
            changes = apply_delta(root, delta, install_record=record, **scope)
    return {"name": package.name, "liveId": package.live_id, "assetId": package.asset_id,
            "region": package.region, "platform": "android", "target": target,
            "platforms": ("android",) if problem else ("android", "ios"), "iosProblem": problem,
            "pickerStageId": picker_stage, "nativeDifficultyId": package.stage_id,
            "filesAdded": len(staged) + len(converted),
            "catalog": changes}
