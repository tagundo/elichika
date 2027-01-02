"""Adapters that run the interactive Developer-Menu tools (costume / live / card /
tower / db installers, and the JP dictionary swap) from the web
UI through their numbered-file flows.

These tools run their whole flow at module top level with input() prompts and
exit(). Rather than refactor them, we drive them as-is:

  * the chosen file is taken from the shared drop folder
    (~/storage/downloads/sukusta/addons, where the in-app file picker drops it;
    on Android, Add files saves it in the app-private <runtime>/addon-uploads,
    which is looked up first and is never a copy target) and copied into every
    folder the installer might scan (the path differs by is_termux()). The
    chosen file itself stays where it is;
  * os.listdir / os.walk are patched, scoped to those scan folders, to show only
    the chosen file, so the installer's "pick a file by number" is always "1"
    regardless of how it lists or sorts;
  * a prompt-aware fake input() answers the rest (proceed / backup);
  * the module is (re)imported so it executes end to end, stdout captured.

The apps select their own library with SUKUSTA_DIR; ordinary CLI paths remain
available without pretending that a desktop process is running in Termux.
"""
import builtins
import hashlib
import importlib
import os
import re
import shutil
import sys
import unicodedata
import zipfile
import zlib
from functools import partial
from pathlib import Path

import costume_prepare
from adminui import i18n, serverctl
from adminui.serverctl import installation_server, stop_server
from adminui.tools.common import capture_stdout, ensure_repo_on_path
from addon_zip import DAMAGED, FAILED, AddonError
from database_maintenance import guard
from sukusta_paths import CLI_MODE_ENV, configured_root, library_path, resolve_library_alias
from unity_platforms import CannotFit, other, sentence, text

# Shared, user-visible drop folder (the in-app file picker copies imports here).
DROP_DIR = os.path.expanduser("~/storage/downloads/sukusta/addons")

# module name + per-type drop folder ("folder", the original Termux convention,
# e.g. costume zips live in sukusta/suit) + extra candidate scan folders the tool
# itself reads (is_termux() picks one; we cover both) + the wanted extension.
INSTALLERS = {
    "costume": {"module": "costume_addon_installer", "folder": "suit",
                "scans": ["~/storage/downloads/sukusta/suit", "assets/package/suit"], "ext": ".zip"},
    "live":    {"module": "live_addon_installer", "folder": "live",
                "scans": ["~/storage/downloads/sukusta/live", "assets/package/live"], "ext": ".zip"},
    "card":    {"module": "card_addon_installer", "folder": "card",
                "scans": ["assets/package/card", "~/storage/downloads/sukusta/card"], "ext": ".zip"},
    "tower":   {"module": "tower_addon_installer", "folder": "tower",
                "scans": ["assets/data", "~/storage/downloads/sukusta/tower"], "ext": ".zip"},
    "db":      {"module": "elichika_db_importer", "folder": "sql",
                "scans": ["~/storage/downloads/sukusta/sql", "assets/package/sql"], "ext": ".sql"},
    "mvsong":  {"module": None, "folder": "mvsong",
                "scans": ["~/storage/downloads/sukusta/mvsong", "assets/package/mvsong"], "ext": (".sifasmv", ".zip")},
    # MV timeline packs (.sifasmv) and old livetimeline zips: adminui.tools.mv_timeline, no legacy module.
    "mvpack":  {"module": None, "folder": "mvtimeline",
                "scans": ["~/storage/downloads/sukusta/mvtimeline", "assets/package/mvtimeline",
                          "~/storage/downloads/sukusta/livetimeline", "assets/package/livetimeline"],
                "ext": (".sifasmv", ".zip")},
    # The hosted SIFAC songs (.zip) and stages (.bin), and sifac-kit.zip: adminui.tools.sifac.
    "sifac":   {"module": None, "folder": "sifac",
                "scans": ["~/storage/downloads/sukusta/sifac", "assets/package/sifac"], "ext": (".zip", ".bin", ".sifasmv")},
}


def _checked_dirs(folders):
    if os.environ.get("ELICHIKA_NAS") == "1":
        from adminui.nas_policy import check_folder
        for folder in folders:
            check_folder(folder, configured_root(), os.getcwd())
    return folders


