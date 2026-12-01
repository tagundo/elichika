"""Prepare the pinned original-only PlayCover startup check and emit safe metadata."""

from collections import Counter
from contextlib import contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import selectors
import shutil
import subprocess
import sys

from stock_camera1_image import public_source
from stock_game_attach import public_report
from stock_title_probe import original_title_metadata
from stock_title_wait import public_title_before_attach
from stock_crash_frames import public_frame_receipts
from stock_launch_lifecycle import public_lifecycle
from stock_uikit_exit import (BUNDLE, EARLY_EXIT, EXACT_LOG, REGION, RELAUNCH_REGION, VERIFIED_LAUNCH,
                              categories, exact_uikit_assertion_subjects, exact_uikit_reason_families,
                              library_ax_diagnostic,
                              library_foreground_diagnostic,
                              library_launch_diagnostic, reuse_verified)


RECIPE = "3382c5132b3a005ba15a2713377872b643e8fb8e"
SERVER = "28b80a8b43898ef9544d8452fef76181839eec6e"
SUBMODULES = {"assets": "1b0154db2976ba345fb30f3516018bb04d408ce1",
              "modtools": "524518e136107b27b89cf33cb2fd9eca0f8e5acc"}
DRAFT = 443949312
ASSET = 743333911
SIZE = 67513144
IPA_SHA = "926b160d1607526e5f9924d2723fb576b1da6e2c3ff178473a21b5cab53880f6"
IPA_NAME = "QA_ORIGINAL_GL_LOCAL_allstarslocalgl.ipa"
TEMPLATE_SHA = "90680f5885dc680c17eddbbff145a561901f06e69b8e412d98b55157aa5c0b27"
ENDPOINTS = ("/login/startup", "/login/login", "/bootstrap/fetchBootstrap", "/liveMv/start")
STATES = {"IN_PROGRESS", "FAIL_GUI_IMPORT", "FAIL_VERIFICATION_BEFORE_GAME_LAUNCH",
          "FAIL_ACTUAL_LIBRARY_TILE_LAUNCH", "FAIL_VERIFICATION_AFTER_ACTUAL_GUI_LAUNCH",
          EARLY_EXIT, "FAIL_ORDINARY_OS_WINDOW_FIT_NO_GAME_INPUT_SENT",
          "ACTUAL_IMPORT_AND_LAUNCH_OBSERVED_GAMEPLAY_UNPROVEN"}
CRASH_TYPES = {"EXC_CRASH", "EXC_BAD_ACCESS", "EXC_BREAKPOINT", "EXC_BAD_INSTRUCTION",
               "EXC_RESOURCE", "EXC_GUARD"}
TERMINATION_TYPES = {"DYLD", "CODESIGNING", "SIGNAL", "WATCHDOG", "FRONTBOARD", "RUNNINGBOARD"}
RECIPE_STAGES = {"verify-apple-silicon-windowserver", "download-pinned-playcover",
                 "open-actual-playcover", "start-disposable-frozen-elichika"}
CASE_STAGES = {"gui-import", "import-failed", "verify-imported-bundle", "verification-failed",
               "launch-imported-app", "launch-failed", "post-gui-verification-failed",
               "early-process-exit", "window-fit-blocked", "observed", "same-install-normal-relaunch"}
OS_LOG_STATES = {"NO_EXACT_OBSERVED_PID", EXACT_LOG,
                 "OS_LOG_UNAVAILABLE", "OS_LOG_OUTPUT_EXCEEDS_BOUND", "OS_LOG_READ_FAILED"}
DISPLAY_READY = {"ready_unchanged", "ready_changed"}
DISPLAY_CLEANUP = {"cleanup_unchanged", "restore_verified", "restore_unverified"}
DISPLAY_FAILURE = {"single_primary_geometry_unavailable", "no_suitable_mode", "suitable_mode_unverified"}
STOCK_WINDOW = (1478, 859)
FIT_REASONS = {"unexpected_owner", "foreground_lost", "quartz_unavailable",
               "display_count_not_one", "display_coordinates_unmatched", "invalid_work_area",
               "no_onscreen_game_window", "ambiguous_onscreen_game_windows", "window_unstable",
               "game_window_too_small", "needs_larger_work_area", "no_matching_ax_window",
               "ax_position_not_settable", "invalid_ax_position", "ax_position_rejected",
               "move_unverified", "stable_already_visible", "stable_position_only"}
STARTUP_LABELS = ("startup-no-observed-pid", "startup-early-exit",
                  "startup-post-gui-verification", "startup-visible-process",
                  "startup-exited-during-ui")

