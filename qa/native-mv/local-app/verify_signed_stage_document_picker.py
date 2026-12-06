#!/usr/bin/env python3
"""Install and re-open actual MV files by touching the signed Android Stage UI."""

import argparse
from contextlib import closing
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree
from zipfile import ZipFile

from editor_transport_qa import APP, Device, ensure, position, wait_for
from install_mv_song_pack_qa import (LIVE, catalog, device_hashes, finish_install, forwarded,
                                     installed_apk, pack_identity, ready_tool, verify_catalog)


OPEN = ("Open mod or project", "모드 또는 프로젝트 열기", "Modまたはプロジェクトを開く")
BROWSE = ("Browse device files", "기기에서 파일 열기", "端末からファイルを開く")
REVIEW = ("Install MV?", "MV를 설치할까요?", "MVをインストールしますか？")
INSTALL = ("Install MV", "MV 설치", "MVをインストール")
WEB_PREVIEW = ("Web preview", "웹 미리보기", "Webプレビュー")
ROOTS = ("Show roots", "Open navigation drawer", "루트 표시", "ナビゲーション ドロワーを開く")
DOWNLOADS = ("Downloads", "Download", "다운로드", "ダウンロード")
INTERNAL = ("Internal storage", "Internal shared storage", "내부 저장소", "内部ストレージ")
DOCUMENTS = {"com.android.documentsui", "com.google.android.documentsui"}
EVENT_REQUEST = re.compile(rb"GET /api/jobs/([0-9a-f]{12})/events HTTP/1\.[01]")
PREVIOUS_FILE = "stage-r1.sifasmv"
UPDATE_FILE = "stage-r5.sifasmv"


def tree(device):
    path = "/data/local/tmp/elichika-signed-stage-chooser.xml"
    device.run("shell", "uiautomator", "dump", path, timeout=13, required=False)
    xml = device.run("shell", "cat", path, required=False)
    device.run("shell", "rm", "-f", path, required=False)
    try:
        return tuple(ElementTree.fromstring(xml).iter("node"))
    except ElementTree.ParseError:
        return ()


def select(nodes, *, label=(), identity="", packages=(APP,), enabled=False):
    for node in nodes:
        if node.get("package") not in packages or not position(node) or (enabled and node.get("enabled") != "true"):
            continue
        if (identity and node.get("resource-id", "").rsplit("/", 1)[-1] == identity
                or node.get("text") in label or node.get("content-desc") in label):
            return node
    return None


def observe(device, description, seconds=65, **options):
    return wait_for(description, lambda: select(tree(device), **options), seconds, lambda value: value is not None)


def tap(device, node):
    device.run("shell", "input", "tap", *map(str, position(node)))