def _dirs(spec):
    return _checked_dirs([resolve_library_alias(s) for s in spec["scans"]])


def running_on_android():
    """Chaquopy's Python 3.13 reports 'android'; older builds only add getandroidapilevel."""
    return sys.platform == "android" or hasattr(sys, "getandroidapilevel")


# Add files on Android: <runtime>/addon-uploads (see private_upload_dir).
ANDROID_UPLOADS = "addon-uploads"


def private_upload_dir():
    """Android's Add files folder, shared by every installer: <runtime>/addon-uploads.

    Shared Download/sukusta is MediaProvider FUSE on Android 11-15. It refuses
    every rename flag (EINVAL) and has no hard links, so an upload cannot be
    published there without the risk of replacing a file. This folder is on the
    app's own filesystem, where an exclusive rename works. It is the private
    counterpart of the shared addons folder:
    - _candidate_dirs looks it up first, so a name Add files returned always
      installs the uploaded bytes, as addons/ does on desktop;
    - no installer copies into it (it is not a scan folder), so an install never
      overwrites an upload;
    - it is outside the game data that payload updates and Reset Server move,
      fingerprint and replace (payload_db_upgrade.MANAGED), so an upload neither
      races a reset nor disappears with one, like a file dropped by hand.
    """
    from adminui.jobs import MANAGER

    return os.path.join(os.path.realpath(MANAGER._runtime_root), ANDROID_UPLOADS)


def _candidate_dirs(key):
    """Every folder a chosen file might already sit in: the shared addons drop
    folder plus the installer's own per-type folders (suit / live / ...)."""
    # An explicit app library wins even when the module was imported before the
    # launcher selected it. DROP_DIR remains the legacy, patchable fallback.
    drop = (library_path("addons") if configured_root() is not None
            else os.path.abspath(os.path.expanduser(DROP_DIR)))
    folders = [drop] + _dirs(INSTALLERS[key])
    # Keep existing installer locations first for duplicate names. The viewer
    # supplies a verified source path when installing directly from a session.
    if key == "costume" and configured_root() is not None:
        exports = library_path("mods")
        if os.path.isdir(exports) and not os.path.islink(exports):
            folders.append(exports)
    if running_on_android():
        first = [private_upload_dir()]
        if key == "mvsong":
            # Earlier Android builds published Install MV uploads here and
            # looked it up first. Nothing copies into it, so keeping its place
            # keeps what those uploads' names resolve to.
            first.append(os.path.join(os.path.dirname(first[0]), "assets", "package", "mvsong"))
        folders = first + [path for path in folders if os.path.abspath(path) not in first]
    return _checked_dirs(folders)


def _addon_file(path):
    if os.environ.get("ELICHIKA_NAS") == "1":
        from adminui.nas_policy import regular_addon
        return regular_addon(path)
    return os.path.isfile(path)


def _locate(key, name):
    """First existing path of `name` across this installer's candidate folders."""
    _checked_addon_name(name)
    for d in _candidate_dirs(key):
        p = os.path.join(d, name)
        if _addon_file(p):
            return p
    return None


def _list_candidates(key):
    """List this installer's kind of file (its "ext") across its per-type folder + the shared
    addons folder, so files dropped either way (the original sukusta/suit etc. or
    the in-app picker's addons/) all show up. De-duplicated by filename."""
    seen, out = set(), []
    for d in _candidate_dirs(key):
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if name in seen:
                continue
            if _addon_file(os.path.join(d, name)) and name.lower().endswith(INSTALLERS[key]["ext"]):
                seen.add(name)
                out.append({"value": name, "label": name})
    return out


def options_for(key):
    """Build the dropdown's options function for one installer (bound to its key
    so the server's single per-tool options callback lists the right folders)."""
    return lambda params: _list_candidates(key)


