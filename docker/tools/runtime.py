"""NAS-only adapter for the existing Dev and Modding panels."""
import contextlib
import hmac
import html
import re
import time
import zipfile
import importlib
import os
import mimetypes
from pathlib import Path
import secrets
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
from http.server import ThreadingHTTPServer

HERE = Path(__file__).resolve().parent
CODE = HERE.parents[1]


class StageCues:
    """Install only the pinned client data from the NAS add-on drop. Never extract arbitrary names."""

    NAME = re.compile(r"sifac-runtime(?:-[0-9a-f]{32})?\.zip", re.I)
    MISSING = "Add sifac-runtime.zip in Install SIFAC songs and stages for standalone iOS stage cues."

    def __init__(self, data, library):
        self.data = data
        self.drop = library / "addons"
        self.pending = threading.Event()
        self.status = "Checking SIFAC stage cues"
        self.verified = None

    def _source(self, runtime):
        from adminui.nas_policy import regular_addon
        if self.drop.resolve() != self.drop:
            raise ValueError("Invalid add-on directory")
        paths = [p for p in self.drop.iterdir() if self.NAME.fullmatch(p.name) and regular_addon(p)]
        for path in sorted(paths, key=lambda p: p.stat().st_mtime_ns, reverse=True):
            st = path.stat()
            identity = (path, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)
            if self.verified != identity:
                try:
                    runtime.verify(path)
                except (OSError, ValueError, KeyError, RuntimeError, zipfile.BadZipFile):
                    continue
                self.verified = identity
            return path
        if paths:
            raise ValueError("No compatible runtime ZIP")
        return None

    def sync(self, log=print, *, full=False):
        import sifac_runtime_data as runtime
        self.pending.clear()
        notes = []
        try:
            source = self._source(runtime)
        except Exception:
            source = None
            notes.append("Cannot verify sifac-runtime.zip. Check the file and upload it again.")
        for region in runtime.REGIONS:
            try:
                table = runtime.stage_links(self.data / "assets/db" / region / "masterdata.db")
                if source is None and not any(runtime.current(self.data, r) for r in runtime.REGIONS):
                    state = "missing" if table else "no installed songs"
                else:
                    active = runtime.publish(self.data, region=region, source=source, full=full)
                    state = ("ready" if active else "missing") if table else "no installed songs"
            except Exception as error:
                state = "update failed"
                log(f"SIFAC stage cues ({region.upper()}): {error}")
            notes.append(f"{region.upper()} {state}")
        if source is None and any(s.endswith(("missing", "update failed")) for s in notes):
            notes.append(self.MISSING)
        self.status = " · ".join(notes)
        if source is not None or self.MISSING in notes or len(notes) > 2:
            log("SIFAC stage cues · " + self.status)

    def sync_upload(self, game):
        """Do not race either tool panel or database preparation. Retry on the next tick if busy."""
        from database_maintenance import BusyError, guard
        if not self.pending.is_set() or not game.begin_job():
            return
        try:
            with guard(self.data):
                self.sync(full=True)
        except BusyError:
            self.pending.set()
        finally:
            game.finish_job(False)