SELECT_CANDIDATES = """    selected_candidates = [next(row for row in manifest['candidates'] if row['region'] == region)
                           for region in selected_regions]
"""
RELAUNCH_POLICY = "    assert not same_install_relaunch or startup_only, 'Extra same-install relaunch is diagnostic-only'\n"
RELAUNCH_POLICY_ORIGINAL = """    assert not same_install_relaunch or (not startup_only and
        selected_regions == ['GL_LOCAL'] and len(selected_controls) == 1 and not selected_candidates and
        selected_controls[0]['region'] == 'GL_LOCAL_ORIGINAL_CONTROL' and
        selected_controls[0]['role'] == 'original-control' and install_profile == 'standard' and
        a.server_source and a.server_binary), 'A same-install retry requires the pinned original-only fixture'
"""
EXECUTE_CANDIDATE = "        for candidate in execution_plan:\n"
CHECK_RELAUNCH = """            if candidate.get('reuse_previous_install'):
                from stock_uikit_exit import should_relaunch
                [base] = [row for row in report['candidates'] if row['region'] == candidate['base_region']]
                if not should_relaunch(base, a.evidence / candidate['base_region']):
                    continue
"""
SAME_INSTALL_LIBRARY = """                host_command(pcid,True)
                settle_playcover_library(folder,'same-install-library-first-run-ui')
                write(folder/'same-install-no-reimport.json',{'original_import_region':candidate['base_region'],
                    'import_called':False,'PlayCover_restarted':False,'state':host_state(pcid),
                    'qualification':'One additional ordinary library launch against the unchanged installed app; first attempt remains recorded separately.'})
"""
REFRESH_SAME_INSTALL_LIBRARY = """                from stock_uikit_exit import refresh_library, refreshed_library_verified
                from stock_uikit_exit import settled_library_window_id
                refresh = refresh_library(pc, pcid, host_state, command, wait_for)
                settle_playcover_library(folder,'same-install-library-first-run-ui',False)
                [settled] = host_state(pcid)['applications']
                refresh.update(settled_library_pid=settled['pid'],
                               settled_library_window_id=settled_library_window_id(settled),
                               PlayCover_restarted=refresh['prior_library_pid'] is not None)
                assert refreshed_library_verified(refresh), 'Fresh PlayCover library must stay bound through settlement'
                write(folder/'same-install-no-reimport.json',{'original_import_region':candidate['base_region'],
                    'import_called':False,**refresh})
"""
SELECT_LIBRARY_PID = "            pc_pid = pc_apps[0]['pid']\n"
CHECK_FRESH_LIBRARY_PID = """            if candidate.get('reuse_previous_install'):
                assert pc_pid == refresh['fresh_library_pid'], 'Retry must target the same settled PlayCover library'
"""
TILE_COMMAND = """            launch_wall = time.time()
            launch = command([build/'AXPlayCoverLaunch','--pid',pc_pid,'--proof-dir',
                              folder/'actual-library-doubleclick','--exact',library_caption],timeout=45)
"""
RETRY_TILE_COMMAND = """            tile_options = []
            if candidate.get('reuse_previous_install'):
                before_tile = host_state(candidate['bundle_id'])
                assert not before_tile.get('error') and before_tile.get('applications') == [], 'No game may be running before the verified retry tile'
                tile_options = ['--window-id',refresh['settled_library_window_id'],'--activate-exact-library','1']
            launch_wall = time.time()
            launch = command([build/'AXPlayCoverLaunch','--pid',pc_pid,'--proof-dir',
                              folder/'actual-library-doubleclick','--exact',library_caption,*tile_options],timeout=45)
"""
OBSERVE_GAME_PID = """            running = wait_for(lambda:host_state(candidate['bundle_id']).get('applications'),30) if launch['code'] == 0 else None
"""
OBSERVE_POSTED_RETRY = """            if launch['code'] != 0 and candidate.get('reuse_previous_install'):
                from stock_uikit_exit import has_posted_retry_click, verified_live_retry_game
                if (result.get('pinned_standard_playtools_verified') is True and
                        result.get('bundle_verification_passed') is True and
                        has_posted_retry_click(folder, pc_pid, refresh['settled_library_window_id'], launch_wall)):
                    executable = app / installed_info['CFBundleExecutable']
                    running = wait_for(lambda:verified_live_retry_game(
                        host_state(candidate['bundle_id']), app, alias, executable),30)
                    result['observed_after_posted_retry_click'] = bool(running)
"""
LIFECYCLE_INITIALIZE = "    server = None\n"
LIFECYCLE_PID = "            pid = running[0]['pid']; result['actual_pid'] = pid\n"
LIFECYCLE_START = f"""            from stock_launch_lifecycle import start_lifecycle, stop_lifecycle
            stop_lifecycle(launch_lifecycle)
            launch_lifecycle = start_lifecycle(result, running, folder, build, app, alias,
                                               installed_info, {IPA_SHA!r})
"""
LIFECYCLE_CLEANUP = "    finally:\n        if server:\n"

NO_OBSERVED_CRASH = "                startup_capture(0,'startup-no-observed-pid')\n"
POST_FAILURE = """            if not result['post_actual_gui_launch_bundle_verified']:
                result['status'] = 'FAIL_VERIFICATION_AFTER_ACTUAL_GUI_LAUNCH'
"""


PRELAUNCH_MARKER = "            stage('launch-imported-app-'+candidate['region'])\n"
CAMERA1_PRELAUNCH = f"""            if candidate.get('role') == 'original-control' and candidate['sha256'] == {IPA_SHA!r}:
                from stock_camera1_image import prelaunch_source_report
                result['camera1_source'] = prelaunch_source_report(folder / 'install-verification', candidate['sha256'])
"""
CAMERA1_EXTRACT_MARKER = """                    with archive.open(entry) as source, target.open('xb') as dest: shutil.copyfileobj(source, dest, CHUNK)
                    report['macho_files'][relative] = compare_macho(target, installed, a.allow_dylib)
"""
CAMERA1_HASH_EXTRACT = """                    camera1_source = (a.original_control and proof.name == 'install-verification' and
                                      original_info['CFBundleExecutable'] == relative == 'global')
                    with archive.open(entry) as source, target.open('xb') as dest:
                        if camera1_source:
                            source_sha = hashlib.sha256()
                            while block := source.read(CHUNK):
                                dest.write(block)
                                source_sha.update(block)
                        else:
                            shutil.copyfileobj(source, dest, CHUNK)
                    camera1_converted = (a.original_control and original_info['CFBundleExecutable'] == relative == 'global'
                                         and proof.name in {'install-verification', 'post-gui-install-verification'})
                    report['macho_files'][relative] = compare_macho(target, installed, a.allow_dylib,
                                                                   camera1_converted=camera1_converted)
                    if camera1_source:
                        report['macho_files'][relative]['camera1_original_sha256'] = source_sha.hexdigest()
"""