class _Answers:
    """Prompt-aware fake input()."""

    def __init__(self, do_backup, lang=None):
        self.do_backup = do_backup
        self.lang = lang

    def __call__(self, prompt=""):
        p = str(prompt).lower()
        if self.lang is not None and ("number corresponding you want" in p or "choose" in p):
            return self.lang
        if "select zip" in p or "number corresponding" in p or "sql file" in p or ("zip" in p and "number" in p):
            return "1"  # the listing patch leaves exactly one file visible
        if "proceed" in p or "add this" in p or "want add" in p:
            return "y"
        if "backup" in p:
            return "y" if self.do_backup else "n"
        return ""  # everything else (e.g. "Press Enter to Continue") -> continue


def _patched_listing(scan_dirs, only):
    """Context-free patch of os.listdir/os.walk that, for the given scan dirs,
    shows only the single file `only`. Returns (restore_fn)."""
    real_listdir, real_walk = os.listdir, os.walk
    targets = set(scan_dirs)

    def fake_listdir(path="."):
        if os.path.abspath(path) in targets:
            return [only]
        return real_listdir(path)

    def fake_walk(top, *a, **k):
        if os.path.abspath(top) in targets:
            yield (top, [], [only])
            return
        yield from real_walk(top, *a, **k)

    os.listdir, os.walk = fake_listdir, fake_walk

    def restore():
        os.listdir, os.walk = real_listdir, real_walk

    return restore


def _reload(module_name):
    sys.modules.pop(module_name, None)
    return importlib.import_module(module_name)


def _force_cli_mode():
    """Use numbered-file selection without spoofing an operating system."""
    had = CLI_MODE_ENV in os.environ
    old = os.environ.get(CLI_MODE_ENV, "")
    os.environ[CLI_MODE_ENV] = "cli"

    def restore():
        if had:
            os.environ[CLI_MODE_ENV] = old
        else:
            os.environ.pop(CLI_MODE_ENV, None)

    return restore


def _checked_addon_name(name):
    if (not isinstance(name, str) or not name or name in (".", "..") or
            name != os.path.basename(name) or "\\" in name or
            any(unicodedata.category(char).startswith("C") for char in name)):
        raise ValueError("Choose add-on filenames from the installer list, without filesystem paths.")
    return name


def _addon_list(raw):
    """Normalise the 'addon' param into a list of filenames. Accepts a single
    filename (single-select installers) or a list (multi-select ones)."""
    values = raw if isinstance(raw, (list, tuple)) else ([] if raw is None or raw == "" else [raw])
    if len(values) > 128 or any(not isinstance(value, str) for value in values):
        raise ValueError("Choose up to 128 add-on filenames from the installer list.")
    return list(dict.fromkeys(_checked_addon_name(value.strip()) for value in values if value.strip()))


def _file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def _language(job):
    """The language of the page; the 3D view's jobs do not carry it."""
    return getattr(job, "lang", None) or os.environ.get("SIFAS_LANG")


def _sentence(error, job):
    """An addon_zip.AddonError or a unity_platforms.CannotFit in the job's language."""
    if isinstance(error, CannotFit):
        return sentence([error.note], _language(job))
    if not hasattr(error, "values"):
        return str(error)
    return i18n.tr(error.text, _language(job)).format(**error.values)


# Add files saves a second upload of a name as name-<32 hex>.ext (addon_files._collision_name).
_UPLOAD_COPY = re.compile(r"-[0-9a-f]{32}(?=\.[^.]+$)")


def shown_name(name):
    """The name the user picked, for messages only: the list and the values keep the stored name."""
    return _UPLOAD_COPY.sub("", name)


# The tower script greets its developer first; that is not for the user of the page.
_BANNER = ("This script sucks.", "If you could make it suck less, that would be awesome.", "Specifically: outdated code")


class _Plain:
    """Where a legacy script prints to: the job's log, without the notes to other developers and with the
    name of the file as the user picked it."""

    def __init__(self, job, chosen):
        self.job, self.chosen, self.shown = job, chosen, shown_name(chosen)

    def log(self, line):
        if not str(line).strip().startswith(_BANNER):
            self.job.log(str(line).replace(self.chosen, self.shown))


