"""Check ordinary → before-mod → ordinary playback on a disposable managed-slot APK."""

import re
import shlex

from editor_transport_qa import APP, ASSET, LIVE, STAGE, ensure, wait_for


CONTENT = re.compile(r"\bOriginal MV loaded content asset=(\d+) timelineKeyHex=([0-9a-f]+) stageScene=([A-Za-z0-9_-]+)\b")
PRIVATE_ROOT = "files/native-mv-preview-stock"
MANAGED_PACK = re.compile(r"mvstudio_[0-9a-f]{16}_[0-9a-f]{12}")
EXTERNAL_CACHE = f"/data/media/0/Android/data/{APP}/files/files"


def managed_pack_name(pack):
    name = pack.get("name", "")
    ensure(MANAGED_PACK.fullmatch(name) and re.fullmatch(r"[0-9a-f]{64}", pack.get("sha256", "")) and
           type(pack.get("bytes")) is int and 0 < pack["bytes"] <= 32 * 1024 * 1024,
           "Invalid managed timeline pack receipt")
    return name


def verify_installed_managed_pack(device, pack, *, require_cached=False):
    name = managed_pack_name(pack)
    path = f"files/static/{name}"
    expected = pack["sha256"]
    ensure(device.run("shell", "run-as", APP, "sha256sum", path, timeout=60).split() == [expected, path],
           "The ordinary installed managed timeline pack changed")
    if require_cached:
        relative = f"pkg{name[0]}/{name}"
        external = f"{EXTERNAL_CACHE}/{relative}"
        internal = f"files/files/{relative}"
        matches = (device.run("shell", "sha256sum", external, required=False).split() == [expected, external] or
                   device.run("shell", "run-as", APP, "sha256sum", internal, required=False).split() == [expected, internal])
        ensure(matches, "The managed worker did not populate the original Unity cache with the installed edited pack")


def installed_catalog_hashes(device, expected):
    names = sorted(expected)
    ensure({"masterdata.db", "asset_a_en.db"} <= set(names) and
           all(re.fullmatch(r"[a-z0-9_]+\.db|masterdata_a_en", name) for name in names), "Invalid fixture catalog receipt")
    paths = [f"files/assets/db/gl/{name}" for name in names]
    rows = device.run("shell", "run-as", APP, "sha256sum", *paths, timeout=60).splitlines()
    result = {}
    for row in rows:
        fields = row.split()
        ensure(len(fields) == 2 and fields[1] in paths and re.fullmatch(r"[0-9a-f]{64}", fields[0]),
               "The ordinary Android catalog checksum receipt was invalid")
        result[fields[1].split("/")[-1]] = fields[0]
    ensure(result.keys() == set(names), "The ordinary Android database inventory was incomplete")
    return result


