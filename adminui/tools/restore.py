"""Restore adapter - wraps database_restore.list_backup_folders() /
restore_from_backup()."""
import os
import re

from adminui import i18n
from adminui.serverctl import stop_server
from adminui.tools.common import capture_stdout, ensure_repo_on_path

# English source strings; Korean and Japanese are in adminui.i18n (_UI_SAFETY_STRINGS).
LABEL = "{when} · {count} files · {size} MB"
LABEL_PRE_RESTORE = "{when} · saved automatically just before a restore · {count} files · {size} MB"
RESTORE_DONE = ("Restore finished. The state from just before it was saved as {folder}. "
                "If the server is stopped, start it again, then connect the game again from its title screen")
RESTORE_FAILED = ("The restore did not finish: {count} file(s) could not be put back ({files}). "
                  "The game data may now be mixed. To return to the state from just before this restore, "
                  "restore the backup {folder}.")
# Nothing existed before the restore, so its automatic backup is empty and is not offered in the list.
RESTORE_DONE_NO_BEFORE = ("Restore finished. If the server is stopped, start it again, then connect the game again "
                          "from its title screen")
RESTORE_FAILED_NO_BEFORE = ("The restore did not finish: {count} file(s) could not be put back ({files}). "
                            "The game data may now be mixed. Choose another backup and restore again.")
RESTORE_EMPTY = ("This backup folder holds no backup files, so no game data was changed. "
                 "Choose another backup.")
RESTORE_SIFAC = ("Some SIFAC songs or stages of this backup have no files on this device any more. "
                 "Get them back with \"Update or repair SIFAC songs and stages\".")
_STAMP = re.compile(r"(\d{4}-\d{2}-\d{2})_(\d{2})-(\d{2})-(\d{2})(.*)")


def _module():
    ensure_repo_on_path()
    import database_restore as m
    return m


def _fill(text, lang, **values):
    text = i18n.tr(text, lang)
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def _contents(folder):
    """(files, bytes) of what a restore would read: hidden names are bookkeeping, as in restore_from_backup."""
    count = size = 0
    for root, dirs, files in os.walk(folder):
        dirs[:] = [name for name in dirs if not name.startswith(".")]
        for name in files:
            if name.startswith("."):
                continue
            count += 1
            try:
                size += os.path.getsize(os.path.join(root, name))
            except OSError:
                pass
    return count, size


def restore_options(params):
    """Populate the 'backup' dropdown with the available backup folders.

    The value stays the folder path (run_restore checks it against the list). The label says when the
    backup was made, in the digits of the folder name, how much is in it, and which ones the restore
    tool made by itself. Folders without any backup file are left out."""
    m = _module()
    lang = (params or {}).get("lang") or os.environ.get("SIFAS_LANG")
    out = []
    for p in m.list_backup_folders():
        count, size = _contents(p)
        if not count:
            continue
        name = os.path.basename(p)
        stamp = _STAMP.fullmatch(name)
        when = f"{stamp.group(1)} {stamp.group(2)}:{stamp.group(3)}:{stamp.group(4)}" if stamp else name
        megabytes = f"{size / 1048576:.1f}"
        out.append({"value": p,
                    "label": _fill(LABEL_PRE_RESTORE if "_pre_restore" in name else LABEL, lang,
                                   when=when, count=count, size=megabytes)})
    return out


def run_restore(job, params):
    m = _module()
    lang = getattr(job, "lang", None)
    backup = params.get("backup")
    if not backup:
        raise ValueError("choose a backup to restore")
    # only allow restoring a path we actually listed
    listed = {os.path.abspath(p) for p in m.list_backup_folders()}
    if os.path.abspath(backup) not in listed:
        raise ValueError("invalid backup selection")

    if params.get("stop_server", True):
        stop_server(job.log)
    # A historical snapshot no longer corresponds to the APK baseline recorded
    # by the managed updater. Mark it before the first replacement, including a
    # partially failed restore, so the next setup conservatively merges it again.
    # Standalone installations without that contract remain unaffected.
    from payload_db_upgrade import request_rebase
    request_rebase(os.getcwd(), reason="database_restore")
    job.progress(0, 1)
    with capture_stdout(job):
        result = m.restore_from_backup(backup)
    job.progress(1, 1)
    job.log(f"restored={len(result['restored'])}  skipped={len(result['skipped'])}  "
            f"failed={len(result['failed'])}")
    pre_backup = os.path.basename(str(result["pre_backup_path"]))
    way_back = bool(_contents(str(result["pre_backup_path"]))[0])
    if result["failed"]:
        # Which files are restored is unchanged; only the result is no longer reported as done.
        raise RuntimeError(_fill(RESTORE_FAILED if way_back else RESTORE_FAILED_NO_BEFORE, lang,
                                 count=len(result["failed"]),
                                 files=", ".join(str(name) for name in result["failed"]), folder=pre_backup))
    if not result["restored"] and not result["skipped"]:
        raise RuntimeError(_fill(RESTORE_EMPTY, lang))
    done = _fill(RESTORE_DONE if way_back else RESTORE_DONE_NO_BEFORE, lang, folder=pre_backup)
    # A backup holds the databases only: what was removed after it is listed again, but its files are gone.
    from adminui.tools import registry, sifac
    if registry.get_tool("repair_sifac") and sifac.files_missing(os.getcwd()):
        done = f"{done}\n{_fill(RESTORE_SIFAC, lang)}"
    return done