# What a failed run says about the server, so that nobody is left with a game that cannot connect.
SERVER_STOPPED = "The server is stopped now. Start it again with “Start server”."
SERVER_NOT_STOPPED = "The server was not stopped."
CHOOSE_FIRST = "Choose a file first. Use “Add files” to bring one in from this device."
NOT_FOUND = "{name} was not found. Press ↻ to reload the list, or add the file again with “Add files”."
NOT_ALL_FOUND = "{key}: installed {done}/{total} file(s). These chosen files were not found: {names}. Add them again with “Add files”."
INSTALLER_FAILED = ("Could not install {name}: the installer failed (exit {code}). "
                    "Check that this file was made for this installer, then try again.")
CANCELLED_AFTER = "{key}: cancelled after {done}/{total} file(s)."
CANCELLED_EARLY = ("The costume installation was cancelled before it finished. If the server had been stopped already, "
                   "it is still stopped: start it again with “Start server”.")


def server_note(stopped, lang):
    """What a run that failed or was cancelled says about the server. The iOS app stops its server for every job
    and starts it again only after one that succeeded."""
    whole_job = getattr(serverctl._controller, "restart_is_pending", bool)
    return i18n.tr(SERVER_STOPPED if stopped or whole_job() else SERVER_NOT_STOPPED, lang)


def joined(*sentences):
    """Sentences one after another; Japanese ones end with their own full stop and take no space."""
    text = ""
    for sentence in filter(None, sentences):
        text += ("" if not text or text.endswith(("。", "）")) else " ") + sentence
    return text


def _told(error, job, stopped):
    """The same kind of error as one translated message. It ends with what happened to the server, unless
    `stopped` is None: then the message is about the server itself."""
    if getattr(error, "server_told", False) or type(error) not in (ValueError, RuntimeError, FileNotFoundError) \
            or len(error.args) != 1 or not isinstance(error.args[0], str):
        return error
    lang = _language(job)
    words = [i18n.tr(error.args[0], lang)]
    if stopped is not None:
        words.append(server_note(stopped, lang))
    told = type(error)(joined(*words))
    told.server_told = True
    return told


# _install_one: the costumes of the file are installed already and lack nothing.
KNOWN = "known"
PARTLY = "costume installer only installed {installed}/{planned} addons from {name}; check the log. {refused}"
NOT_INSTALLED = "costume installer did not install {name}; check the log"