class Game:
    """Own exactly one server child. None of the pkill fallbacks apply here."""

    def __init__(self, command, root, env):
        self.command, self.root, self.env = command, root, env
        self.lock = threading.RLock()
        self.idle = threading.Condition(self.lock)
        self.child = None
        self.cues = None
        self.busy = self.pending = self.closing = self.previously_on = False

    def is_running(self):
        with self.lock:
            return self.child is not None and self.child.poll() is None

    def ready(self):
        if not self.is_running():
            return False
        try:
            with socket.create_connection(("127.0.0.1", 8080), timeout=.5):
                return True
        except OSError:
            return False

    def launch(self):
        with self.lock:
            if self.busy or self.closing:
                return False
            if not self.is_running():
                self.child = subprocess.Popen(self.command, cwd=self.root, env=self.env,
                                              stdin=subprocess.DEVNULL)
            return True

    def begin_job(self):
        with self.lock:
            if self.busy or self.closing or (self.is_running() and not self.ready()):
                return False
            self.busy = True
            self.pending = False
            return True

    def stop(self):
        with self.lock:
            self.previously_on = self.is_running()
            if self.previously_on:
                self.child.terminate()
                # A timeout must fail the job before any database write.
                self.child.wait(timeout=60)
            return not self.is_running()

    def was_running_before_stop(self):
        return self.previously_on

    def start(self):
        with self.lock:
            if self.closing:
                return False
            if self.busy:
                self.pending = True
                return True
            return self.launch()

    def restart_is_pending(self):
        return self.pending

    def finish_job(self, success):
        with self.lock:
            restart = self.pending and success and not self.closing
            self.busy = self.pending = False
            self.idle.notify_all()
            if not restart or not self.launch():
                return False
            # Reserve the job until the server can actually accept game requests.
            # Keep the lock free for /server and shutdown while the databases load.
            self.busy = True
        try:
            deadline = time.monotonic() + 240
            while self.is_running() and not self.closing:
                if self.ready():
                    return True
                if time.monotonic() >= deadline:
                    raise TimeoutError("Server readiness timed out")
                time.sleep(.25)
            if self.closing:
                return False
            raise RuntimeError("Server exited during restart")
        finally:
            with self.lock:
                self.busy = False
                self.idle.notify_all()

    def close(self):
        with self.lock:
            self.closing = True
            self.idle.wait_for(lambda: not self.busy)
            self.stop()


def regular_tree(folder):
    # The editor clones sessions using hard links. Only accept groups whose
    # every name is accounted for inside this one dedicated mount.
    links = {}

    def visit(directory):
        with os.scandir(directory) as entries:
            for entry in entries:
                info = entry.stat(follow_symlinks=False)
                if stat.S_ISDIR(info.st_mode):
                    visit(entry.path)
                elif not stat.S_ISREG(info.st_mode):
                    raise RuntimeError(f"Unexpected link or special file in {directory}")
                elif info.st_nlink > 1:
                    key = (info.st_dev, info.st_ino)
                    links[key] = links.get(key, info.st_nlink) - 1

    visit(folder)
    if any(links.values()):
        raise RuntimeError(f"Hard link crosses the boundary of {folder}")


def prepare(data, library, seed):
    for folder in (data, library):
        if folder.is_symlink() or not folder.is_dir() or not os.access(folder, os.W_OK):
            raise RuntimeError(f"Expected a dedicated writable directory at {folder}")
    if data.resolve().is_relative_to(library.resolve()) or library.resolve().is_relative_to(data.resolve()):
        raise RuntimeError("Use separate data and library mounts")
    regular_tree(library)
    regular_tree(data)
    # The Go process and the Python installers both use the very same cwd.
    # The immutable baseline is used by the server's normal git migration check.
    assets = data / "assets"
    if not assets.exists():
        with tempfile.TemporaryDirectory(dir=data, prefix=".seed-") as stage:
            target = Path(stage) / "assets"
            shutil.copytree(seed, target, ignore=shutil.ignore_patterns(".git"))
            target.rename(assets)
    for region in ("gl", "jp"):
        if not (assets / "db" / region / "masterdata.db").is_file():
            raise RuntimeError(f"Missing {region} data. Restore the assets backup before starting.")
    for name in ("webui", "server init jsons", "publickey.pem", "privatekey.pem",
                 "dictionary_live_en.txt", "dictionary_skill_en.txt"):
        src = CODE / name
        dst = data / name
        if dst.exists():
            continue
        if src.is_dir():
            shutil.copytree(src, dst, ignore=shutil.ignore_patterns("*.go"))
        else:
            shutil.copyfile(src, dst)
    for name in ("addons", "suit", "mods", "modded", "extracted"):
        (library / name).mkdir(exist_ok=True)
    os.chdir(data)
    os.environ.update(HOME=str(data), SUKUSTA_DIR=str(library),
                      SUKUSTA_BACKUP_ROOT=str(data / "backup_db"),
                      ELICHIKA_NAS="1", PYTHONNOUSERSITE="1", PYTHONSAFEPATH="1")