def registry(device, root):
    with TemporaryDirectory(prefix="stage-chooser-registry-") as folder:
        snapshot = Path(folder) / "masterdata.db"
        with snapshot.open("xb") as output:
            subprocess.run([*device.command, "exec-out", "cat", f"{root}/assets/db/gl/masterdata.db"],
                           stdout=output, stderr=subprocess.PIPE, timeout=35, check=True)
        with closing(sqlite3.connect(snapshot.as_uri() + "?mode=ro&immutable=1", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            table = db.execute("SELECT 1 FROM sqlite_schema WHERE name='_elichika_mv_song_pack_receipt'").fetchone()
            row = db.execute("SELECT digest FROM _elichika_mv_song_pack_receipt WHERE live_id=?", (LIVE,)).fetchone() if table else None
            return row[0] if row else None


def declared_profile(path):
    with ZipFile(path) as archive:
        profile = json.loads(archive.read("manifest.json"))["targets"]["editor"]
        raw = archive.read("catalog/editor.json")
    identity = hashlib.sha256(raw).hexdigest()
    ensure(identity == profile["catalog"]["sha256"], "Editor catalog digest differs from its package header")
    return identity, profile.get("replaces")


def seed_document(device, path, name, sha):
    destination = f"/sdcard/Download/{name}"
    device.run("shell", "mkdir", "-p", "/sdcard/Download")
    device.run("push", str(path), destination, timeout=90)
    ensure(device.run("shell", "sha256sum", destination, timeout=35).split() == [sha, destination],
           "The bytes available to Android DocumentsUI differ from the selected package")
    device.run("shell", "am", "broadcast", "-a", "android.intent.action.MEDIA_SCANNER_SCAN_FILE", "-d",
               f"file://{destination}", required=False)


def download_document(device, filename):
    document = {"label": (filename,), "packages": DOCUMENTS, "enabled": True}
    found = select(tree(device), **document)
    if found is not None:
        return found
    root_menu = {"label": ROOTS, "packages": DOCUMENTS, "enabled": True}
    tap(device, observe(device, "the Android document root menu", **root_menu))
    tap(device, observe(device, "the Android Downloads document root", label=DOWNLOADS, packages=DOCUMENTS, enabled=True))
    try:
        return observe(device, "the stock Android Downloads document row", seconds=16, **document)
    except RuntimeError:
        # Some Android Downloads providers omit files acquired outside their
        # own DownloadManager. The ordinary internal storage picker can still
        # grant the actual file from the Download directory.
        tap(device, observe(device, "the Android document root menu", **root_menu))
        model = device.run("shell", "getprop", "ro.product.model").strip()
        labels = INTERNAL + (model,) if model else INTERNAL
        tap(device, observe(device, "the Android internal-storage document root", label=labels,
                            packages=DOCUMENTS, enabled=True))
        tap(device, observe(device, "the Android internal Download folder", label=DOWNLOADS, packages=DOCUMENTS, enabled=True))
        return observe(device, "the exact Android internal-storage document row", **document)


def visible_controls(device):
    nodes = tree(device)
    app, documents = (APP,), DOCUMENTS
    return {"stageOpen": select(nodes, label=OPEN, identity="mv-open", packages=app) is not None,
            "browseDeviceFiles": select(nodes, label=BROWSE, identity="picker-device-files", packages=app) is not None,
            "stageReview": select(nodes, label=REVIEW, identity="mv-song-pack-title", packages=app) is not None,
            "installerButton": select(nodes, label=INSTALL, packages=app) is not None,
            "documentsUi": any(node.get("package") in documents for node in nodes),
            "documentRoots": select(nodes, label=ROOTS, packages=documents) is not None,
            "downloadRoot": select(nodes, label=DOWNLOADS, packages=documents) is not None,
            "testFiles": sum(select(nodes, label=(name,), packages=documents) is not None
                             for name in (PREVIOUS_FILE, UPDATE_FILE))}


def install_through_picker(device, editor, root, capture, filename, before, report, prior_jobs, *,
                           expect_motion_conflict=False, expected_failure=None):
    expected_failure = "An installed MV file differs: 9300001.bin." if expect_motion_conflict else expected_failure
    report["phase"] = "stage-open"
    tap(device, observe(device, "the real Stage Open toolbar action", label=OPEN, identity="mv-open", enabled=True))
    tap(device, observe(device, "the Stage device-file button", label=BROWSE, identity="picker-device-files", enabled=True))
    report["phase"] = "android-documents"
    wait_for("Android's system document picker", lambda: any(n.get("package") in DOCUMENTS for n in tree(device)), 40)
    report["androidDocumentsVisible"] = True
    tap(device, download_document(device, filename))
    report["phase"] = "stage-confirm"
    observe(device, "the real Stage MV install review", label=REVIEW, identity="mv-song-pack-title")
    ensure(registry(device, root) == before, "Stage review changed the catalog before Android UI confirmation")
    baseline = capture.stat().st_size
    tap(device, observe(device, "the real Stage Install MV button", label=INSTALL, enabled=True))
    report["phase"] = "stage-job"

    def browser_job():
        with capture.open("rb") as stream:
            stream.seek(baseline)
            jobs = EVENT_REQUEST.findall(stream.read(1024 * 1024))
        return next((job.decode("ascii") for job in jobs if job.decode("ascii") not in prior_jobs), "")

    # Observe the job ID from the real WebView's EventSource connection. A
    # read-only replay of that same SSE job supplies the actual install receipt.
    job = wait_for("the real Stage WebView installation event request", browser_job, 120)
    receipt = {}
    report.update(confirmedInStage=True, browserJob=job)
    try:
        finish_install(editor, job, stage_open=True, receipt=receipt)
        ensure(expected_failure is None, "The older build unexpectedly accepted the rejected package")
    except RuntimeError:
        if expected_failure is None:
            raise
        diagnostics = "\n".join([str(receipt.get("summary", "")), *receipt.get("logs", [])])
        report["rejection"] = diagnostics[-4000:]
        ensure(receipt.get("status") not in (None, "done") and expected_failure in diagnostics,
               "The older build did not report the expected native motion rejection")
        report["matchedExpectedFailure"] = True
        if expect_motion_conflict:
            report["confirmedNativeMotionConflict"] = True
    finally:
        selection = receipt.get("installedMv") or {}
        report["returnedRoute"] = {key: selection.get(key) for key in (
            "target", "region", "platform", "liveId", "assetId", "pickerStageId", "nativeDifficultyId")}
        report["returnedStatus"] = receipt.get("status")
    if expected_failure is not None:
        report["phase"] = "verified-old-build-conflict" if expect_motion_conflict else "verified-old-build-rejection"
        return job
    report.update(phase="verified", installComplete=True, liveId=receipt["installedMv"]["liveId"])
    return job


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--serial", required=True)
    parser.add_argument("--apk", required=True, type=Path)
    parser.add_argument("--apk-sha256", required=True)
    parser.add_argument("--previous", type=Path)
    parser.add_argument("--previous-sha256")
    parser.add_argument("--pack", required=True, type=Path)
    parser.add_argument("--pack-sha256", required=True)
    parser.add_argument("--capture", required=True, type=Path)
    parser.add_argument("--report", required=True, type=Path)
    parser.add_argument("--require-original-mode", action="store_true")
    parser.add_argument("--private-original-frames", type=Path)
    parser.add_argument("--post-observer-server", type=Path)
    parser.add_argument("--post-observer-toolkit", type=Path)
    parser.add_argument("--compare-native-body", action="store_true")
    parser.add_argument("--compare-directional-shader")
    parser.add_argument("--expected-editor-predecessors", type=int, default=2)
    args = parser.parse_args()
    capture_requested = args.private_original_frames is not None
    upgrade_requested = args.previous is not None and args.previous_sha256 is not None
    if (args.previous is None) != (args.previous_sha256 is None):
        parser.error("the predecessor package and its SHA-256 must both be supplied")
    if (args.post_observer_server or args.post_observer_toolkit) and not (
            capture_requested and args.post_observer_server and args.post_observer_toolkit):
        parser.error("the optional post observer requires a capture and both pinned observer files")
    if args.compare_native_body and not (upgrade_requested and args.require_original_mode and args.post_observer_server):
        parser.error("native body comparison requires an exact predecessor, Original mode and the pinned observer")
    if args.compare_directional_shader and not (
            upgrade_requested and capture_requested and args.require_original_mode and args.post_observer_server
            and not args.compare_native_body and re.fullmatch(
                r"Elichika/Member/elichika_mv_suit_93000_1_[0-9a-f]{16}", args.compare_directional_shader)):
        parser.error("directional comparison requires the two exact packs, the scoped shader and the native observer")
    if not capture_requested and not upgrade_requested:
        parser.error("the upgrade gate requires --previous and --previous-sha256")
    report = {"status": "IN_PROGRESS", "phase": "identify", "apkSha256": args.apk_sha256,
              "packageSha256": args.pack_sha256, "trials": {}}
    device = None
    try:
        observer_config = ((args.apk, args.post_observer_toolkit, args.post_observer_server)
                           if args.post_observer_server else None)
        next_pack = pack_identity(args.pack, args.pack_sha256)
        after, predecessors = declared_profile(args.pack)
        if upgrade_requested:
            before_pack = pack_identity(args.previous, args.previous_sha256)
            before, _ = declared_profile(args.previous)
            ensure(isinstance(predecessors, list) and len(predecessors) == args.expected_editor_predecessors and after != before
                   and before in {entry["sha256"] for entry in predecessors},
                   "The exact revision lacks the expected predecessor count or Android update baseline")
            report["editorPredecessors"] = len(predecessors)
            operations = [("initial", PREVIOUS_FILE, None, before, before_pack),
                          ("upgrade", UPDATE_FILE, before, after, next_pack),
                          ("retry", UPDATE_FILE, after, after, next_pack)]
            if args.compare_directional_shader:
                operations.pop()
                report["previousPackageSha256"] = args.previous_sha256
        else:
            operations = [("capture", UPDATE_FILE, None, after, next_pack)]
        device = Device("adb", args.serial, isolated_editor=capture_requested)

        def booted():
            device.run("connect", args.serial, required=False)
            return device.run("shell", "getprop", "sys.boot_completed", required=False).strip() == "1"

        wait_for("the clean Android guest", booted, 150)
        ensure(device.platform()["abi"] == "arm64-v8a" and device.run("shell", "id", "-u").strip() == "0"
               and not device.run("shell", "pm", "path", APP, required=False).strip() and not device.run("reverse", "--list").strip(),
               "A clean disposable rooted ARM64 Android guest is required")
        if capture_requested:
            device.run("shell", "wm", "size", "1600x1200")
            device.run("shell", "wm", "density", "160")
        user = device.run("shell", "cmd", "activity", "get-current-user").strip()
        ensure(user.isdecimal(), "Android did not identify the active local user")
        root = f"/data/user/{user}/{APP}/files"
        report["phase"] = "install-apk"
        device.run("install", "--abi", "arm64-v8a", "--no-streaming", str(args.apk), timeout=180)
        installed_apk(device, args.apk_sha256)
        if upgrade_requested:
            seed_document(device, args.previous, PREVIOUS_FILE, args.previous_sha256)
        seed_document(device, args.pack, UPDATE_FILE, args.pack_sha256)
        device.run("shell", "pm", "grant", APP, "android.permission.POST_NOTIFICATIONS")
        device.run("shell", "appops", "set", "--uid", APP, "MANAGE_EXTERNAL_STORAGE", "allow")
        device.run("shell", "settings", "put", "secure", "immersive_mode_confirmations", "confirmed")
        device.launch_editor()
        pid = wait_for("the exact signed Elichika process", device.pid, 70)
        tap_position = wait_for("the real Android 3D MV tab", device.tab_position, 120)
        device.run("shell", "input", "tap", *map(str, tap_position))
        with forwarded(device, 8772) as admin, forwarded(device, 8770) as editor:
            wait_for("the installed MV tool", lambda: ready_tool(admin), 105)
            ensure(not catalog(editor) and registry(device, root) is None,
                   "The Stage gate already has the selected 0540 MV before installation")
            trials = {label: {} for label, *_ in operations}
            report["trials"] = trials
            jobs, hashes = set(), None
            for label, filename, installed, expected, package in operations:
                report["phase"] = label
                print(json.dumps({"stageDocumentPhase": label}), flush=True)
                job = install_through_picker(device, editor, root, args.capture, filename, installed, trials[label], jobs)
                ensure(job not in jobs, "Stage reused the previous installation job ID")
                jobs.add(job)
                device.require_pid(pid)
                ensure(registry(device, root) == expected, "The app did not persist the selected editor catalog digest")
                verify_catalog(catalog(editor))
                current = device_hashes(device, root, package)
                if label == "retry":
                    ensure(current == hashes, "Retry changed the selected Android catalog or installed payload bytes")
                    report["androidFilesUnchangedOnRetry"] = True
                hashes = current
                trials[label].update(catalogSha256=expected, payloadFiles=len(package["files"]))
                if args.compare_directional_shader and label == "initial":
                    from capture_signed_original_stage import capture_original

                    report["phase"] = "warm-original"
                    observe(device, "the installed C preview in Original mode", seconds=210,
                            label=WEB_PREVIEW, enabled=True)
                    report["warmOriginal"] = capture_original(
                        device, pid, args.private_original_frames, tree, select, tap,
                        post_observer=observer_config, shot_prefix="control")
                    device.require_pid(pid)
                if args.compare_native_body and label in ("initial", "retry"):
                    from capture_signed_original_stage import measure_native_body

                    report["phase"] = f"{label}-original-body"
                    observe(device, "the Stage toolbar in its default Original mode", seconds=210,
                            label=WEB_PREVIEW, enabled=True)
                    trials[label]["nativeBody"] = measure_native_body(device, pid, observer_config, tree, select, tap)
            if args.require_original_mode:
                report["phase"] = "original-mode"
                # In Original mode the toolbar's action offers to switch to Web.
                # This checks the default mode that the file-open flow selects.
                observe(device, "the Stage toolbar in its default Original mode", seconds=210,
                        label=WEB_PREVIEW, enabled=True)
                report["originalDefaultVisible"] = True
            if capture_requested:
                from capture_signed_original_stage import capture_original

                report["phase"] = "original-frame-capture"
                report["nativeOriginal"] = capture_original(
                    device, pid, args.private_original_frames, tree, select, tap,
                    post_observer=None if args.compare_native_body else observer_config,
                    shot_prefix="directional" if args.compare_directional_shader else None,
                    actor_suit=1000930001 if args.compare_directional_shader else 400092002,
                    actor_shader=args.compare_directional_shader or "AS/Member", prior=report.get("warmOriginal"))
                if args.compare_directional_shader:
                    device.require_pid(pid)
                    ensure(device.run("shell", "cmd", "activity", "get-current-user").strip() == user,
                           "The Android user changed between the warm pack and the directional upgrade")
                    report["sameEditorProcessAndUser"] = True
                    report["reusedNativeWorker"] = report["nativeOriginal"]["nativeWorkerIdentity"] == report["warmOriginal"]["nativeWorkerIdentity"]
        report.update(status="PASS_SIGNED_ANDROID_STAGE_ORIGINAL_CAPTURE" if capture_requested
                      else "PASS_SIGNED_ANDROID_STAGE_SAF_INSTALL", phase="finished")
    except Exception as error:
        report.update(status="FAIL_SIGNED_ANDROID_STAGE_SAF_INSTALL", failureType=type(error).__name__)
        if device and (report["phase"] in report["trials"] or report["phase"] in {"warm-original", "original-mode", "original-frame-capture"}):
            try:
                report["visibleControls"] = visible_controls(device)
            except (RuntimeError, subprocess.SubprocessError):
                report["visibleControls"] = None
        raise
    finally:
        args.report.write_text(json.dumps(report, allow_nan=False) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
