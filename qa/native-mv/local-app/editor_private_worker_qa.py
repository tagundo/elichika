"""Observe the app-owned original MV server on a clean Android editor install."""

import json
import re
import shlex

from editor_transport_qa import APP, ensure, wait_for


ROOT = "files/native-mv-preview"
PROFILE = f"{ROOT}/native-mv-profile.bin"
HANDOFF = f"{ROOT}/native-mv-handoff.bin"
USER_DATABASES = ("userdata.db", "yumemichi_userdata.db")
LOGIN_MESSAGES = {
    "Waiting for the original loopback login and authenticated user model": "loopback",
    "Requested original login with the saved private preview account": "requestedSavedAccount",
    "Verified the original authenticated private preview account": "verifiedSavedAccount",
}


class PrivateWorkerProof:
    def __init__(self, device, path):
        self.device = device
        self.path = path
        self.report = {"schema": "elichika.android-private-mv-worker/1", "checks": []}
        self.user_databases = None
        self.profile = None

    def app_shell(self, script, *, required=True):
        return self.device.run("shell", "-T", f"run-as {APP} sh -c {shlex.quote(script)}", required=required)

    def assert_no_fixture(self):
        ensure(not self.device.run("reverse", "--list").strip(), "The private-worker test has an ADB reverse mapping")
        # Lab fixture inputs, including symlinks, have no role in the installed editor path.
        result = self.app_shell("""for path in files/mv-lab-*; do
          if [ -e "$path" ] || [ -L "$path" ]; then exit 1; fi
        done
        echo absent""", required=False)
        ensure(result.strip() == "absent", "Lab fixture files are present in the private-worker test")

    def ordinary_databases(self):
        paths = " ".join(f"files/{name}{suffix}" for name in USER_DATABASES
                         for suffix in ("", "-wal", "-shm", "-journal"))
        rows = self.app_shell(f"""set -e
        for path in {paths}; do
          if [ -L "$path" ]; then exit 1; fi
          if [ -f "$path" ]; then sha256sum "$path";
          elif [ ! -e "$path" ]; then printf 'absent  %s\\n' "$path";
          else exit 1; fi
        done""")
        hashes = {}
        for line in rows.splitlines():
            digest, path = line.split()
            ensure(digest == "absent" or re.fullmatch(r"[0-9a-f]{64}", digest),
                   "Could not verify the ordinary user database")
            hashes[path] = digest
        ensure(hashes.keys() == set(paths.split()), "Could not inspect all ordinary user database files")
        return hashes

    def profile_unchanged(self):
        rows = self.app_shell(f"""set -e
        test -d {ROOT}
        test ! -L {ROOT}
        test -f {PROFILE}
        test ! -L {PROFILE}
        test ! -e {HANDOFF}
        test ! -L {HANDOFF}
        stat -c '%a' {ROOT}
        stat -c '%a %s %h' {PROFILE}
        od -An -v -t x1 -N 12 {PROFILE}""")
        values = rows.splitlines()
        ensure(len(values) == 3 and values[:2] == ["700", "600 12 1"],
               "The owned preview profile does not have the expected file permissions and layout")
        profile = bytes.fromhex(values[2])
        ensure(len(profile) == 12 and profile[:8] == b"ELMVPR01" and
               0 < int.from_bytes(profile[8:], "big") < 1_000_000_000,
               "The app did not produce a canonical private preview profile")
        if self.profile is None:
            self.profile = profile
        ensure(self.profile == profile, "The owned preview profile changed after relaunch")

    def servers(self):
        rows = self.device.run("shell", "ps", "-Aw", "-o", "PID,PPID,ARGS")
        servers = {}
        for line in rows.splitlines():
            fields = line.split()
            if (len(fields) == 4 and fields[0].isdigit() and fields[1].isdigit() and
                    fields[2].endswith("/libelichika.so") and fields[3] == "native-mv-preview"):
                servers[int(fields[0])] = int(fields[1])
        return servers

    def start(self):
        self.assert_no_fixture()
        self.app_shell("test -s files/assets/db/gl/masterdata.db && test -s files/assets/db/gl/asset_a_en.db")
        existing = self.app_shell(f"if [ ! -e {ROOT} ] && [ ! -L {ROOT} ]; then echo absent; fi")
        ensure(existing.strip() == "absent" and not self.servers(), "The disposable install already had a preview server or profile")
        self.user_databases = self.ordinary_databases()
        self.report["ordinaryDatabasesBeforePreview"] = {path: digest != "absent" for path, digest in self.user_databases.items()}
        self.report["noFixtureInputs"] = True
        self.report["ordinaryPayloadReady"] = True

    def compare_storage(self):
        ensure(self.ordinary_databases() == self.user_databases, "The private preview modified ordinary user database files")
        self.profile_unchanged()
        self.assert_no_fixture()

    def running(self, label, owner):
        row = {"stage": label, "ownerPid": owner}
        self.report["checks"].append(row)
        output = self.device.run("logcat", "-d", "-b", "main", "--pid=" + str(owner), "-v", "brief", "-s",
                                 "ElichikaNativeMV:I")
        ready = output.find("MV_EDITOR private preview server ready")
        positions = [(output.find(message, max(0, ready)), path) for message, path in LOGIN_MESSAGES.items()]
        login, login_path = min(((position, path) for position, path in positions if position >= 0), default=(-1, None))
        played = output.find("Waiting for the original Play RPC and live state", max(0, login))
        ensure(0 <= ready < login < played, "The worker did not report the private server readiness and original login before playing")
        row["readyAndAuthenticated"] = True
        row["originalLogin"] = login_path

        def owned_server():
            servers = self.servers()
            if list(servers.values()) == [owner]:
                return next(iter(servers))
            return None

        row["serverPid"] = wait_for("one private preview server owned by the current Unity worker", owned_server, 12)
        self.compare_storage()
        row.update({"stableProfile": True, "handoffRemoved": True, "ordinaryDatabasesUnchanged": True})

    def worker_stopped(self):
        row = {"stage": "worker-lost"}
        self.report["checks"].append(row)
        wait_for("the private preview server to close after the owner died", lambda: not self.servers(), 12)
        self.compare_storage()
        row.update({"serverStopped": True, "stableProfile": True, "handoffRemoved": True,
                    "ordinaryDatabasesUnchanged": True})

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")