CAMERA1_COMPARE = "def compare_macho(candidate, installed, allow_dylibs=()):\n"
CAMERA1_COMPARE_WITH_HEADER = """def compare_macho(candidate, installed, allow_dylibs=(), *, camera1_converted=False):
    if camera1_converted:
        from stock_camera1_image import converted_installed_digest, descriptor_stamp
        converted_identity = descriptor_stamp(installed.stat())
"""
CAMERA1_INSTALLED_SHA = "'installed_sha256': file_sha(installed)}"
CAMERA1_VERIFIED_MAIN = "    return {'original_code_data_preserved': True,"
CAMERA1_CONVERTED_DIGEST = """    if camera1_converted:
        installed_sha, converted_header = converted_installed_digest(installed, after['command_end'], converted_identity)
    else:
        installed_sha, converted_header = file_sha(installed), {}
"""

FINAL_OBSERVATION = """            result['status'] = 'ACTUAL_IMPORT_AND_LAUNCH_OBSERVED_GAMEPLAY_UNPROVEN'
"""
ATTACH_BEFORE_EXIT = f"""            from stock_uikit_exit import reuse_verified
            if (candidate.get('role') == 'original-control' and
                    (result.get('actual_playcover_import') is True or reuse_verified(result, folder)) and
                    result.get('bundle_verification_passed') is True and
                    result.get('actual_library_doubleclick_delivered') is True and
                    installed_info.get('CFBundleExecutable') == 'global' and
                    result.get('post_actual_gui_launch_bundle_verified') is True and
                    result.get('ordinary_window_fit_verified') is True and
                    result.get('process_alive_after_observation') is True and
                    result.get('final_screen', {{}}).get('status') == 'CAPTURED'):
                from stock_title_wait import observe_title_wait
                result['original_title_before_attach'] = observe_title_wait(
                    folder, result, {IPA_SHA!r}, app, build, before_attach=True)
                from stock_game_attach import attach_before_exit
                source_image = folder / 'post-gui-install-verification' / 'candidate-macho' / 'global'
                result['game_attach'] = attach_before_exit(pid, app, source_image, build / 'HostEvidence',
                                                           result.get('camera1_source'), folder, candidate['sha256'])
"""


def emit(**fields):
    print("MAC_PLAYCOVER_STOCK " + json.dumps(fields, sort_keys=True), flush=True)


def need(test):
    if not test:
        raise ValueError("pinned startup preflight failed")


def read_json(path):
    return json.loads(path.read_text())


def capture(argv, cwd=None):
    return subprocess.run(argv, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                          check=True, timeout=30, text=True).stdout.strip()


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def draft_asset():
    release = json.loads(capture(["gh", "api", "--method", "GET",
                                  f"repos/tagundo/elichika/releases/{DRAFT}"]))
    need(release.get("draft") is True and release.get("published_at") is None)
    [item] = [item for item in release["assets"] if item["id"] == ASSET]
    need((item["name"], item["size"], item["digest"]) == (IPA_NAME, SIZE, "sha256:" + IPA_SHA))


def fetch_ipa(work):
    draft_asset()
    fixtures = work / "fixtures"
    fixtures.mkdir(parents=True, exist_ok=True)
    original = fixtures / IPA_NAME
    with original.open("xb") as out, (work / "asset.stderr").open("xb") as err:
        subprocess.run(["gh", "api", "--method", "GET", f"repos/tagundo/elichika/releases/assets/{ASSET}",
                        "-H", "Accept: application/octet-stream"], stdout=out, stderr=err,
                       check=True, timeout=180)
    need(original.stat().st_size == SIZE and digest(original) == IPA_SHA)
    draft_asset()
    emit(step="fixture", status="exact_unpublished_original")


def patch_window_fit(destination):
    source = destination / "PlayCoverAX.swift"
    content = source.read_text()
    fit_start = '} else if command == "fit-game-window" {'
    fit_end = '} else if command == "press" {'
    initial_walk = "\nvisit(application, 0)\n"
    need(content.count(fit_start) == content.count(fit_end) == content.count(initial_walk) == 1)
    before_fit = content.index(fit_start)
    after_fit = content.index(fit_end, before_fit)
    fit = Path(__file__).with_name("stock-window-fit.swift.inc").read_text()
    need(fit.startswith(fit_start + "\n") and fit.endswith("\n"))
    content = content[:before_fit] + fit + content[after_fit:]
    source.write_text(content.replace(initial_walk, '\nif command != "fit-game-window" { visit(application, 0) }\n'))


def patch_library_activation(destination):
    source = destination / "AXPlayCoverLaunch.swift"
    content = source.read_text()
    insert = "func window(_ pid: Int32, _ requested: UInt32?) throws -> Window {"
    options = '["--pid","--proof-dir","--exact","--window-id"]'
    first_observation = '    let firstImage=try observe(pid,requested,proof,"initial")'
    need(all(content.count(anchor) == 1 for anchor in (insert, options, first_observation)))
    helper = Path(__file__).with_name("stock-library-activation.swift.inc").read_text()
    initial = """    if let activation = values["--activate-exact-library"] {
        guard activation == "1", let settledWindow = requested else {
            throw QAError.invalid("Exact retry activation requires a settled window ID")
        }
        try activateExactLibrary(pid, settledWindow)
    }
"""
    content = content.replace(insert, helper + "\n" + insert)
    content = content.replace(options, '["--pid","--proof-dir","--exact","--window-id","--activate-exact-library"]')
    source.write_text(content.replace(first_observation, initial + first_observation))