def _install_one(job, key, spec, chosen, do_backup, *, source_path=None, expected_sha256=None, base_live_id=None):
    """Install a single addon file. Returns True on success, KNOWN when there was nothing left to do, and False if
    the file couldn't be located (logged and skipped so a batch keeps going)."""
    # Viewer-created packages are already source-bound. They must never be
    # resolved again by a basename that another drop folder could shadow.
    src = source_path if source_path is not None else _locate(key, chosen)
    if not src:
        job.log(f"[{key}] SKIP {chosen}: not found in the drop folders")
        return False
    if expected_sha256 is not None and _file_sha256(src) != expected_sha256:
        raise ValueError("The selected costume package changed before installation.")
    if key == "live":
        from adminui.jobs import MANAGER
        from live_addon_clone import install_reused_live, read_reuse_config

        try:
            config = read_reuse_config(src, base_live_id=base_live_id)
        except ValueError as error:  # not a ZIP, or its settings cannot be read
            raise ValueError(f"{shown_name(chosen)}: {i18n.tr(str(error), _language(job))}") from error
        if config is not None:
            result = install_reused_live(Path(MANAGER._runtime_root), src, base_live_id=base_live_id,
                                         config=config, backup=do_backup, log=job.log)
            job.log(f"[live] Installed live ID: {result['liveId']}")
            costume_prepare.tell(chosen, result.get("notes", ()))
            return True
    if key == "costume":
        from costume_face_installer import is_generated_face_package, install_package as install_face
        from costume_scene_installer import is_scene_package, install_package
        # Never copy a scene envelope into the legacy text-executing path.
        # The same source-bound file and digest reach the strict installer.
        scene = is_scene_package(src)
        if scene or is_generated_face_package(src):
            try:
                if scene:
                    result = job.scene_install_result = install_package(src, expected_sha256, do_backup=do_backup, log=job.log)
                else:
                    result = job.face_install_result = install_face(src, expected_sha256, do_backup=do_backup, log=job.log,
                                                                    should_stop=job.should_stop)
            except AddonError as error:
                raise ValueError(f"{shown_name(chosen)}: {_sentence(error, job)}") from error
            costume_prepare.tell(chosen, result["notes"])
            add_output = getattr(job, "add_output", None)
            if callable(add_output):
                add_output(result["receipt_path"])
            return True if result["installed"] else KNOWN
    scans = _dirs(spec)
    for d in scans:
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, chosen)
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copy2(src, dst)
        if expected_sha256 is not None and _file_sha256(dst) != expected_sha256:
            raise ValueError("The costume installer input does not match the saved Mod ZIP.")

    job.log(f"[{key}] installing {shown_name(chosen)}")
    restore_listing = _patched_listing(scans, chosen)
    restore_env = _force_cli_mode()
    real_input = builtins.input
    builtins.input = _Answers(do_backup)
    module = None
    try:
        with guard("."), capture_stdout(_Plain(job, chosen)):
            module = _reload(spec["module"])
    except SystemExit as exc:
        if isinstance(exc.code, ValueError):  # addon_zip.AddonError: a sentence about this ZIP
            raise ValueError(f"{shown_name(chosen)}: {_sentence(exc.code, job)}") from exc
        if exc.code not in (None, 0):
            raise RuntimeError(i18n.tr(INSTALLER_FAILED, _language(job)).format(name=shown_name(chosen), code=exc.code)) from exc
        job.log("(installer exited successfully)")
    except AddonError as exc:  # the game data is in use, or the disk is full
        raise RuntimeError(f"{shown_name(chosen)}: {_sentence(exc, job)}") from exc
    except Exception as exc:
        failed = AddonError(FAILED, reason=f"{type(exc).__name__}: {exc}")
        raise RuntimeError(f"{shown_name(chosen)}: {_sentence(failed, job)}") from exc
    finally:
        from addon_store import undo

        undo()  # an installer that stopped before its commit() leaves nothing behind
        builtins.input = real_input
        restore_listing()
        restore_env()
    if key == "costume":
        # This legacy script catches some invalid archives and skips failed
        # nested addons without raising. Its completion counters are the source
        # of truth; a normal import alone does not prove installation succeeded.
        refused = " ".join(f"{name}: {_sentence(error, job)}" for name, error in getattr(module, "problems", ()))
        planned = len(getattr(module, "batch_proccess_list", []))
        known = getattr(module, "known_count", 0)
        if not getattr(module, "mod_installed", False) and not known:
            if refused:
                raise ValueError(refused)
            raise RuntimeError(i18n.tr(NOT_INSTALLED, _language(job)).format(name=chosen))
        installed = getattr(module, "installed_count", planned) + known
        if installed < planned:
            raise RuntimeError(i18n.tr(PARTLY, _language(job)).format(
                installed=installed, planned=planned, name=chosen, refused=refused).rstrip())
    if expected_sha256 is not None and _file_sha256(src) != expected_sha256:
        raise ValueError("The costume package changed during installation. Check the backup before restarting.")
    return KNOWN if key == "costume" and known == planned else True


def _run_installer(job, key, params):
    job.install_stage = "before"
    try:
        return _run_chosen(job, key, params)
    except (ValueError, RuntimeError, FileNotFoundError) as error:
        # _run_install_batch has said it already for everything that failed after the server was stopped.
        # Only what failed before it may say that the server was left alone.
        told = _told(error, job, stopped=False) if job.install_stage == "before" else error
        if told is error:
            raise
        raise told from error