def verify_before_mod(editor, device, pid, report, fixture, evidence, private_worker):
    ensure(fixture.get("selection") == {"region": "gl", "liveId": int(LIVE), "assetId": int(ASSET),
                                        "pickerStageId": int(STAGE)}, "The before-mod QA fixture is for a different selection")
    ensure(not device.run("reverse", "--list").strip(), "The before-mod QA must use the app-owned preview server")
    expected_hashes = fixture["canonicalCatalogSha256"]
    pack = fixture["managedPack"]
    baseline = installed_catalog_hashes(device, expected_hashes)
    ensure(all(digest == expected_hashes[name] for name, digest in baseline.items()),
           "The APK does not have the expected disposable managed-slot fixture catalogs")
    evidence["ordinaryCatalogSha256"] = baseline
    evidence["profiles"] = []

    def snapshot_count():
        script = f"""for generation in {PRIVATE_ROOT}/*; do
          if [ ! -d "$generation" ]; then continue; fi
          if [ -L "$generation" ]; then exit 1; fi
          if [ -s "$generation/gl/masterdata.db" ]; then ready=1; else ready=0; fi
          printf '%s %s\\n' "$ready" "$generation"
        done"""
        rows = device.run("shell", "-T", f"run-as {APP} sh -c {shlex.quote(script)}").splitlines()
        states = [re.fullmatch(rf"([01]) {PRIVATE_ROOT}/[0-9a-f]{{32}}", path) for path in rows]
        ensure(all(states), "The app produced an unexpected private stock snapshot layout")
        return len(states), sum(int(state[1]) for state in states)

    def project_profile():
        return editor.evaluate("""(() => {
            const source = window.MVStudio?.getState()?.project?.source;
            return source ? {
                region: source.region, platform: source.platform, liveId: Number(source.liveId),
                assetId: Number(source.assetId), pickerStageId: Number(source.pickerStageId),
                beforeMod: source.originalBeforeMod === true, revision: source.timelineOverride?.revision ?? 0,
            } : null;
        })()""", read_only=True)

    def draft_digest():
        return editor.evaluate("""(async () => {
            const {token, ...draft} = window.MVStudio.getState().project;
            const bytes = new TextEncoder().encode(window.MVStudioEditHistory.stable(draft));
            const digest = await crypto.subtle.digest('SHA-256', bytes);
            return Array.from(new Uint8Array(digest));
        })()""", read_only=True)

    def switch_profile():
        ensure(editor.visible("#mv-stock-view"), "The editor did not offer before-mod comparison")
        editor.evaluate("document.querySelector('#mv-stock-view').click()")

    def check_profile(label, before_mod, previous=None):
        evidence["stage"] = f"waiting-for-{label}-worker"
        expected = fixture["stock" if before_mod else "ordinary"]

        def native_ready():
            device.require_pid(pid)
            import_error = editor.evaluate("document.querySelector('#mv-status.mv-error')?.textContent ?? ''", read_only=True)
            ensure(not import_error, f"The editor could not load the {label} profile: {import_error}")
            state = editor.original_status()
            worker = device.renderer_pid(pid)
            if previous and (worker == previous["workerPid"] or state.get("session") == previous["session"]):
                return None
            ensure(state.get("phase") != "error", f"The original engine rejected the {label} profile")
            if state.get("phase") != "ready" or not state.get("session") or worker is None:
                return None
            return worker, state

        worker, ready = wait_for(f"the {label} original Unity worker", native_ready, 300, interval=1)
        device.require_same_apk_uid(pid, worker)
        ensure(editor.current_document() == editor.document_id, "Changing profiles replaced the editor document")
        ensure(all(device.original_engine(pid).values()), "Unity did not present the real original MV frame")
        profile = project_profile()
        ensure(profile == {"region": "gl", "platform": "android", "liveId": int(LIVE), "assetId": int(ASSET),
                           "pickerStageId": int(STAGE), "beforeMod": before_mod,
                           "revision": 0 if before_mod else fixture["managedRevision"]},
               f"The editor reported the wrong project provenance for {label}")
        output = device.native_mv_log(worker)
        witness = set(CONTENT.findall(output))
        ensure(witness == {(ASSET, expected["timelineKeyHex"], expected["stageScene"])},
               f"The original Unity timeline loader and stage did not match {label}: {sorted(witness)}")
        marker = "MV_EDITOR private preview stock catalog ready"
        ensure((marker in output) == before_mod, f"The worker selected the wrong catalog generation for {label}")
        expected_snapshots = int(before_mod)
        wait_for(f"{label} stock snapshot lifecycle", snapshot_count, 15,
                 lambda counts: counts == (expected_snapshots, expected_snapshots))
        ensure(installed_catalog_hashes(device, expected_hashes) == baseline,
               f"The ordinary installed Android catalogs changed during {label}")
        verify_installed_managed_pack(device, pack, require_cached=not before_mod)
        if previous:
            private_worker.running(f"before-mod-{label}", pid, worker, previous_worker=previous["workerPid"],
                                   require_stock_packs=before_mod)
        image = report.with_name(f"{report.stem}-before-mod-{label}.png")
        ensure(device.capture_preview(image, pid), f"Android did not capture the {label} comparison frame")
        row = {"profile": label, "workerPid": worker, "session": ready["session"], "source": profile,
               "timelineKeyHex": expected["timelineKeyHex"], "stageScene": expected["stageScene"], "capture": image.name,
               "privateSnapshotCount": expected_snapshots, "managedPackSha256": pack["sha256"]}
        evidence["profiles"].append(row)
        return row

    ordinary = check_profile("ordinary", False)
    saved_draft = draft_digest()
    switch_profile()
    original = check_profile("stock", True, ordinary)
    switch_profile()
    check_profile("returned", False, original)
    evidence["draftRestored"] = draft_digest() == saved_draft
    ensure(evidence["draftRestored"], "Returning from the original MV changed the saved editor project")
    evidence["stage"] = "ordinary-and-before-mod-unity-content-verified"