def patch_library_phases(destination):
    source = destination / "AXPlayCoverLaunch.swift"
    content = source.read_text()
    helper = Path(__file__).with_name("stock-library-phases.swift.inc").read_text()
    # Bind diagnostic phase labels to each existing guard in the pinned helper.
    replacements = (
        ("func foreground(_ pid: Int32) throws {",
         helper + "\nfunc foreground(_ pid: Int32, _ phase: StockAXPhase) throws {\n"
         "    var traceFront: NSRunningApplication? = nil\n"
         "    defer { stockAXTrace(phase, pid, traceFront ?? NSWorkspace.shared.frontmostApplication) }"),
        ("    try require(NSWorkspace.shared.frontmostApplication?.processIdentifier == pid,",
         "    let front = NSWorkspace.shared.frontmostApplication\n"
         "    traceFront = front\n"
         "    try require(front?.processIdentifier == pid,"),
        ("func window(_ pid: Int32, _ requested: UInt32?) throws -> Window {\n    try foreground(pid)",
         "func window(_ pid: Int32, _ requested: UInt32?, _ phase: StockAXPhase) throws -> Window {\n"
         "    try foreground(pid, phase)"),
        ("    let target = try window(pid, requested)",
         "    let initial = name == \"initial\"\n"
         "    let target = try window(pid, requested, initial ? .initialWindow : .freshWindow)"),
        ("    try foreground(pid)\n    let after = try window(pid, target.id)",
         "    try foreground(pid, initial ? .initialCapture : .freshCapture)\n"
         "    let after = try window(pid, target.id, initial ? .initialWindowRecheck : .freshWindowRecheck)"),
        ("func nativeCaption(_ pid: Int32, _ caption: String) throws -> NativeCaption {\n    try foreground(pid)",
         "func nativeCaption(_ pid: Int32, _ caption: String, _ initial: Bool) throws -> NativeCaption {\n"
         "    try foreground(pid, initial ? .initialCaption : .freshCaption)"),
        ("    visit(application, 0)\n    try foreground(pid)",
         "    visit(application, 0)\n"
         "    try foreground(pid, initial ? .initialCaptionRecheck : .freshCaptionRecheck)"),
        ("func nativeDoubleClick(_ image: Observation, _ target: NativeCaption) throws -> [String: Double] {\n"
         "    try foreground(image.window.pid)\n    let current = try window(image.window.pid, image.window.id)",
         "func nativeDoubleClick(_ image: Observation, _ target: NativeCaption, _ proof: URL?) throws -> [String: Double] {\n"
         "    try foreground(image.window.pid, .click1Preflight)\n"
         "    let current = try window(image.window.pid, image.window.id, .click1Window)"),
        ("    move.post(tap: .cghidEventTap)",
         "    try foreground(current.pid, .beforeClick1)\n    move.post(tap: .cghidEventTap)"),
        ("    firstUp.post(tap: .cghidEventTap)\n",
         "    firstUp.post(tap: .cghidEventTap)\n"
         "    stockAXTrace(.afterClick1, current.pid, NSWorkspace.shared.frontmostApplication)\n"
         "    if let proof = proof { try stockPostedClick(1, current, proof) }\n"),
        ("    try foreground(image.window.pid)\n    let secondWindow = try window(image.window.pid, image.window.id)",
         "    try foreground(image.window.pid, .click2Preflight)\n"
         "    let secondWindow = try window(image.window.pid, image.window.id, .click2Window)"),
        ("    secondDown.post(tap: .cghidEventTap)",
         "    try foreground(secondWindow.pid, .beforeClick2)\n    secondDown.post(tap: .cghidEventTap)"),
        ("    secondUp.post(tap: .cghidEventTap)\n",
         "    secondUp.post(tap: .cghidEventTap)\n"
         "    stockAXTrace(.afterInput, secondWindow.pid, NSWorkspace.shared.frontmostApplication)\n"
         "    if let proof = proof { try stockPostedClick(2, secondWindow, proof) }\n"),
        ("let first=try nativeCaption(pid,caption)", "let first=try nativeCaption(pid,caption,true)"),
        ("let second=try nativeCaption(pid,caption)", "let second=try nativeCaption(pid,caption,false)"),
        ("let point=try nativeDoubleClick(freshImage,second)",
         "let point=try nativeDoubleClick(freshImage,second,values[\"--activate-exact-library\"] == nil ? nil : proof)"),
    )
    for original, replacement in replacements:
        need(content.count(original) == 1)
        content = content.replace(original, replacement)
    source.write_text(content)

    host = destination / "HostEvidence.swift"
    content = host.read_text()
    row = '"bundle_path": app.bundleURL?.path ?? "", "active": app.isActive, "windows": windows]'
    need(content.count(row) == 1)
    host.write_text(content.replace(row, row[:-1] +
                    ', "executable_url": app.executableURL?.path ?? ""]'))