def restrict_library(browser, library):
    """Restrict all the panel's browser, path validators, downloads and outputs.

    Keep the library root independent of dynamically discovered subdirectories.
    A symlinked 'models' directory must not turn its target into an allowed root.
    """
    base = library.resolve(strict=True)
    roots, listing = browser.allowed_roots, browser.list_dir

    def safe(path):
        try:
            if not path or browser.names_another_computer(path):
                return False
            p = Path(path).expanduser()
            if not p.is_absolute() or '..' in p.parts or not p.is_relative_to(base):
                return False
            if any(part.lower() in {".git", ".env", "config.json", ".ssh", "password"}
                   or part.lower().endswith((".pem", ".key", ".p12", ".pfx", ".db", ".sqlite", ".sqlite3"))
                   for part in p.parts):
                return False
            real = p.resolve()
            if real != p or not real.is_relative_to(base):
                return False
            if real.exists():
                st = real.stat()
                if not (stat.S_ISDIR(st.st_mode) or stat.S_ISREG(st.st_mode) and st.st_nlink == 1):
                    return False
            return not browser.is_private_data(real)
        except (ValueError, TypeError, OSError, RuntimeError):
            return False

    def visible_roots():
        return {name: path for name, path in roots().items()
                if name not in ("downloads", "home") and safe(path)}

    def list_dir(path, **kwargs):
        if path and not safe(path):
            raise PermissionError("Outside the NAS library")
        result = listing(path, **kwargs)
        result["entries"] = [e for e in result["entries"] if safe(e["path"])]
        return result

    browser.allowed_roots = visible_roots
    browser.is_within_allowed = browser.may_open = safe
    browser.list_dir = list_dir


def protected(base, ticket, game, dev):
    class Panel(base):
        def setup(self):
            self.request.settimeout(120)
            super().setup()

        def parse_request(self):
            if not super().parse_request():
                return False
            values = self.headers.get_all("X-Elichika-Internal", [])
            if len(values) != 1 or not hmac.compare_digest(values[0].encode(), ticket):
                self.send_error(403)
                return False
            del self.headers["X-Elichika-Internal"]
            return True

        def _send_json(self, obj, *args, **kwargs):
            if dev and self.path.split("?")[0] == "/api/tools" and "tools" in obj:
                obj = dict(obj, tools=[dict(tool, fields=[f for f in tool.get("fields", [])
                                                          if f.get("name") != "stop_server"])
                                       for tool in obj["tools"]])
            if dev and self.path.startswith("/api/addon-files/") and game.cues:
                name = obj.get("file", {}).get("value", "")
                if game.cues.NAME.fullmatch(name):
                    game.cues.pending.set()
            return super()._send_json(obj, *args, **kwargs)

        def do_GET(self):
            if self.path == "/favicon.ico":
                self.send_response(204)
                self.end_headers()
                return
            if dev and self.path == "/server":
                state = "Running" if game.ready() else ("Starting" if game.is_running() else "Stopped")
                cues = game.cues.status if game.cues else ""
                pending = state == "Starting" or (game.cues and game.cues.pending.is_set())
                refresh = '<meta http-equiv="refresh" content="3">' if pending else ""
                page = (f'<!doctype html><meta charset="utf-8">{refresh}<title>Elichika</title>'
                        f'<p>SIFAC stage cues · {html.escape(cues)}</p>'
                        f'<h1>Elichika · {state}</h1><p>A failed job leaves the server stopped. '
                        'Check the job log or restore a backup before restarting.</p>'
                        '<form action="/server/start" method="post"><button>Start server</button></form>'
                        '<p><a href="/">Back to Dev tools</a></p>')
                return self._send_bytes(page.encode(), "text/html; charset=utf-8")
            return super().do_GET()

        def do_POST(self):
            if dev and self.path == "/server/start":
                if not game.launch():
                    return self._send_json({"error": "Another job is running"}, 409)
                self.send_response(303)
                self.send_header("Location", "/server")
                self.end_headers()
                return
            return super().do_POST()

        def _read_json_body(self):
            value = super()._read_json_body()
            if dev and self.path.startswith("/api/run/") and isinstance(value, dict):
                value["stop_server"] = True
            return value

        def _serve_file(self, fpath, content_type=None):
            if dev and fpath.name == "index.html":
                html = fpath.read_bytes().replace(b"<header>", b'<header><a href="/server">Server</a>', 1)
                return self._send_bytes(html, "text/html; charset=utf-8")
            return super()._serve_file(fpath, content_type)

    return Panel


