"""Backup adapter - wraps database_backup.backup_database_files()."""
import os

from adminui import i18n
from adminui.serverctl import stop_server
from adminui.tools.common import capture_stdout, ensure_repo_on_path

# English source strings; Korean and Japanese are in adminui.i18n (_UI_SAFETY_STRINGS).
NOTHING_TO_BACK_UP = ("No database files were found, so nothing was backed up. "
                      "Start the server once, then try again.")
BACKUP_FAILED = "The backup could not be made. The lines above say why."
BACKUP_DONE = "Backup saved. If the server is stopped, start it again"
BACKUP_DONE_MISSING = ("Backup saved, but {count} file(s) were not found and are not in it. "
                       "If the server is stopped, start it again")
BACKUP_FOLDER = "Saved in: {folder}."
_LOCATION = "Backup location: "  # the line database_backup prints with the new folder


class _Watch:
    """Passes the backup's own lines on to the job and remembers where the backup went."""

    def __init__(self, job):
        self._job, self.folder = job, ""

    def log(self, line):
        if str(line).startswith(_LOCATION):
            self.folder = str(line)[len(_LOCATION):].strip()
        self._job.log(line)


def _say(job, text, **values):
    text = i18n.tr(text, getattr(job, "lang", None))
    for name, value in values.items():
        text = text.replace("{" + name + "}", str(value))
    return text


def run_backup(job, params):
    ensure_repo_on_path()
    import database_backup as m

    # Nothing to copy: say so before the server is stopped and before an empty dated folder is made
    # (it would be offered in "Restore Database"). What a backup copies is not changed here.
    targets = list(m.backup_targets())
    found = [path for path in targets if os.path.exists(path)]
    if not found:
        raise RuntimeError(_say(job, NOTHING_TO_BACK_UP))

    if params.get("stop_server", True):
        stop_server(job.log)
    job.progress(0, 1)
    watch = _Watch(job)
    with capture_stdout(watch):
        ok = m.backup_database_files()
    job.progress(1, 1)
    if not ok:
        raise RuntimeError(_say(job, BACKUP_FAILED))
    missing = len(targets) - len(found)
    where = _say(job, BACKUP_FOLDER, folder=watch.folder) + " " if watch.folder else ""
    if missing:
        return where + _say(job, BACKUP_DONE_MISSING, count=missing)
    return where + _say(job, BACKUP_DONE)