def copy_recipe(source, destination, *, chooser_token_detail=False):
    need(capture(["git", "rev-parse", "HEAD"], source) == RECIPE)
    need(not capture(["git", "status", "--porcelain", "--untracked-files=no"], source))
    shutil.copytree(source / "qa" / "playcover", destination)
    patch_window_fit(destination)
    patch_library_activation(destination)
    patch_library_phases(destination)
    vision = destination / "VisionQA.swift"
    content = vision.read_text()
    entry = "do {\n    let args = Array(CommandLine.arguments.dropFirst())\n"
    need(content.count(entry) == 1)
    chooser = Path(__file__).with_name("stock-chooser-ocr.swift.inc").read_text()
    vision.write_text(content.replace(entry, chooser + entry +
                      '    if args.first == "stock-chooser-ocr" {\n'
                      "        try stockChooserOCR(Array(args.dropFirst()))\n"
                      "        exit(0)\n    }\n"))
    host = destination / "HostEvidence.swift"
    content = host.read_text()
    host_entry = "guard [2, 3].contains(CommandLine.arguments.count) else { exit(2) }"
    need(content.count(host_entry) == 1)
    observer = Path(__file__).with_name("stock-launch-lifecycle.swift.inc").read_text()
    host.write_text(content.replace(host_entry, observer + host_entry))
    for name in ("stock_game_attach.py", "stock_camera1_image.py", "stock_uikit_exit.py",
                 "stock_crash_frames.py", "stock_title_probe.py", "stock_title_wait.py",
                 "stock_launch_lifecycle.py"):
        shutil.copyfile(Path(__file__).with_name(name), destination / name)
    manifest_path = destination / "manifest.json"
    manifest = read_json(manifest_path)
    [control] = [row for row in manifest["controls"] if row["region"] == REGION]
    need((control["role"], control["bundle_id"], control["asset_id"], control["name"],
          control["sha256"], manifest["server_source_ref"]) ==
         ("original-control", BUNDLE, ASSET, IPA_NAME, IPA_SHA, SERVER))
    need(manifest["playcover_dmg_sha256"] ==
         "54e01381205ed7de05f8316ca229eab39ab8f6202b0dda4de07e98396e64d79e")
    manifest.update(controls=[control], candidates=[], execution_regions=["GL_LOCAL"],
                    startup_only=False, same_install_relaunch=True,
                    diagnostic_install_profile="standard")
    manifest_path.write_text(json.dumps(manifest) + "\n")

    runner_path = destination / "run_qa.py"
    runner = runner_path.read_text()
    need(all(runner.count(anchor) == 1 for anchor in
             (SELECT_CANDIDATES, RELAUNCH_POLICY, EXECUTE_CANDIDATE, SAME_INSTALL_LIBRARY,
              SELECT_LIBRARY_PID, TILE_COMMAND, OBSERVE_GAME_PID, NO_OBSERVED_CRASH,
              POST_FAILURE, PRELAUNCH_MARKER, FINAL_OBSERVATION, LIFECYCLE_INITIALIZE,
              LIFECYCLE_PID, LIFECYCLE_CLEANUP)))
    runner = runner.replace(SELECT_CANDIDATES, "    selected_candidates = []\n")
    runner = runner.replace(RELAUNCH_POLICY, RELAUNCH_POLICY_ORIGINAL)
    runner = runner.replace(EXECUTE_CANDIDATE, EXECUTE_CANDIDATE + CHECK_RELAUNCH)
    runner = runner.replace(SAME_INSTALL_LIBRARY, REFRESH_SAME_INSTALL_LIBRARY)
    runner = runner.replace(SELECT_LIBRARY_PID, SELECT_LIBRARY_PID + CHECK_FRESH_LIBRARY_PID)
    runner = runner.replace(TILE_COMMAND, RETRY_TILE_COMMAND)
    runner = runner.replace(OBSERVE_GAME_PID, OBSERVE_GAME_PID + OBSERVE_POSTED_RETRY)
    runner = runner.replace(NO_OBSERVED_CRASH, "")
    runner = runner.replace(POST_FAILURE, POST_FAILURE +
                            "                startup_capture(pid, 'startup-post-gui-verification')\n")
    runner = runner.replace(PRELAUNCH_MARKER, CAMERA1_PRELAUNCH + PRELAUNCH_MARKER)
    runner = runner.replace(LIFECYCLE_INITIALIZE, LIFECYCLE_INITIALIZE + "    launch_lifecycle = None\n")
    runner = runner.replace(LIFECYCLE_PID, LIFECYCLE_PID + LIFECYCLE_START)
    runner = runner.replace(LIFECYCLE_CLEANUP, "    finally:\n"
                            "        from stock_launch_lifecycle import stop_lifecycle\n"
                            "        stop_lifecycle(launch_lifecycle)\n        if server:\n")
    title_before_attach = ATTACH_BEFORE_EXIT
    if chooser_token_detail:
        anchor = "before_attach=True)"
        need(title_before_attach.count(anchor) == 1)
        title_before_attach = title_before_attach.replace(anchor, "before_attach=True, chooser_token_detail=True)")
    runner_path.write_text(runner.replace(FINAL_OBSERVATION, title_before_attach + FINAL_OBSERVATION))

    verifier_path = destination / "verify_playcover_install.py"
    verifier = verifier_path.read_text()
    need(all(verifier.count(anchor) == 1 for anchor in
             (CAMERA1_EXTRACT_MARKER, CAMERA1_COMPARE, CAMERA1_INSTALLED_SHA, CAMERA1_VERIFIED_MAIN)))
    verifier = verifier.replace(CAMERA1_EXTRACT_MARKER, CAMERA1_HASH_EXTRACT)
    verifier = verifier.replace(CAMERA1_COMPARE, CAMERA1_COMPARE_WITH_HEADER)
    verifier = verifier.replace(CAMERA1_VERIFIED_MAIN, CAMERA1_CONVERTED_DIGEST + CAMERA1_VERIFIED_MAIN)
    verifier_path.write_text(verifier.replace(CAMERA1_INSTALLED_SHA, "'installed_sha256': installed_sha, **converted_header}"))

    capture_path = destination / "capture_startup.py"
    startup = capture_path.read_text()
    metal_prefixes = r"|Metal\b|Renderer:"
    faulting_thread = "    record['faulting_thread'] = data.get('faultingThread')\n"
    need(startup.count(metal_prefixes) == startup.count(faulting_thread) == 1)
    startup = startup.replace(
        metal_prefixes, r"|Metal\b|Initializing Metal device caps:|Using Metal device:|Renderer:"
    )
    startup = startup.replace(faulting_thread, faulting_thread + """
    from stock_crash_frames import private_frame_receipt
    frames = private_frame_receipt(data, pid, executable, bundle)
    if frames is not None:
        record['stock_frame_families'] = frames
""")
    capture_path.write_text(startup)


