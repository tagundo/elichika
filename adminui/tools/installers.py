"""Adapters that run the interactive Developer-Menu tools (costume / live / card /
tower / camera-timeline / db installers, and the JP dictionary swap) from the web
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
  * a prompt-aware fake input() answers the rest (proceed / backup / platform);
  * the module is (re)imported so it executes end to end, stdout captured.

The apps select their own library with SUKUSTA_DIR; ordinary CLI paths remain
available without pretending that a desktop process is running in Termux.
"""
import builtins
import hashlib
import importlib
import os
import shutil
import sys
import unicodedata
from pathlib import Path

from adminui.serverctl import installation_server, stop_server
from adminui.tools.common import capture_stdout, ensure_repo_on_path
from sukusta_paths import CLI_MODE_ENV, configured_root, library_path, resolve_library_alias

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
    "camera":  {"module": "camera_live_timeline_replacer", "folder": "livetimeline",
                "scans": ["~/storage/downloads/sukusta/livetimeline", "assets/package/livetimeline"], "ext": ".zip"},
    "db":      {"module": "elichika_db_importer", "folder": "sql",
                "scans": ["~/storage/downloads/sukusta/sql", "assets/package/sql"], "ext": ".sql"},
    "mvsong":  {"module": None, "folder": "mvsong",
                "scans": ["~/storage/downloads/sukusta/mvsong", "assets/package/mvsong"], "ext": (".sifasmv", ".zip")},
    # MV timeline packs (.sifasmv) and old livetimeline zips: adminui.tools.mv_timeline, no legacy module.
    "mvpack":  {"module": None, "folder": "mvtimeline",
                "scans": ["~/storage/downloads/sukusta/mvtimeline", "assets/package/mvtimeline",
                          "~/storage/downloads/sukusta/livetimeline", "assets/package/livetimeline"],
                "ext": (".sifasmv", ".zip")},
}


def _dirs(spec):
    return [resolve_library_alias(s) for s in spec["scans"]]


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
    if running_on_android():
        first = [private_upload_dir()]
        if key == "mvsong":
            # Earlier Android builds published Install MV uploads here and
            # looked it up first. Nothing copies into it, so keeping its place
            # keeps what those uploads' names resolve to.
            first.append(os.path.join(os.path.dirname(first[0]), "assets", "package", "mvsong"))
        folders = first + [path for path in folders if os.path.abspath(path) not in first]
    return folders


def _locate(key, name):
    """First existing path of `name` across this installer's candidate folders."""
    _checked_addon_name(name)
    for d in _candidate_dirs(key):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return None


def _list_candidates(key):
    """List .zip/.sql files across the installer's per-type folder + the shared
    addons folder, so files dropped either way (the original sukusta/suit etc. or
    the in-app picker's addons/) all show up. De-duplicated by filename."""
    seen, out = set(), []
    for d in _candidate_dirs(key):
        if not os.path.isdir(d):
            continue
        for name in sorted(os.listdir(d)):
            if name in seen:
                continue
            if os.path.isfile(os.path.join(d, name)) and name.lower().endswith((".zip", ".sql")):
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
        if "platform" in p or "android" in p or "[a]ndroid" in p:
            return "b"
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


def _install_one(job, key, spec, chosen, do_backup, *, source_path=None, expected_sha256=None, base_live_id=None):
    """Install a single addon file. Returns True on success, False if the file
    couldn't be located (logged and skipped so a batch keeps going)."""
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

        config = read_reuse_config(src, base_live_id=base_live_id)
        if config is not None:
            result = install_reused_live(Path(MANAGER._runtime_root), src, base_live_id=base_live_id,
                                         config=config, backup=do_backup, log=job.log)
            job.log(f"[live] Installed live ID: {result['liveId']}")
            return True
    if key == "costume":
        from costume_scene_installer import is_scene_package, install_package
        if is_scene_package(src):
            # Never copy a scene envelope into the legacy text-executing path.
            # The same source-bound file and digest reach the strict installer.
            result = install_package(src, expected_sha256, do_backup=do_backup, log=job.log)
            job.scene_install_result = result
            add_output = getattr(job, "add_output", None)
            if callable(add_output):
                add_output(result["receipt_path"])
            return True
        from costume_face_installer import is_generated_face_package, install_package as install_face
        if is_generated_face_package(src):
            result = install_face(src, expected_sha256, do_backup=do_backup, log=job.log,
                                  should_stop=job.should_stop)
            job.face_install_result = result
            add_output = getattr(job, "add_output", None)
            if callable(add_output):
                add_output(result["receipt_path"])
            return True
    scans = _dirs(spec)
    for d in scans:
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, chosen)
        if os.path.abspath(src) != os.path.abspath(dst):
            shutil.copy2(src, dst)
        if expected_sha256 is not None and _file_sha256(dst) != expected_sha256:
            raise ValueError("The costume installer input does not match the saved Mod ZIP.")

    job.log(f"[{key}] installing {chosen}")
    restore_listing = _patched_listing(scans, chosen)
    restore_env = _force_cli_mode()
    real_input = builtins.input
    builtins.input = _Answers(do_backup)
    module = None
    try:
        with capture_stdout(job):
            module = _reload(spec["module"])
    except SystemExit as exc:
        if exc.code not in (None, 0):
            raise RuntimeError(f"{key} installer failed for {chosen} (exit {exc.code})") from exc
        job.log("(installer exited successfully)")
    finally:
        builtins.input = real_input
        restore_listing()
        restore_env()
    if key == "costume":
        # This legacy script catches some invalid archives and skips failed
        # nested addons without raising. Its completion counters are the source
        # of truth; a normal import alone does not prove installation succeeded.
        if not getattr(module, "mod_installed", False):
            raise RuntimeError(f"costume installer did not install {chosen}; check the log")
        planned = len(getattr(module, "batch_proccess_list", []))
        installed = getattr(module, "installed_count", planned)
        if installed < planned:
            raise RuntimeError(f"costume installer only installed {installed}/{planned} addons "
                               f"from {chosen}; check the log")
    if expected_sha256 is not None and _file_sha256(src) != expected_sha256:
        raise ValueError("The costume package changed during installation. Check the backup before restarting.")
    return True