def _run_chosen(job, key, params):
    spec = INSTALLERS[key]
    chosen_list = _addon_list(params.get("addon"))
    if not chosen_list:
        raise ValueError(CHOOSE_FIRST)
    ensure_repo_on_path()

    # Don't stop the server for a batch where nothing can be found (a no-op install
    # shouldn't take the server down as a side effect).
    if not any(_locate(key, c) for c in chosen_list):
        raise FileNotFoundError(i18n.tr(NOT_FOUND, _language(job)).format(name=shown_name(chosen_list[0])))

    # Existing API/CLI callers retain their supplied ZIP thumbnail. The native
    # form explicitly enables HQ 3D by default and supplies its render plan.
    if key == "costume" and params.get("auto_thumbnail", False):
        from adminui.tools.costume_thumbnail import install_inputs
        try:
            with install_inputs(job, params) as thumbnails:
                return _run_costumes(job, params, spec, chosen_list, thumbnails)
        except ValueError:
            if job.should_stop():
                return i18n.tr(CANCELLED_EARLY, _language(job))
            raise
    if key == "costume":
        return _run_costumes(job, params, spec, chosen_list)
    if key in ("card", "live", "db"):
        with costume_prepare.session(language=_language(job)) as versions:
            for path in [_locate(key, chosen) for chosen in chosen_list] if key == "card" else ():
                if path is not None:
                    versions.prepare(path, ("costume_file", "rina_unmask_costume_file"))
            result = _run_install_batch(job, key, params, spec, chosen_list)
            say = {"card": costume_prepare.card_result, "live": partial(costume_prepare.part_result, "jacket"), "db": sentence}[key]
            lines = [say(told.notes, versions.language) for told in versions.told]
            return "\n".join(filter(None, [result, *lines]))
    return _run_install_batch(job, key, params, spec, chosen_list)


CANCELLED = "Cancelled before anything was installed."
ALREADY = "Nothing new was installed. If the server was running, start it again."
INSTALLED = "{key}: installed {done}/{total} file(s) — {tail}"
TAILS = ("restart the server to apply.", "server restart requested.", "server restarted.", "server remains stopped.")


def _run_costumes(job, params, spec, chosen_list, thumbnails=None):
    """Make the versions for both games, which takes a while, then stop the server and install."""
    make_from = params.get("make_from") or None
    if make_from not in (None, "android", "ios"):
        raise ValueError("make_from is android or ios.")
    if make_from and len(chosen_list) > 1:
        raise ValueError("Choose one add-on for make_from.")  # never a choice for a ZIP nobody asked about
    with costume_prepare.session(make_from=make_from, only=params.get("make_from_inside") or None, language=_language(job)) as versions:
        if not _complete_costumes(job, versions, [
                (chosen, thumbnails[chosen]["output_path"] if thumbnails else _locate("costume", chosen)) for chosen in chosen_list]):
            return joined(i18n.tr(CANCELLED, _language(job)), server_note(False, _language(job)))
        result = _run_install_batch(job, "costume", params, spec, chosen_list, thumbnails)
        return "\n".join([result, *_costume_notes(job, versions.told)])


def _complete_costumes(job, versions, files):
    """False when the job was cancelled. A ZIP that cannot be installed is refused here, while nothing has changed."""
    from costume_scene_installer import is_scene_package, prepare_versions
    for index, (chosen, path) in enumerate(files):
        shared_board = path is not None and is_scene_package(path)
        if shared_board:
            if job.should_stop():
                return False
            job.log(f"[costume] Preparing {chosen} for the Android and the iOS game")
            try:
                prepare_versions(path, versions)
            except CannotFit as error:
                raise ValueError(f"{shown_name(chosen)}: {_sentence(error, job)}") from error
        try:
            for name, data in () if path is None or shared_board else costume_prepare.addons(path):
                if job.should_stop():
                    return False
                job.log(f"[costume] Preparing {name} for the Android and the iOS game")
                with capture_stdout(job):  # it can download the original of a face
                    problem = versions.complete(data).problem
                    if versions.wish(name) and problem is None:
                        problem = versions.complete(data, versions.wish(name)).problem
                if problem is not None and name == os.path.basename(path):  # of a ZIP with several costumes the others install
                    raise ValueError(f"{shown_name(chosen)}: {_sentence(problem, job)}") from problem
        except (zipfile.BadZipFile, RuntimeError, EOFError, NotImplementedError, zlib.error):
            raise ValueError(f"{shown_name(chosen)}: {i18n.tr(DAMAGED, _language(job))}") from None
        except OSError as error:
            job.log(f"[costume] {chosen}: {error}")  # the installation says what is wrong
        job.progress(index + 1, len(files))
    return not job.should_stop()