def build_server(server, recipe, work):
    need(capture(["git", "rev-parse", "HEAD"], server) == SERVER)
    for path, pin in SUBMODULES.items():
        need(capture(["git", "rev-parse", "HEAD"], server / path) == pin)
    need(not (server / "userdata.db").exists())
    legacy = server / "yumemichi_userdata.db"
    need(legacy.is_file() and not legacy.is_symlink() and digest(legacy) == TEMPLATE_SHA)
    legacy.unlink()
    (server / "config.json").write_text(json.dumps({
        "server_address": "127.0.0.1:8080", "locales": "ja,en",
        "tutorial": False, "cdn_cache": False
    }))
    binary = work / "server"
    account_seed = work / "seed-account"
    env = {**os.environ, "CGO_ENABLED": "0", "ELICHIKA_TEST_RUNTIME": str(server),
           "ELICHIKA_TEST_FIXTURE_LANGUAGE": "en"}
    commands = [
        ["go", "build", "-trimpath", "-o", str(binary), "."],
        [str(binary), "rebuild_assets"],
        ["go", "build", "-trimpath", "-o", str(account_seed), str(recipe / "seed_account.go")],
        [str(account_seed)],
    ]
    with (work / "server-build.log").open("xb") as log:
        for argv in commands:
            subprocess.run(argv, cwd=server, env=env, stdout=log, stderr=log,
                           check=True, timeout=900)
    emit(step="server", status="pinned_assets_and_synthetic_account_ready",
         source=SERVER, binary_sha256=digest(binary))
    return binary


def window_fit_metadata(original):
    report = original / "normal-os-window-fit" / "window-fit-status.json"
    if report.is_file():
        data = read_json(report)
        reason = data.get("reason")
        result = {"reason": reason if reason in FIT_REASONS else "unknown_code"}
        for field in ("window_size", "work_area"):
            pair = data.get(field)
            if (isinstance(pair, list) and len(pair) == 2 and
                    all(type(x) in (int, float) and math.isfinite(x) and 0 < x <= 32768 for x in pair)):
                result[field] = pair
        if type(data.get("larger_mode_advertised")) is bool:
            result["larger_mode_advertised"] = data["larger_mode_advertised"]
        return result
    command = original / "normal-os-window-fit-command.json"
    if not command.is_file():
        return {"reason": "not_reached"}
    receipt = read_json(command)
    if receipt.get("error") == "timeout":
        return {"reason": "helper_timeout"}
    return {"reason": "helper_no_receipt"}


def startup_metadata(evidence, runner_status, *, assertion_subjects=False):
    summary = read_json(evidence / "summary.json")
    rows = summary.get("candidates", [])
    regions = [REGION, RELAUNCH_REGION][:len(rows)]
    need([row["region"] for row in rows] == regions)
    need(all((row["sha256"], row["role"]) == (IPA_SHA, "original-control") for row in rows))
    attempts = [startup_attempt(evidence, summary, row, region, runner_status,
                                assertion_subjects=assertion_subjects)
                for row, region in zip(rows, regions)]
    result = attempts[-1].copy() if attempts else startup_attempt(
        evidence, summary, {}, REGION, runner_status, assertion_subjects=assertion_subjects)
    result["attempts"] = attempts
    return result


