"""Add files on Android, where the shared Download/sukusta folder is MediaProvider FUSE.

Android 11-15 MediaProvider (FuseDaemon.cpp do_rename) answers EINVAL to any
rename flag and has no hard links. These tests run the real AdminUI handler
with the Android flag set and with renameat2 failing like that under the shared
library. Each installer's upload must be published in the app-private
<runtime>/addon-uploads folder, appear in that tool's own file list, and reach
its installer exactly as a file dropped into Download/sukusta by hand does. The
name Add files returns must keep installing the uploaded bytes, and the upload
must survive payload updates and Reset Server like a hand-dropped file.
"""
from contextlib import closing
import ctypes
import errno
from email.message import Message
import io
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import types
import unittest
import uuid
from unittest.mock import patch
from urllib.parse import quote, urlencode
from http.client import HTTPConnection
import time
import zipfile

import payload_db_upgrade as payload
import sukusta_paths as paths
from adminui import addon_files as upload, serverctl
from adminui.jobs import JobManager
from adminui.server import Handler, ThreadingHTTPServer
from adminui.tools import installers, mv_timeline, registry
import unity_bundle_fixture


def _zip(text):
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w") as archive:
        archive.writestr("readme.txt", text)
    return stream.getvalue()


# tool id -> (installer key, chosen filename). Every Add files tool in the UI.
TOOLS = {
    "install_costume": ("costume", "dress.zip"),
    "install_live": ("live", "song.zip"),
    "install_card": ("card", "card.zip"),
    "install_tower": ("tower", "tower.zip"),
    "install_db": ("db", "patch.sql"),
    "install_mv_timeline_pack": ("mvpack", "timeline.sifasmv"),
    "install_mv_song_pack": ("mvsong", "song.sifasmv"),
}
LEGACY = ("costume", "live", "card", "tower", "db")
RENAME_NOREPLACE = 1
SAVE_FAILED = "The chosen file could not be saved in the add-on drop folder."
REPOSITORY = Path(__file__).resolve().parents[1]
# One Android Add files upload whose request body stalls after its first block.
STALLED_UPLOAD = """
import os, sys, time
runtime, library = sys.argv[1:3]
os.chdir(runtime)
os.environ["SUKUSTA_DIR"] = library
sys.getandroidapilevel = lambda: 34
import adminui.jobs
from adminui import addon_files
adminui.jobs.MANAGER = adminui.jobs.JobManager(runtime)

class Stalls:
    sent = False

    def read(self, size):
        if self.sent:
            time.sleep(600)
        self.sent = True
        return b"x" * min(size, 4096)
addon_files.store_upload("costume", "dress.zip", Stalls(), 64 * 1024 * 1024)
"""


def body(key, text="uploaded"):
    if key == "costume":  # it is prepared for both games before the installer gets it
        return unity_bundle_fixture.costume_zip({"body.unity": unity_bundle_fixture.model(text)}, costume_file="body.unity", chara_id=1)
    return f"-- {text}\n".encode() if key == "db" else _zip(f"{key} {text}")


def _database(path, statements):
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as connection:
        connection.executescript(statements)


def _kernel_renameat2():
    try:
        function = ctypes.CDLL(None, use_errno=True).renameat2
    except AttributeError:
        return None
    function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint)
    function.restype = ctypes.c_int
    return function


KERNEL_RENAMEAT2 = _kernel_renameat2() if os.path.isdir("/proc/self/fd") else None
REAL_CDLL = ctypes.CDLL


class MediaProviderFuse:
    """ctypes.CDLL(None) whose renameat2 fails like MediaProvider below the shared library.

    The app's private filesystem keeps the kernel's real RENAME_NOREPLACE, so a
    competing file there still makes the call fail with EEXIST.
    """

    def __init__(self, shared_root, *, private_too=False):
        self.calls = []

        def renameat2(old_fd, old, new_fd, new, flags):
            folder = Path(os.readlink(f"/proc/self/fd/{old_fd}"))
            shared = folder == shared_root or shared_root in folder.parents
            self.calls.append({"folder": folder, "name": os.fsdecode(new), "flags": int(flags), "shared": shared})
            if flags and (shared or private_too):
                ctypes.set_errno(errno.EINVAL)  # FuseDaemon do_rename: if (flags != 0) return EINVAL;
                return -1
            return KERNEL_RENAMEAT2(old_fd, old, new_fd, new, flags)

        self.libc = types.SimpleNamespace(renameat2=renameat2)

    def cdll(self, name, *args, **kwargs):
        return self.libc if name is None else REAL_CDLL(name, *args, **kwargs)