def grouped(told, lang, named=True):
    """One paragraph for all costumes with the same things to say."""
    texts = {}
    for name, notes, *_ in told:
        texts.setdefault(sentence(notes, lang), []).append(name)
    return [(", ".join(names) + ": " if named else "") + words for words, names in texts.items() if words]


def _costume_notes(job, told):
    """What there is to say about the add-ons, and the offer to choose between the two models of each one."""
    lang, job.offers = _language(job), []
    for name, notes, file, inside in told:
        sources = [note["A"] for note in notes if note["kind"] == "made_before"]  # the user chose this model before
        if sources or any(note["kind"] in ("different", "unsure") and not note.get("usual") for note in notes):
            job.offers += [{"label": (name + ": " if len(told) > 1 else "") + text("remake", lang, A=platform, B=other(platform)),
                            "params": {"addon": [file], "make_from": platform, **({"make_from_inside": name} if inside else {})}}
                           for platform in ("android", "ios") if platform not in sources]
    return grouped(told, lang, len(told) > 1)


def _run_install_batch(job, key, params, spec, chosen_list, thumbnails=None):
    live_options = {}
    if key == "live":
        base_live_id = params.get("base_live_id")
        if isinstance(base_live_id, str):
            value = base_live_id.strip()
            if value and (len(value) > 19 or not value.isascii() or not value.isdecimal()):
                raise ValueError("Enter a positive base live ID.")
            base_live_id = int(value) if value else None
        if base_live_id is not None:
            if type(base_live_id) is not int or base_live_id <= 0:
                raise ValueError("Enter a positive base live ID.")
            live_options["base_live_id"] = base_live_id

    # A file that is plainly not a ZIP is refused while the server is still running.
    for chosen in chosen_list if spec["ext"] == ".zip" and thumbnails is None else ():
        path = _locate(key, chosen)
        if path is not None and os.path.isfile(path) and not zipfile.is_zipfile(path):
            raise ValueError(f"{shown_name(chosen)}: {i18n.tr(DAMAGED, _language(job))}")
    want_restart = key == "costume" and bool(params.get("restart_server", False))
    stops = bool(params.get("stop_server", True)) or want_restart
    stage = ["before"]  # "installing": the server has been stopped (if it is to be); "after": only the restart is left
    try:
        return _install_batch(job, key, params, spec, chosen_list, thumbnails, live_options, stage)
    except (ValueError, RuntimeError, FileNotFoundError) as error:
        # Before and after, the error is about the server itself and says what state it is in.
        told = _told(error, job, stopped=stops if stage[0] == "installing" else None)
        if told is error:
            raise
        raise told from error
    finally:
        job.install_stage = stage[0]


def _install_batch(job, key, params, spec, chosen_list, thumbnails, live_options, stage):
    want_backup = bool(params.get("backup", True))
    want_restart = key == "costume" and bool(params.get("restart_server", False))
    total = len(chosen_list)
    done = known = 0
    missing = []
    cancelled = False
    # Hold process control around the entire batch. The Android service confirms
    # exit before DB writes and restarts only after every installer succeeds.
    with installation_server(job.log, stop=params.get("stop_server", True),
                             restart=want_restart) as server:
        stage[0] = "installing"
        job.progress(0, total)
        for i, chosen in enumerate(chosen_list):
            if job.should_stop():
                cancelled = True
                break
            costume_prepare.installing(chosen)
            # Back up before the first actual install — missing selections do
            # not consume the batch's single backup.
            if thumbnails is not None:
                item = thumbnails[chosen]
                if _file_sha256(item["source_path"]) != item["source_sha256"]:
                    raise ValueError("The selected costume ZIP changed after its thumbnail was rendered: " + chosen)
                installed = _install_one(job, key, spec, os.path.basename(item["output_path"]),
                    do_backup=(want_backup and done == 0), source_path=item["output_path"], expected_sha256=item["sha256"])
            else:
                installed = _install_one(job, key, spec, chosen, do_backup=(want_backup and done == 0), **live_options)
            if installed == KNOWN:
                known += 1
            elif installed:
                done += 1
            else:
                missing.append(chosen)
            job.progress(i + 1, total)
        cancelled = cancelled or job.should_stop()
        server.restart_allowed = not cancelled
        if missing and not cancelled:
            raise FileNotFoundError(i18n.tr(NOT_ALL_FOUND, _language(job)).format(
                key=key, done=done, total=total, names=", ".join(shown_name(name) for name in missing)))
        stage[0] = "after"

    lang = _language(job)
    if cancelled:
        stopped = want_restart or params.get("stop_server", True)
        return joined(i18n.tr(CANCELLED_AFTER, lang).format(key=key, done=done, total=total),
                      server_note(stopped, lang))
    if known and not done and not want_restart:
        return i18n.tr(ALREADY, lang)
    return i18n.tr(INSTALLED, lang).format(key=key, done=done, total=total, tail=restart_note(server, want_restart, lang))