def _run_installer(job, key, params):
    spec = INSTALLERS[key]
    folder = spec.get("folder", "addons")
    chosen_list = _addon_list(params.get("addon"))
    if not chosen_list:
        raise ValueError(f"Select a file first (drop it into Download/sukusta/{folder} or …/addons).")
    ensure_repo_on_path()

    # Don't stop the server for a batch where nothing can be found (a no-op install
    # shouldn't take the server down as a side effect).
    if not any(_locate(key, c) for c in chosen_list):
        raise FileNotFoundError(
            f"{chosen_list[0]} not found in Download/sukusta/{folder} or …/addons.")

    # Existing API/CLI callers retain their supplied ZIP thumbnail. The native
    # form explicitly enables HQ 3D by default and supplies its render plan.
    if key == "costume" and params.get("auto_thumbnail", False):
        from adminui.tools.costume_thumbnail import install_inputs
        try:
            with install_inputs(job, params) as thumbnails:
                return _run_install_batch(job, key, params, spec, chosen_list, thumbnails)
        except ValueError:
            if job.should_stop():
                return "costume: cancelled before installation completed; server kept stopped if already stopped."
            raise
    return _run_install_batch(job, key, params, spec, chosen_list)


def _run_install_batch(job, key, params, spec, chosen_list, thumbnails=None):
    folder = spec.get("folder", "addons")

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

    want_backup = bool(params.get("backup", True))
    want_restart = key == "costume" and bool(params.get("restart_server", False))
    total = len(chosen_list)
    done = 0
    missing = []
    cancelled = False
    # Hold process control around the entire batch. The Android service confirms
    # exit before DB writes and restarts only after every installer succeeds.
    with installation_server(job.log, stop=params.get("stop_server", True),
                             restart=want_restart) as server:
        job.progress(0, total)
        for i, chosen in enumerate(chosen_list):
            if job.should_stop():
                cancelled = True
                break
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
            if installed:
                done += 1
            else:
                missing.append(chosen)
            job.progress(i + 1, total)
        cancelled = cancelled or job.should_stop()
        server.restart_allowed = not cancelled
        if missing and not cancelled:
            raise FileNotFoundError(
                f"{key}: installed {done}/{total} file(s); selected files not found in "
                f"Download/sukusta/{folder} or …/addons: {', '.join(missing)}")

    if cancelled:
        state = "; server kept stopped" if want_restart or params.get("stop_server", True) else ""
        return f"{key}: cancelled after {done}/{total} file(s){state}."
    if want_restart:
        tail = ("server restart requested." if server.restart_pending else
                "server restarted." if server.restarted else "server remains stopped.")
    else:
        tail = "restart the server to apply."
    return f"{key}: installed {done}/{total} file(s) — {tail}"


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
    with installation_server(job.log, stop=True, restart=restart_server) as server:
        job.progress(0, 1)
        _install_one(job, "costume", INSTALLERS["costume"], os.path.basename(source_path), True,
                     source_path=source_path, expected_sha256=expected_sha256)
        server.restart_allowed = not job.should_stop()
        job.progress(1, 1)
    return "Costume added to the game."


def run_live(job, params):
    return _run_installer(job, "live", params)


def run_card(job, params):
    return _run_installer(job, "card", params)


def run_tower(job, params):
    return _run_installer(job, "tower", params)


def run_camera(job, params):
    return _run_installer(job, "camera", params)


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
    return "Dictionary swap complete — restart the server. (Swap back to ja to revert.)"