def serve(data, library, seed, gateway, binary):
    import fcntl
    if os.geteuid() == 0:
        raise RuntimeError("The NAS tools require an unprivileged UID")
    # Refuse a broken tools setup before creating files in an older volume.
    # The long-running gateway independently validates again before binding.
    subprocess.run([gateway, "--check"], check=True)
    with contextlib.ExitStack() as stack:
        fd = os.open(data / ".nas-owner", os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        lock = stack.enter_context(os.fdopen(fd, "w"))
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        os.umask(0o077)
        prepare(data, library, seed)
        mimetypes.add_type("application/javascript", ".js")
        mimetypes.add_type("text/css", ".css")
        env = dict(os.environ, GIT_DIR=str(seed / ".git"), GIT_WORK_TREE=str(data / "assets"),
                   GIT_OPTIONAL_LOCKS="0", GIT_CONFIG_COUNT="1",
                   GIT_CONFIG_KEY_0="safe.directory", GIT_CONFIG_VALUE_0=str(data / "assets"))
        game = Game([binary, "rebuild_assets", "keep_alive"], data, env)
        sys.path[:0] = [str(CODE), str(CODE / "modtools"),
                        str(CODE / "android/app/src/main/python")]
        from adminui import serverctl
        from elichika_launch import _bind_job_managers
        from webtools import filebrowser
        modules = {key: importlib.import_module(key) for key in ("adminui.server", "webtools.server")}
        _bind_job_managers(data, modules)
        game.cues = StageCues(data, library)
        modules["adminui.server"].MANAGER.sync_stage_cues = game.cues.sync
        game.cues.sync(full=True)
        restrict_library(filebrowser, library)
        serverctl.register_controller(game)
        ticket = secrets.token_hex(32).encode("ascii")
        listeners = []
        for name, module in modules.items():
            handler = protected(module.Handler, ticket, game, name == "adminui.server")
            http = stack.enter_context(ThreadingHTTPServer(("127.0.0.1", 0), handler))
            listeners.append(http)
        stop = threading.Event()
        for sig in (signal.SIGINT, signal.SIGTERM):
            signal.signal(sig, lambda *_: stop.set())
        proxy = subprocess.Popen([gateway, *(str(s.server_port) for s in listeners)], stdin=subprocess.PIPE,
                                 stdout=subprocess.PIPE)
        try:
            with proxy.stdin:
                proxy.stdin.write(ticket)
            with proxy.stdout:
                line = proxy.stdout.readline()
            if not line.startswith(b"Authenticated Elichika tools ready"):
                raise RuntimeError("Gateway failed to start")
            print(line.decode().strip())
            for http in listeners:
                threading.Thread(target=http.serve_forever, daemon=True).start()
            game.launch()
            while not stop.wait(.5):
                game.cues.sync_upload(game)
                if proxy.poll() is not None:
                    raise RuntimeError("Tools gateway exited")
        finally:
            proxy.terminate()
            for http in listeners:
                http.shutdown()
            game.close()
            proxy.wait(timeout=10)


if __name__ == "__main__":
    serve(Path("/data"), Path("/library"), Path("/opt/seed"),
          "/usr/local/bin/tools-gateway", "/usr/local/bin/elichika")
