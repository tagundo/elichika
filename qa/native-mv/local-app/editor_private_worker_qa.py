"""Observe the app-owned original MV server on a clean Android editor install."""

import json
from pathlib import Path
import re
import shlex
import subprocess

from editor_direct_boot_qa import EPOCH_LINE, direct_boot_trace, verify_direct_boot
from editor_transport_qa import APP, ASSET, LIVE, STAGE, ensure, wait_for


ROOT = "files/native-mv-preview"
PROFILE = f"{ROOT}/native-mv-profile.bin"
HANDOFF = f"{ROOT}/native-mv-handoff.bin"
USER_DATABASES = ("userdata.db", "yumemichi_userdata.db")
CACHE_ROOTS = {"external": f"/sdcard/Android/data/{APP}/files/files", "internal": "files/files"}
REDROID_BACKING_ROOT = f"/data/media/0/Android/data/{APP}/files/files"
SESSION_REFERENCE = Path(__file__).resolve().parents[1] / "inputs/fixtures/1203503-golden-session.json"
SAMPLE_ROLES = {"choreography", "timeline", "stage", "audioBank", "streamingWaveBank"}
PREPARATION = re.compile(r"MV_EDITOR native preview packs prepared count=([1-9][0-9]*)\b")
PREPARATION_START = "MV_EDITOR native preview pack preparation started"
LOGIN_MESSAGES = {
    "Waiting for the original loopback login and authenticated user model": "loopback",
    "Requested original login with the saved private preview account": "requestedSavedAccount",
    "Verified the original authenticated private preview account": "verifiedSavedAccount",
}