def restart_note(server, wanted, lang):
    return i18n.tr(TAILS[0 if not wanted else 1 if server.restart_pending else 2 if server.restarted else 3], lang)


def run_costume(job, params):
    return _run_installer(job, "costume", params)


def run_costume_file(job, source_path, expected_sha256, *, restart_server=False):
    """Install exactly a completed viewer package; not a public tool adapter."""
    source_path = os.path.realpath(source_path)
    if (not os.path.isfile(source_path) or not source_path.lower().endswith(".zip")
            or not isinstance(expected_sha256, str) or len(expected_sha256) != 64):
        raise ValueError("Choose a completed costume Mod ZIP.")
    ensure_repo_on_path()
    if job.should_stop():
        raise ValueError("Costume installation was cancelled before writing.")
    if _file_sha256(source_path) != expected_sha256:
        raise ValueError("The selected costume package changed before installation.")
    # A copy with another name is a costume of its own, because the page offers that.
    with costume_prepare.session(language=_language(job), copies=True) as versions:
        if not _complete_costumes(job, versions, [(os.path.basename(source_path), source_path)]):
            raise ValueError("Costume installation was cancelled before writing.")
        with installation_server(job.log, stop=True, restart=restart_server) as server:
            job.progress(0, 1)
            installed = _install_one(job, "costume", INSTALLERS["costume"], os.path.basename(source_path), True,
                                     source_path=source_path, expected_sha256=expected_sha256)
            server.restart_allowed = not job.should_stop()
            job.progress(1, 1)
        notes = "\n".join(_costume_notes(job, versions.told))
    if installed == KNOWN:
        raise ValueError(notes)
    return "\n".join(filter(None, [i18n.tr("Costume added to the game.", _language(job)), notes]))


def run_live(job, params):
    return _run_installer(job, "live", params)


def run_card(job, params):
    return _run_installer(job, "card", params)


def run_tower(job, params):
    return _run_installer(job, "tower", params)


def run_db(job, params):
    return _run_installer(job, "db", params)


# --- JP client dictionary swap (no file input; pick a source language) --------
_LANGS = {"en": "1", "ko": "2", "zh": "3", "th": "4"}


def run_dictionary(job, params):
    """replace_jp_client_dictionary swaps the JP client text to another language's.
    It prints a 1-4 language menu and a 'press enter to change' confirm."""
    ensure_repo_on_path()
    lang = (params.get("language") or "en").strip()
    num = _LANGS.get(lang)
    if not num:
        raise ValueError("language must be one of en/ko/zh/th")
    if params.get("stop_server", True):
        stop_server(job.log)
    job.log(f"[dictionary] swapping JP client text to: {lang}")
    restore_env = _force_cli_mode()
    real_input = builtins.input
    builtins.input = _Answers(False, lang=num)
    try:
        with capture_stdout(job):
            _reload("replace_jp_client_dictionary")
    except SystemExit as exc:
        job.log(f"(exited: {exc})")
    finally:
        builtins.input = real_input
        restore_env()
    return i18n.tr("Dictionary swap complete — restart the server. (Swap back to ja to revert.)", _language(job))