def startup_attempt(evidence, summary, observed, region, runner_status, *, assertion_subjects=False):
    if summary.get("status") == "BLOCKED_ACTUAL_PLAYCOVER_QA":
        state = "recipe_blocked"
    else:
        state = observed.get("status", "not_reached")
        state = state if state in STATES else "not_reached"

    pid = observed.get("actual_pid")
    latest = evidence / region
    lines, crashes, log_read_states, player_logs = [], {}, set(), set()
    assertion_categories, scene_categories, assertion_reasons = set(), set(), set()
    subjects = set()
    available, launch_assertion, scene_failure = False, False, False
    for label in STARTUP_LABELS:
        path = latest / label / "startup-diagnostic.json"
        if not path.is_file():
            continue
        data = read_json(path)
        need(data["bundle_identifier"] == BUNDLE and data["pid"] == (pid or 0))
        available = True
        assertion_reasons.update(exact_uikit_reason_families(data, pid))
        if assertion_subjects and state == EARLY_EXIT:
            subjects.update(exact_uikit_assertion_subjects(data, pid))
        for row in (data["crashes"] if pid else []):
            sha = row["sha256"]
            need(isinstance(sha, str) and re.fullmatch(r"[a-f0-9]{64}", sha))
            crashes.setdefault(sha, row)
        for row in data.get("log_files", []):
            lines.extend(row.get("allowlisted_startup_lines", []))
            launch_assertion |= bool(row.get("objc_launch_assertions"))
            if row.get("file") in {"Player.log", "unity.log", "Unity.log"}:
                player_logs.add(row.get("sha256"))
        unified = data.get("unified_startup", {})
        state_key = unified.get("status")
        if state_key in OS_LOG_STATES:
            log_read_states.add(state_key)
        if pid and state_key == EXACT_LOG:
            assertions, scenes = categories(data)
            assertion_categories.update(assertions)
            scene_categories.update(scenes)
        for row in unified.get("records", []):
            if "message" in row:
                lines.append(row["message"])
            launch_assertion |= bool(row.get("objc_launch_assertion"))
            scene_failure |= bool(row.get("scene_creation_failure"))
    launch_assertion |= any(bool(row.get("objc_launch_assertions")) for row in crashes.values())
    namespaces = {row.get("termination", {}).get("namespace") for row in crashes.values()}
    exceptions = {row.get("exception", {}).get("type") for row in crashes.values()}
    unity = any(line.startswith("Initialize engine version:") for line in lines)
    gfx = any(re.search(r"^(?:GfxDevice:|Creating GfxDevice:)", line, re.I) for line in lines)
    metal_device = r"^(?:Metal (?:selected device|renderer|device name):|Initializing Metal device caps:|" \
                   r"Using Metal device:|Metal:\s*(?:Using|Selected)\s+(?:Metal\s+)?device\b)"
    failed_device = r"^(?:Metal:\s*)?(?:No supported renderers|(?:Failed|Unable|Could not)" \
                    r" to (?:create|initialize).*(?:device|Metal|graphics))"
    metal = any(re.search(metal_device, line, re.I) for line in lines)
    graphics_failure = any(re.search(failed_device, line, re.I) for line in lines)
    loader_failure = "DYLD" in namespaces or any(bool(row.get("loader_reasons")) for row in crashes.values())
    endpoints = Counter(row["path"] for row in summary.get("actual_server_request_metadata", [])
                        if row["path"] in ENDPOINTS and 200 <= row["status"] < 300)
    phases = [row["stage"] for row in summary.get("stages", [])]
    known = RECIPE_STAGES | {phase + "-" + region for phase in CASE_STAGES}
    last_stage = next((phase for phase in reversed(phases) if phase in known), "not_reached")
    server_ready = "gui-import-" + REGION in phases
    fit = window_fit_metadata(latest)
    safe_fit = (observed.get("ordinary_window_fit_verified") is True and
                fit["reason"] in {"stable_already_visible", "stable_position_only"})
    final_host = latest / "game-final-host.json"
    final_apps = read_json(final_host).get("applications", []) if final_host.is_file() else []
    app_visible = (bool(pid) and [app["pid"] for app in final_apps] == [pid] and
                   observed.get("process_alive_after_observation") is True and
                   observed.get("final_screen", {}).get("status") == "CAPTURED")
    reused = (region == RELAUNCH_REGION and "same-install-normal-relaunch-" + region in phases
              and reuse_verified(observed, latest))
    installed = observed.get("actual_playcover_import") is True if region == REGION else reused
    verified = installed and all(observed.get(key) is True for key in VERIFIED_LAUNCH)
    passed = (runner_status == 0 and server_ready and verified and app_visible and safe_fit and
              unity and gfx and metal and not graphics_failure and bool(pid) and not crashes)
    foreground = ({"library_foreground": library_foreground_diagnostic(latest)}
                  if region == RELAUNCH_REGION else {})
    crash_postmortems = (public_frame_receipts(crashes.values(), pid)
                         if installed and observed.get("pinned_standard_playtools_verified") is True and
                         observed.get("post_actual_gui_launch_bundle_verified") is True else [])
    subject_metadata = ({"uikit_assertion_subjects": sorted(subjects)}
                        if assertion_subjects and verified and
                        observed.get("pinned_standard_playtools_verified") is True and state == EARLY_EXIT else {})
    return dict(step="original_launch", status=state, observed_stage=last_stage, startup_pass=passed,
                attempt="same_install_relaunch" if region == RELAUNCH_REGION else "initial",
                same_install_reuse_verified=reused, library_launch_diagnostic=library_launch_diagnostic(observed),
                library_ax_phases=library_ax_diagnostic(latest),
                startup_diagnostics_available=available, window_fit=fit,
                launch_lifecycle=public_lifecycle(latest, observed, IPA_SHA),
                camera1_source=public_source(observed.get("camera1_source")),
                game_attach=public_report(observed.get("game_attach")),
                original_title=original_title_metadata(latest, observed, passed, IPA_SHA),
                original_title_before_attach=public_title_before_attach(
                    observed.get("original_title_before_attach"), passed),
                player_log_count=len(player_logs), os_log_states=sorted(log_read_states),
                server_ready_before_import=server_ready, original_bundle_verified=verified,
                original_prelaunch_verified=(installed and observed.get("bundle_verification_passed") is True and
                                             observed.get("pinned_standard_playtools_verified") is True),
                original_postlaunch_verified=(installed and observed.get("post_actual_gui_launch_bundle_verified") is True),
                observed_after_posted_retry_click=observed.get("observed_after_posted_retry_click") is True,
                launch_pid_observed=bool(pid), game_window_visible=app_visible,
                unity_init_marker=unity, unity_device_marker=gfx, game_metal_marker=metal,
                graphics_failure=graphics_failure, loader_failure=loader_failure,
                uikit_launch_assertion=launch_assertion, scene_creation_failure=scene_failure,
                uikit_assertion_categories=sorted(assertion_categories), scene_failure_categories=sorted(scene_categories),
                uikit_reason_families=(sorted(assertion_reasons) if verified and
                                       observed.get("pinned_standard_playtools_verified") is True and
                                       state == EARLY_EXIT else []),
                matching_crashes=len(crashes), crash_postmortems=crash_postmortems,
                termination_classes=sorted(namespaces & TERMINATION_TYPES),
                exception_types=sorted(exceptions & CRASH_TYPES), loopback_http_2xx=dict(endpoints),
                **foreground, **subject_metadata)