class Job:
    def __init__(self):
        self.logs = []

    def log(self, line):
        self.logs.append(line)

    def progress(self, done, total):
        pass

    def should_stop(self):
        return False


@unittest.skipIf(KERNEL_RENAMEAT2 is None, "needs Linux renameat2 and /proc/self/fd to model the app's private filesystem")
class AndroidAddFilesTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-android-upload-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        # PyServers.kt: SUKUSTA_DIR is shared Download/sukusta; the server's cwd is the app files dir.
        self.library = self.root / "storage/emulated/0/Download/sukusta"
        self.runtime = self.root / "data/data/com.tagundo.elichika/files"
        self.library.mkdir(parents=True)
        self.runtime.mkdir(parents=True)
        previous = Path.cwd()
        os.chdir(self.runtime)
        self.addCleanup(os.chdir, previous)
        environment = {key: value for key, value in os.environ.items()
                       if key not in ("PREFIX", paths.CLI_MODE_ENV)}
        environment.update({"SUKUSTA_DIR": str(self.library), "HOME": str(self.runtime)})
        for context in (patch.dict(os.environ, environment, clear=True),
                        patch("adminui.jobs.MANAGER", JobManager(self.runtime)),
                        patch.object(sys, "getandroidapilevel", lambda: 34, create=True),
                        patch.object(upload, "_BATCHES", upload.BatchTickets()),
                        patch.object(mv_timeline, "_song_pack_module",
                                     lambda: types.SimpleNamespace(is_song_pack=lambda path: Path(path).name.startswith("song")))):
            context.start()
            self.addCleanup(context.stop)
        previous_controller = serverctl._controller
        serverctl.register_controller(None)
        self.addCleanup(serverctl.register_controller, previous_controller)
        self.fuse = MediaProviderFuse(self.library)
        self.use_fuse(self.fuse)
        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 5)
        self.addCleanup(self.server.server_close)
        self.addCleanup(self.server.shutdown)

    def use_fuse(self, fuse):
        context = patch.object(ctypes, "CDLL", fuse.cdll)
        context.start()
        self.addCleanup(context.stop)

    @property
    def uploads(self):
        return self.runtime / "addon-uploads"

    def call(self, method, path, data=None, headers=None):
        port = self.server.server_address[1]
        connection = HTTPConnection("127.0.0.1", port, timeout=20)
        try:
            connection.request(method, path, body=data, headers={"Origin": f"http://127.0.0.1:{port}", **(headers or {})})
            reply = connection.getresponse()
            return reply.status, json.loads(reply.read())
        finally:
            connection.close()

    def add_file(self, tool, name, data):
        """The two requests app.js sends for one chosen file."""
        status, batch = self.call("POST", f"/api/addon-files/{tool}/batch?lang=en",
                                  json.dumps({"files": [{"name": name, "size": len(data)}]}).encode(),
                                  {"Content-Type": "application/json"})
        self.assertEqual(status, 200, batch)
        query = urlencode({"name": name, "batch": batch["token"], "index": 0, "lang": "en"})
        return self.call("POST", f"/api/addon-files/{tool}?{query}", data,
                         {"Content-Type": "application/octet-stream", "Content-Length": str(len(data))})

    def listed(self, tool):
        status, reply = self.call("GET", f"/api/options/{tool}?lang=en")
        self.assertEqual(status, 200)
        self.assertNotIn("error", reply)
        return [option["value"] for option in reply["options"]]

    def leftovers(self):
        return sorted(str(path.relative_to(self.root)) for path in self.root.rglob(".upload-*"))

    def installer_input(self, tool, key, name):
        """Run the tool's own runner and return what its installer reads."""
        job = Job()
        if key == "mvpack":
            read, real = [], mv_timeline._pack_file

            def recorded(chosen):
                result = real(chosen)
                read.append(result[0])
                return result
            with patch.object(mv_timeline, "_pack_file", recorded), \
                    patch.object(mv_timeline, "_modtools", return_value=(None,) * 5), \
                    self.assertRaises(ValueError):  # the fixture bytes are not a real timeline
                registry.get_tool(tool)["run"](job, {"addon": [name]})
            return read
        if key == "mvsong":
            chosen = []
            with patch.object(mv_timeline, "install_song_path",
                              lambda job, path, **_: chosen.append(Path(path).read_bytes())):
                registry.get_tool(tool)["run"](job, {"addon": name})
            return chosen
        spec, seen = installers.INSTALLERS[key], []

        def legacy_installer(module):
            # On Android the legacy script reads only its own library folder (SUKUSTA_DIR).
            folder = Path(paths.installer_scan_path(spec["folder"], "unused"))
            seen.append((module, str(folder.relative_to(self.root)), os.listdir(folder),
                         [(folder / item).read_bytes() for item in os.listdir(folder)]))
            return types.SimpleNamespace(mod_installed=True, batch_proccess_list=[name], installed_count=1)
        with patch.object(installers, "_reload", legacy_installer):
            summary = registry.get_tool(tool)["run"](job, {"addon": [name], "backup": False, "stop_server": False})
        self.assertIn("installed 1/1", summary)
        return seen

    def test_every_add_files_tool_publishes_privately_lists_and_installs_the_upload(self):
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                data = body(key)
                start = len(self.fuse.calls)
                status, reply = self.add_file(tool, name, data)
                self.assertEqual((status, reply), (200, {"file": {"value": name, "label": name}}))
                published = self.uploads / name
                self.assertEqual(published.read_bytes(), data)
                self.assertEqual(installers._candidate_dirs(key)[0], str(self.uploads))
                self.assertEqual(installers._locate(key, name), str(published))
                self.assertEqual(list(self.library.rglob(name)), [])
                self.assertEqual(self.leftovers(), [])
                # One exclusive rename, on the private filesystem; shared storage is never asked.
                self.assertEqual([(call["flags"], call["shared"], call["folder"]) for call in self.fuse.calls[start:]],
                                 [(RENAME_NOREPLACE, False, self.uploads)])
                self.assertIn(name, self.listed(tool))
                observed = self.installer_input(tool, key, name)
                if key in LEGACY:
                    self.assertEqual(observed, [(installers.INSTALLERS[key]["module"],
                                                 str((self.library / installers.INSTALLERS[key]["folder"]).relative_to(self.root)),
                                                 [name], [data])])
                else:
                    self.assertEqual(observed, [data])

    def test_upload_reaches_each_installer_exactly_like_a_hand_dropped_file(self):
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                data = body(key, "same bytes")
                stem, extension = os.path.splitext(name)
                dropped = self.library / "addons" / (stem + "-by-hand" + extension)
                dropped.parent.mkdir(exist_ok=True)
                dropped.write_bytes(data)
                self.assertIn(dropped.name, self.listed(tool))
                by_hand = self.installer_input(tool, key, dropped.name)
                status, reply = self.add_file(tool, stem + "-added" + extension, data)
                self.assertEqual(status, 200, reply)
                added = self.installer_input(tool, key, reply["file"]["value"])
                rename = {dropped.name: reply["file"]["value"]}
                if key in LEGACY:
                    by_hand = [(module, folder, [rename.get(item, item) for item in listing], contents)
                               for module, folder, listing, contents in by_hand]
                self.assertEqual(added, by_hand)

    def test_returned_name_installs_the_upload_after_a_same_named_file_is_dropped_by_hand(self):
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                data = body(key, "uploaded")
                status, reply = self.add_file(tool, name, data)
                self.assertEqual((status, reply), (200, {"file": {"value": name, "label": name}}))
                # Later, the console's Import (MainActivity.importAddon) or a file
                # manager writes different bytes under the same name in Download.
                other = body(key, "dropped by hand later")
                for folder in ("addons", installers.INSTALLERS[key]["folder"]):
                    (self.library / folder).mkdir(exist_ok=True)
                    (self.library / folder / name).write_bytes(other)
                self.assertEqual(self.listed(tool).count(name), 1)
                self.assertEqual(installers._locate(key, name), str(self.uploads / name))
                observed = self.installer_input(tool, key, name)
                self.assertEqual([item[3] for item in observed] if key in LEGACY else observed,
                                 [[data]] if key in LEGACY else [data])
                # The upload folder is never an installer copy target.
                self.assertEqual((self.uploads / name).read_bytes(), data)
                self.assertNotIn(str(self.uploads), installers._dirs(installers.INSTALLERS[key]))

    def test_earlier_private_mv_uploads_keep_resolving_before_shared_files(self):
        # Earlier Android builds published Install MV uploads in assets/package/mvsong
        # and looked it up first; nothing ever copies into it.
        name = "song-earlier.sifasmv"
        earlier = self.runtime / "assets/package/mvsong" / name
        earlier.parent.mkdir(parents=True)
        earlier.write_bytes(b"earlier upload")
        for folder in ("addons", "mvsong"):
            (self.library / folder).mkdir(exist_ok=True)
            (self.library / folder / name).write_bytes(b"dropped by hand")
        self.assertEqual(installers._candidate_dirs("mvsong"),
                         [str(self.uploads), str(earlier.parent), str(self.library / "addons"), str(self.library / "mvsong")])
        self.assertEqual(self.listed("install_mv_song_pack").count(name), 1)
        self.assertEqual(self.installer_input("install_mv_song_pack", "mvsong", name), [b"earlier upload"])
        status, reply = self.add_file("install_mv_song_pack", name, b"new upload")
        self.assertEqual(status, 200, reply)
        self.assertNotEqual(reply["file"]["value"], name)
        self.assertEqual((self.uploads / reply["file"]["value"]).read_bytes(), b"new upload")
        self.assertEqual(earlier.read_bytes(), b"earlier upload")
        for key in installers.INSTALLERS:
            self.assertEqual(str(earlier.parent) in installers._candidate_dirs(key), key == "mvsong")

    def test_uploads_are_outside_game_data_and_survive_reset_server_like_hand_dropped_files(self):
        self.assertNotIn(Path(installers.private_upload_dir()).relative_to(self.runtime).parts[0],
                         payload.MANAGED + payload.PROTECTED + (payload.META, payload.MARKER))
        # The smallest runtime and payload a reset accepts (see tests/test_payload_db_upgrade.py).
        _database(self.runtime / "assets/db/gl/masterdata.db", """
            CREATE TABLE m_content(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
            INSERT INTO m_content VALUES(1,'owner edit');""")
        _database(self.runtime / "serverdata.db", """
            CREATE TABLE m_settings(id INTEGER PRIMARY KEY,value TEXT);
            INSERT INTO m_settings VALUES(1,'owner setting');""")
        (self.runtime / "installed_version").write_text("2026.11.03.4")
        staged = self.runtime / ".payload-incoming" / str(uuid.uuid4()) / "payload"
        _database(staged / "assets/db/gl/masterdata.db", """
            CREATE TABLE m_content(id INTEGER PRIMARY KEY,name TEXT NOT NULL);
            INSERT INTO m_content VALUES(1,'official');""")
        _database(staged / "serverdata.db", """
            CREATE TABLE m_settings(id INTEGER PRIMARY KEY,value TEXT);
            INSERT INTO m_settings VALUES(1,'official setting');""")
        installed_copy = self.runtime / "assets/package/suit/installed.zip"
        installed_copy.parent.mkdir(parents=True)
        installed_copy.write_bytes(body("costume", "installed copy"))
        (self.library / "suit").mkdir()
        (self.library / "suit/by-hand.zip").write_bytes(body("costume", "by hand"))
        expected = {"by-hand.zip": None}

        def add(name):
            data = body("costume", name)
            status, reply = self.add_file("install_costume", name, data)
            self.assertEqual((status, reply), (200, {"file": {"value": name, "label": name}}))
            expected[name] = data

        add("before-reset.zip")  # uploaded and never installed
        prepared = payload.prepare_upgrade(str(self.runtime), str(staged), "2026.11.03.4", "2026.11.04.2", mode="reset")
        self.assertEqual(prepared["status"], "PREPARED")
        add("between-prepare-and-commit.zip")  # would change the reset's inputs inside assets/
        real_replace = payload._replace

        def replace(source, destination):
            real_replace(source, destination)
            if Path(source) == self.runtime / "assets":
                # Live assets/ has just moved into the rollback tree that commit deletes.
                add("during-commit.zip")
        with patch.object(payload, "_replace", replace):
            self.assertEqual(payload.commit_upgrade(str(self.runtime), prepared["transaction_id"])["status"], "COMMITTED")
        self.assertIn("during-commit.zip", expected)
        with closing(sqlite3.connect(self.runtime / "assets/db/gl/masterdata.db")) as connection:
            self.assertEqual(connection.execute("SELECT name FROM m_content").fetchall(), [("official",)])
        self.assertFalse(installed_copy.exists())  # Reset Server replaced the game data...
        self.assertEqual(set(self.listed("install_costume")), set(expected))  # ...not the uploads
        for name, data in expected.items():
            if data is not None:
                self.assertEqual((self.uploads / name).read_bytes(), data)
                self.assertEqual(self.installer_input("install_costume", "costume", name)[0][3], [data])
        # No upload reached the reset's rollback or backup trees.
        self.assertEqual({path.name for path in (self.runtime / payload.META).rglob("*.zip")}, {installed_copy.name})
        self.assertEqual(self.leftovers(), [])

    def test_existing_and_hand_dropped_names_are_never_replaced(self):
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                shared = self.library / installers.INSTALLERS[key]["folder"] / name
                older = self.uploads / name
                for path, text in ((shared, b"dropped by hand"), (older, b"older private copy")):
                    path.parent.mkdir(parents=True, exist_ok=True)
                    path.write_bytes(text)
                resolved = installers._locate(key, name)
                data = body(key, "new upload")
                status, reply = self.add_file(tool, name, data)
                self.assertEqual(status, 200, reply)
                chosen = reply["file"]["value"]
                self.assertNotEqual(chosen, name)
                self.assertEqual(reply["file"]["label"], name)
                self.assertEqual(os.path.splitext(chosen)[1], os.path.splitext(name)[1])
                self.assertEqual(shared.read_bytes(), b"dropped by hand")
                self.assertEqual(older.read_bytes(), b"older private copy")
                self.assertEqual((self.uploads / chosen).read_bytes(), data)
                # The existing name still resolves to the same file as before the upload.
                self.assertEqual(installers._locate(key, name), resolved)
                self.assertEqual(installers._locate(key, chosen), str(self.uploads / chosen))
                self.assertTrue({name, chosen} <= set(self.listed(tool)))
                self.assertEqual(self.leftovers(), [])

    def test_file_created_during_publication_is_never_overwritten(self):
        real, competing = upload._rename_no_replace, []

        def race(root_fd, source, destination):
            if not competing:
                competing.append(destination)
                descriptor = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600, dir_fd=root_fd)
                os.write(descriptor, b"other writer")
                os.close(descriptor)
            return real(root_fd, source, destination)
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                competing.clear()
                data = body(key)
                with patch.object(upload, "_rename_no_replace", race):
                    status, reply = self.add_file(tool, name, data)
                self.assertEqual(status, 200, reply)
                self.assertEqual(competing, [name])
                self.assertNotEqual(reply["file"]["value"], name)
                self.assertEqual((self.uploads / name).read_bytes(), b"other writer")
                self.assertEqual((self.uploads / reply["file"]["value"]).read_bytes(), data)
                self.assertEqual(self.leftovers(), [])

    def test_failed_uploads_leave_no_partial_or_temporary_file(self):
        def files():
            return sorted(str(path.relative_to(self.root)) for path in self.root.rglob("*") if path.is_file())
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool, fault="private rename refused"):
                before = files()
                fuse = MediaProviderFuse(self.library, private_too=True)
                with patch.object(ctypes, "CDLL", fuse.cdll), patch.object(upload.os, "link") as link, \
                        self.assertLogs("adminui.addon_files", "WARNING"):
                    status, reply = self.add_file(tool, name, body(key))
                self.assertEqual((status, reply), (400, {"error": SAVE_FAILED}))
                link.assert_not_called()  # Android never falls back to hard links.
                self.assertEqual([call["shared"] for call in fuse.calls], [False])
                self.assertEqual(files(), before)
            with self.subTest(tool=tool, fault="disk full"):
                with patch.object(upload.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                        self.assertLogs("adminui.addon_files", "WARNING"):
                    status, reply = self.add_file(tool, name, body(key))
                self.assertEqual(status, 507, reply)
                self.assertEqual(files(), before)
            with self.subTest(tool=tool, fault="short body"):
                data = body(key)
                token = upload._BATCHES.issue(tool, [(name, len(data) + 1)])
                handler = types.SimpleNamespace(
                    path=f"/api/addon-files/{tool}?name={quote(name)}&batch={token}&index=0",
                    headers=Message(), rfile=io.BytesIO(data), connection=None, close_connection=False)
                for header, value in (("Host", "127.0.0.1:8770"), ("Content-Type", "application/octet-stream"),
                                      ("Content-Length", str(len(data) + 1))):
                    handler.headers[header] = value
                with self.assertRaisesRegex(upload.UploadError, "ended before its declared size"):
                    upload.receive_upload(handler, tool)
                self.assertEqual(files(), before)

    def test_save_failure_keeps_the_errno_in_the_server_log_only(self):
        fuse = MediaProviderFuse(self.library, private_too=True)
        with patch.object(ctypes, "CDLL", fuse.cdll), self.assertLogs("adminui.addon_files", "WARNING") as logs:
            status, reply = self.add_file("install_costume", "dress.zip", body("costume"))
        self.assertEqual((status, reply), (400, {"error": SAVE_FAILED}))
        self.assertEqual(len(logs.output), 1)
        self.assertIn("install_costume", logs.output[0])
        self.assertIn(f"in {self.uploads}: EINVAL (errno 22, " + os.strerror(errno.EINVAL) + ") at 'dress.zip'",
                      logs.output[0])
        with patch.object(upload.os, "fsync", side_effect=OSError(errno.ENOSPC, "No space left on device")), \
                self.assertLogs("adminui.addon_files", "WARNING") as logs:
            status, reply = self.add_file("install_live", "song.zip", body("live"))
        self.assertEqual((status, reply), (507, {"error": "There is not enough free space in the add-on drop folder."}))
        self.assertIn("install_live", logs.output[0])
        self.assertIn(f"in {self.uploads}: ENOSPC (errno 28, No space left on device)", logs.output[0])

    def test_partial_upload_of_a_killed_process_is_removed_by_the_next_upload(self):
        with subprocess.Popen([sys.executable, "-c", STALLED_UPLOAD, str(self.runtime), str(self.library)],
                              env={**os.environ, "PYTHONPATH": str(REPOSITORY)},
                              stdout=subprocess.DEVNULL, stderr=subprocess.PIPE) as child:
            try:
                for _ in range(400):
                    partial = list(self.uploads.glob(".upload-*.tmp")) if self.uploads.is_dir() else []
                    if partial or child.poll() is not None:
                        break
                    time.sleep(0.05)
                self.assertIsNone(child.poll(), child.stderr.read() if child.poll() is not None else "")
                self.assertEqual(len(partial), 1)
            finally:
                child.send_signal(signal.SIGKILL)  # the low-memory killer: no finally block runs
        self.assertEqual(child.returncode, -signal.SIGKILL)
        self.assertTrue(partial[0].exists())
        stale = time.time() - upload.STALE_TEMPORARY - 60
        os.utime(partial[0], (stale, stale))
        # Another process's live upload, a file this process is writing, and
        # files that only look similar are kept.
        live = self.uploads / (".upload-" + "a" * 32 + ".tmp")
        writing = self.uploads / (".upload-" + "b" * 32 + ".tmp")
        others = [self.uploads / name for name in (".upload-notours.tmp", "dress.zip.tmp", ".upload-" + "c" * 32 + ".zip")]
        for path in [live, writing] + others:
            path.write_bytes(b"keep")
        for path in [writing] + others:
            os.utime(path, (stale, stale))
        with patch.object(upload, "_WRITING", {(str(self.uploads), writing.name)}):
            status, reply = self.add_file("install_costume", "dress.zip", body("costume"))
        self.assertEqual((status, reply), (200, {"file": {"value": "dress.zip", "label": "dress.zip"}}))
        self.assertFalse(partial[0].exists())
        self.assertEqual(sorted(path.name for path in self.uploads.iterdir()),
                         sorted(["dress.zip", live.name, writing.name] + [path.name for path in others]))

    def test_symbolic_link_private_folder_is_refused_without_writing_through_it(self):
        outside = self.root / "outside"
        outside.mkdir()
        self.uploads.symlink_to(outside, target_is_directory=True)
        status, reply = self.add_file("install_costume", "dress.zip", body("costume"))
        self.assertEqual((status, reply), (400, {"error": "The add-on drop folder cannot be a symbolic link."}))
        self.assertEqual(list(outside.iterdir()), [])
        self.assertEqual(list(self.library.rglob("dress.zip")), [])


class DesktopAddFilesTests(unittest.TestCase):
    """Without Android, uploads keep using the shared drop folder and nothing else changes."""

    def setUp(self):
        temporary = tempfile.TemporaryDirectory(prefix="elichika-desktop-upload-")
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.library, self.runtime = self.root / "library", self.root / "runtime"
        self.runtime.mkdir()
        previous = Path.cwd()
        os.chdir(self.runtime)
        self.addCleanup(os.chdir, previous)
        for context in (patch.dict(os.environ, {"SUKUSTA_DIR": str(self.library)}),
                        patch("adminui.jobs.MANAGER", JobManager(self.runtime)),
                        patch.object(upload, "_BATCHES", upload.BatchTickets())):
            context.start()
            self.addCleanup(context.stop)
        if hasattr(sys, "getandroidapilevel"):
            self.skipTest("this interpreter is Android")

    def test_desktop_macos_and_ios_keep_the_shared_drop_folder(self):
        for platform in ("linux", "darwin", "ios", "win32"):
            with self.subTest(platform=platform), patch.object(sys, "platform", platform):
                self.assertFalse(installers.running_on_android())
                for key, spec in installers.INSTALLERS.items():
                    folders = installers._candidate_dirs(key)
                    self.assertEqual(folders, [str(self.library / "addons")] + installers._dirs(spec))
                    candidates = [Path(path).absolute() for path in folders]
                    self.assertEqual(upload._publication_folder(candidates), self.library / "addons")

    def test_desktop_leaves_temporary_files_in_the_visible_drop_folder_alone(self):
        stale = self.library / "addons" / (".upload-" + "d" * 32 + ".tmp")
        stale.parent.mkdir(parents=True)
        stale.write_bytes(b"partial")
        old = time.time() - upload.STALE_TEMPORARY - 60
        os.utime(stale, (old, old))
        data = body("costume")
        upload.store_upload("costume", "dress.zip", io.BytesIO(data), len(data))
        self.assertEqual(stale.read_bytes(), b"partial")

    def test_desktop_upload_is_published_in_the_shared_drop_folder(self):
        for tool, (key, name) in TOOLS.items():
            with self.subTest(tool=tool):
                data = body(key)
                stored = upload.store_upload(key, name, io.BytesIO(data), len(data))
                self.assertEqual(stored, {"file": {"value": name, "label": name}})
                self.assertEqual((self.library / "addons" / name).read_bytes(), data)
                self.assertEqual(installers._locate(key, name), str(self.library / "addons" / name))
        self.assertFalse((self.runtime / "assets").exists())


if __name__ == "__main__":
    unittest.main()