class PrivateWorkerProof:
    def __init__(self, device, path, *, verify_boot=False):
        self.device = device
        self.path = path
        self.report = {"schema": "elichika.android-private-mv-worker/1", "checks": []}
        self.verify_boot = verify_boot
        self.editor_pid = None
        self.user_databases = None
        self.profile = None
        self.stock_packs = self.stock_pack_reference()
        self.report["stockPackReference"] = self.stock_packs
        self.first_cache_root = None
        self.cache_before_preview = None

    @staticmethod
    def stock_pack_reference():
        reference = json.loads(SESSION_REFERENCE.read_text(encoding="utf-8"))
        ensure((reference["picker"]["liveId"], reference["expected"]["assetId"], reference["picker"]["pickerStageId"])
               == (int(LIVE), int(ASSET), int(STAGE)), "The device test no longer selects the verified stock MV")
        seen_roles = set()
        samples = {}
        for pack in reference["packs"]:
            roles = {role["role"] for entry in pack["sections"] for role in entry["roles"]} & SAMPLE_ROLES
            if roles:
                name, digest = pack["name"], pack["sha256"]
                ensure(re.fullmatch(r"[a-z0-9]{6}", name) and re.fullmatch(r"[0-9a-f]{64}", digest),
                       "The device test has an invalid original pack reference")
                samples[f"pkg{name[0]}/{name}"] = digest
                seen_roles.update(roles)
        ensure(seen_roles == SAMPLE_ROLES, "The device test lacks an independent stock pack reference")
        return samples

    def app_shell(self, script, *, required=True, timeout=30):
        return self.device.run("shell", "-T", f"run-as {APP} sh -c {shlex.quote(script)}", required=required,
                               timeout=timeout)

    def assert_no_fixture(self):
        ensure(not self.device.run("reverse", "--list").strip(), "The private-worker test has an ADB reverse mapping")
        # Lab fixture inputs, including symlinks, have no role in the installed editor path.
        result = self.app_shell("""for path in files/mv-lab-*; do
          if [ -e "$path" ] || [ -L "$path" ]; then exit 1; fi
        done
        echo absent""", required=False)
        ensure(result.strip() == "absent", "Lab fixture files are present in the private-worker test")

    def stock_cache(self):
        # Redroid's run-as shell can lack the app's emulated-storage mount.
        # The disposable root ADB shell can inspect its raw external backing directory.
        rooted = self.device.run("shell", "id", "-u").strip() == "0"
        roots = dict(CACHE_ROOTS)
        if rooted:
            roots["external"] = REDROID_BACKING_ROOT
        self.report["stockCacheReaders"] = {"external": "redroidRoot" if rooted else "run-as", "internal": "run-as"}
        self.report["stockCachePaths"] = roots
        cache = {}
        for location, root in roots.items():
            script = f"""set -e
            root={shlex.quote(root)}
            if [ -L "$root" ]; then exit 1; fi
            if [ ! -d "$root" ]; then
              if [ -e "$root" ]; then exit 1; fi
              exit 0
            fi
            test -r "$root"
            test -x "$root"
            for bucket in "$root"/pkg?; do
              if [ -L "$bucket" ]; then exit 1; fi
              if [ ! -d "$bucket" ]; then continue; fi
              test -r "$bucket"
              test -x "$bucket"
              for asset in "$bucket"/*; do
                if [ -L "$asset" ]; then exit 1; fi
                if [ ! -f "$asset" ]; then continue; fi
                case "${{asset##*/}}" in
                  [a-z0-9][a-z0-9][a-z0-9][a-z0-9][a-z0-9][a-z0-9]) ;;
                  *) continue ;;
                esac
                size=$(stat -c '%s' "$asset")
                digest=$(sha256sum "$asset")
                printf '%s %s %s\\n' "${{asset#"$root"/}}" "$size" "${{digest%% *}}"
              done
            done"""
            rows = (self.device.run("shell", "-T", "sh -c " + shlex.quote(script), timeout=90)
                    if rooted and location == "external" else self.app_shell(script, timeout=90))
            packs = {}
            for line in rows.splitlines():
                fields = line.split()
                ensure(len(fields) == 3, "Unexpected original Android pack cache output")
                path, size, digest = fields
                ensure(re.fullmatch(r"pkg([a-z0-9])/\1[a-z0-9]{5}", path) and path not in packs and
                       re.fullmatch(r"[1-9][0-9]*", size) and re.fullmatch(r"[0-9a-f]{64}", digest),
                       "Could not read the original Android pack cache")
                packs[path] = {"bytes": int(size), "sha256": digest}
            cache[location] = packs
        return cache

    def clean_install(self):
        self.assert_no_fixture()
        self.report["noFixtureInputs"] = True
        existing = self.app_shell(f"if [ ! -e {ROOT} ] && [ ! -L {ROOT} ]; then echo absent; fi")
        ensure(existing.strip() == "absent" and not self.servers(), "The disposable install already had a preview server or profile")
        self.report["stockCacheAtInstall"] = self.stock_cache()
        ensure(not any(self.report["stockCacheAtInstall"].values()),
               "The disposable install already contained original playback packs")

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
        # Toybox ps formats ARGS for display. Read the preview executable's
        # actual argv and parent process directly on the disposable device.
        script = r"""for process in /proc/[0-9]*; do
          args=$(tr '\000' ' ' 2>/dev/null < "$process/cmdline") || continue
          case "$args" in
            */libelichika.so\ native-mv-preview\ |libelichika.so\ native-mv-preview\ ) ;;
            *) continue ;;
          esac
          parent=$(sed -n 's/^PPid:[[:space:]]*//p' "$process/status" 2>/dev/null) || continue
          [ -n "$parent" ] && printf '%s %s\n' "${process##*/}" "$parent"
        done
        :"""
        rows = self.device.run("shell", "-T", "sh -c " + shlex.quote(script))
        servers = {}
        for line in rows.splitlines():
            fields = line.split()
            ensure(len(fields) == 2 and all(field.isdigit() for field in fields),
                   "Could not read the original Android preview process identity")
            servers[int(fields[0])] = int(fields[1])
        return servers

    def start(self, editor_pid, *, before_editor_import=False):
        self.editor_pid = editor_pid
        self.assert_no_fixture()
        self.app_shell("test -s files/assets/db/gl/masterdata.db && test -s files/assets/db/gl/asset_a_en.db")
        existing = self.app_shell(f"if [ ! -e {ROOT} ] && [ ! -L {ROOT} ]; then echo absent; fi")
        ensure(existing.strip() == "absent" and not self.servers(), "The disposable install already had a preview server or profile")
        self.cache_before_preview = self.stock_cache()
        cache_status = "stockCacheBeforeEditorImport" if before_editor_import else "stockCacheAfterEditorImport"
        self.report[cache_status] = self.cache_before_preview
        self.user_databases = self.ordinary_databases()
        self.report["ordinaryDatabasesBeforePreview"] = {path: digest != "absent" for path, digest in self.user_databases.items()}
        self.report["ordinaryPayloadReady"] = True

    def compare_storage(self):
        ensure(self.ordinary_databases() == self.user_databases, "The private preview modified ordinary user database files")
        self.profile_unchanged()
        self.assert_no_fixture()

    def startup_prerequisites(self, editor_pid, worker_pid, previous_worker):
        def events(pid):
            return [(float(match[1]), match[2])
                    for line in self.device.native_mv_log(pid, output_format="epoch").splitlines()
                    if (match := EPOCH_LINE.match(line))]

        editor_events, worker_events = events(editor_pid), events(worker_pid)
        connected = next((i for i, (_, message) in enumerate(editor_events)
                          if re.search(rf"MV_EDITOR WORKER_CONNECTED hostPid={editor_pid} workerPid={worker_pid}\b", message)), None)
        ensure(connected is not None, "The app did not report connecting the new private worker")
        launch_marker = f"MV_EDITOR WORKER_WINDOW_STARTED hostPid={editor_pid} "
        launches = [i for i, (_, message) in enumerate(editor_events[:connected]) if launch_marker in message]
        ensure(launches, "The app did not record launching the original Unity worker")
        launched = launches[-1]
        previous_launch = launches[-2] if len(launches) > 1 else -1
        if previous_worker is not None:
            closed = re.compile(rf"MV_EDITOR WORKER_WINDOW_HIDDEN hostPid={editor_pid} workerPid={previous_worker}\b")
            ensure(any(closed.search(message) for _, message in editor_events[previous_launch + 1:launched]),
                   "The editor did not acknowledge closing the previous worker before reopening")
        frame_marker = f"MV_EDITOR WORKER_FIRST_FRAME hostPid={editor_pid} workerPid={worker_pid} "
        frame = next((time for time, message in editor_events[connected:] if frame_marker in message), None)
        ensure(frame is not None, "The editor did not record the worker's first frame")
        starts = [i for i in range(previous_launch + 1, launched) if PREPARATION_START in editor_events[i][1]]
        ensure(starts, "The app did not record starting this worker's native pack preparation")
        pack_start = editor_events[starts[-1]][0]
        opening = [(time, message) for time, message in editor_events[starts[-1]:] if time <= frame]
        preparation = [(time, int(match[1])) for time, message in opening if (match := PREPARATION.search(message))]
        keys = {
            "serverStart": "MV_EDITOR private preview server starting",
            "serverReady": "MV_EDITOR private preview server handoff ready",
            "unityStart": "MV_EDITOR VIEWPORT_READY ",
        }
        times = {key: next((time for time, message in worker_events if marker in message), None)
                 for key, marker in keys.items()}
        ensure(len(preparation) == 1 and all(value is not None for value in times.values()),
               "The app did not report both original MV preparation tasks")
        pack_end, count = preparation[0]
        ensure(pack_start <= pack_end <= times["unityStart"] and
               times["serverStart"] <= times["serverReady"] <= times["unityStart"] <= frame,
               "Unity started before the preview server and original packs were ready")
        overlap = min(pack_end, times["serverReady"]) - max(pack_start, times["serverStart"])
        first = min(pack_start, times["serverStart"])
        receipt = {"packCountBeforeUnityStart": count,
                   "packPreparationSeconds": round(pack_end - pack_start, 3),
                   "previewServerPreparationSeconds": round(times["serverReady"] - times["serverStart"], 3),
                   "preparationOverlapSeconds": round(max(0, overlap), 3),
                   "secondsFromPreparationToFirstFrame": round(frame - first, 3)}
        return receipt

    def running(self, label, editor_pid, owner, *, previous_worker=None, require_stock_packs=True):
        row = {"stage": label, "ownerPid": owner}
        self.report["checks"].append(row)
        if self.verify_boot:
            row["directBoot"] = direct_boot_trace(self.device, owner)
        row.update(self.startup_prerequisites(editor_pid, owner, previous_worker))
        if previous_worker is not None:
            row["closedWorkerPid"] = previous_worker
        stock_cache = self.stock_cache()
        row["stockCache"] = stock_cache
        row["stockPackEqualityRequired"] = require_stock_packs
        if require_stock_packs:
            verified = [kind for kind, packs in stock_cache.items()
                        if all(packs.get(path, {}).get("sha256") == digest for path, digest in self.stock_packs.items())]
            ensure(verified, "The Unity cache does not contain the verified stock stage, timeline and soundtrack packs")
            if self.first_cache_root is None:
                self.first_cache_root = verified[0]
                row["packsAddedSinceEditorImport"] = sorted(set(self.stock_packs) -
                                                            self.cache_before_preview[self.first_cache_root].keys())
            ensure(self.first_cache_root in verified, "The original stock pack cache changed across worker reopen")
            row["verifiedStockCache"] = self.first_cache_root
        if self.verify_boot:
            verify_direct_boot(row["directBoot"])
            row["originalLogin"] = "direct"
        else:
            output = self.device.native_mv_log(owner)
            ready = output.find("MV_EDITOR private preview server ready")
            positions = [(output.find(message, max(0, ready)), path) for message, path in LOGIN_MESSAGES.items()]
            login, login_path = min(((position, path) for position, path in positions if position >= 0), default=(-1, None))
            played = output.find("Waiting for the original Play RPC and live state", max(0, login))
            ensure(0 <= ready < login < played, "The worker did not report the private server readiness and original login before playing")
            row["originalLogin"] = login_path
        row["readyAndAuthenticated"] = True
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
        if self.cache_before_preview is not None and not self.report["checks"]:
            try:
                self.report["stockCacheAfterFailedOpen"] = self.stock_cache()
            except (ValueError, RuntimeError, OSError, subprocess.TimeoutExpired):
                self.report["stockCacheAfterFailedOpen"] = None
        if self.verify_boot and self.editor_pid and not self.report["checks"]:
            try:
                worker = self.device.renderer_pid(self.editor_pid)
                if worker is None:
                    output = self.device.native_mv_log(self.editor_pid)
                    workers = re.findall(rf"MV_EDITOR WORKER_CONNECTED hostPid={self.editor_pid} workerPid=(\d+)\b", output)
                    worker = int(workers[-1]) if workers else None
                self.report["directBootAfterFailedOpen"] = direct_boot_trace(self.device, worker) if worker else None
            except (RuntimeError, OSError, subprocess.TimeoutExpired):
                self.report["directBootAfterFailedOpen"] = None
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(json.dumps(self.report, indent=2) + "\n", encoding="utf-8")