def display_record(line, statuses):
    row = json.loads(line)
    need(isinstance(row, dict))
    status = row.get("status")
    need(status in statuses and set(row) <= {"status", "mode", "work_area"})
    result = {"status": status}
    for field in ("mode", "work_area"):
        if field in row:
            pair = row[field]
            need(isinstance(pair, list) and len(pair) == 2 and
                 all(type(x) in (int, float) and math.isfinite(x) and 0 < x <= 32768 for x in pair))
            result[field] = pair
    if status in DISPLAY_READY:
        need("mode" in result and "work_area" in result and
             all(mode >= area >= required
                 for mode, area, required in zip(result["mode"], result["work_area"], STOCK_WINDOW)))
    return result


@contextmanager
def display_mode(work, sdk):
    source = Path(__file__).with_name("StockDisplay.swift")
    helper = work / "stock-display"
    with (work / "stock-display.local.log").open("xb") as log:
        compile_status = subprocess.run(
            ["xcrun", "--sdk", "macosx", "swiftc", "-sdk", sdk, "-swift-version", "5",
             "-target", "arm64-apple-macosx15.0", str(source), "-o", str(helper)],
            stdout=log, stderr=log, timeout=60).returncode
        if compile_status != 0:
            emit(step="display_mode", status="helper_compile_failed")
            need(False)
        with subprocess.Popen([str(helper)], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=log, text=True) as process:
            try:
                with selectors.DefaultSelector() as selector:
                    selector.register(process.stdout, selectors.EVENT_READ)
                    if not selector.select(timeout=25):
                        emit(step="display_mode", status="helper_ready_timeout")
                        need(False)
                line = process.stdout.readline()
                if not line:
                    emit(step="display_mode", status="helper_no_receipt")
                    need(False)
                ready = display_record(line, DISPLAY_READY | DISPLAY_FAILURE)
                emit(step="display_mode", **ready)
                need(ready["status"] in DISPLAY_READY and process.poll() is None)
                yield
            finally:
                process.stdin.close()
                try:
                    process.wait(timeout=9)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                    emit(step="display_cleanup", status="app_scope_terminated")
                else:
                    line = process.stdout.readline()
                    if line:
                        emit(step="display_cleanup", **display_record(line, DISPLAY_CLEANUP))


def launch(source, server, work, *, assertion_subjects=False, chooser_token_detail=False):
    need(not (Path.home() / "Library" / "Containers" / BUNDLE).exists())
    original = work / "fixtures" / IPA_NAME
    need(original.stat().st_size == SIZE and digest(original) == IPA_SHA)
    recipe = work / "recipe"
    copy_recipe(source, recipe, chooser_token_detail=chooser_token_detail)
    emit(step="recipe", status="pinned_original_only_standard_playcover")
    binary = build_server(server, recipe, work)
    evidence = work / "local-evidence"
    sdk = capture(["xcrun", "--sdk", "macosx", "--show-sdk-path"])
    with display_mode(work, sdk), (work / "playcover-local.log").open("xb") as log:
        code = subprocess.run([sys.executable, "-B", str(recipe / "run_qa.py"),
                               "--fixtures", str(work / "fixtures"), "--evidence", str(evidence),
                               "--server-source", str(server), "--server-binary", str(binary)],
                              env={**os.environ, "SDKROOT": sdk}, stdout=log, stderr=log,
                              timeout=1000).returncode
    result = startup_metadata(evidence, code, assertion_subjects=assertion_subjects)
    emit(**result)
    return 0 if result["startup_pass"] else 1


def main():
    operation, work, *paths = sys.argv[1:]
    work = Path(work).resolve()
    need(platform.system() == "Darwin" and platform.machine() == "arm64" and
         os.environ.get("GITHUB_ACTIONS") == "true" and work.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve()))
    if operation == "fetch":
        fetch_ipa(work)
        return 0
    options = paths[2:]
    allowed = {"--assertion-subjects", "--chooser-token-detail"}
    need(operation == "launch" and len(paths) >= 2 and len(options) == len(set(options)) and set(options) <= allowed)
    source, server = (Path(path).resolve() for path in paths[:2])
    need(source != server and server.name == "stock-playcover-server" and
         server.is_relative_to(Path(os.environ["GITHUB_WORKSPACE"]).resolve()))
    return launch(source, server, work, assertion_subjects="--assertion-subjects" in options,
                  chooser_token_detail="--chooser-token-detail" in options)


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (KeyError, OSError, subprocess.SubprocessError, ValueError) as error:
        emit(step="preflight_or_launcher", status="failed", failure_class=type(error).__name__)
        raise SystemExit(2)
