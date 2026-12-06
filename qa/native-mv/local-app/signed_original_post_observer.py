"""Read native post-processing settings after the uninstrumented Stage capture."""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import tempfile
import threading
import time
from zipfile import ZipFile

from editor_transport_qa import ORIGINAL_WORKER, ensure
from install_mv_song_pack_qa import forwarded


AGENT = r"""
  rpc.exports.signedstagepost = function () {
    requireReady();
    return H.onMain(function () {
      var ctx = new Ctx("frame", {budget:{soft:250,hard:600}}), camera = "UnityEngine.Camera";
      var directors = readDirectors(ctx), core = liveCoreCameras(ctx)[0];
      return {clock:readClock(ctx,directors), directorDuration:directors.main && directors.main.item.duration,
        post:core ? postProcessValues(ctx,core.object) : null,
        cameras:cameraCensus(ctx).slice(0,8).map(function (row) {
          return {main:row.role === "main", enabled:g(ctx,"UnityEngine.Behaviour","get_enabled",row.object,bool),
            pixelWidth:g(ctx,camera,"get_pixelWidth",row.object), pixelHeight:g(ctx,camera,"get_pixelHeight",row.object),
            depth:g(ctx,camera,"get_depth",row.object), hdr:g(ctx,camera,"get_allowHDR",row.object,bool),
            targetTexture:g(ctx,camera,"get_targetTexture",row.object,function (t) { return textureInfo(ctx,t,"targetTexture"); })};
        })};
    });
  };
"""


def bounded(call, timeout=12):
    value, errors = [], []

    def run():
        try:
            value.append(call())
        except Exception as error:
            errors.append(error)

    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(timeout)
    if worker.is_alive():
        raise TimeoutError("Original readback callback timed out")
    if errors:
        raise errors[0]
    return value[0]


def main_thread_proof(device, worker, apk, toolkit):
    script = toolkit.read_bytes()
    ensure(sha256(script).hexdigest() == "81b9238cbd4c214e1f39d5d8f9c9296a816a64c9e8574acbc58e7526c9e7432f",
           "The pinned Unity main thread validator changed")
    stock = rb"com\.klab\.lovelive\.allstars(?:\.global)?"
    ensure(script.count(stock) == 1, "The native worker allowlist anchor changed")
    namespace = {}
    exec(script.replace(stock, re.escape(ORIGINAL_WORKER).encode("ascii")), namespace)
    with ZipFile(apk) as archive, tempfile.TemporaryDirectory() as temporary:
        lib = archive.extract("lib/arm64-v8a/libunity.so", temporary)
        notes = subprocess.check_output(["readelf", "-n", lib], timeout=10, text=True)
    build_ids = re.findall(r"Build ID: ([a-f0-9]{40})\b", notes)
    ensure(len(build_ids) == 1, "The exact signed libunity.so has no unique GNU build ID")
    stat_path = f"/proc/{worker}/stat"
    start_time = namespace["proc_stat_starttime"](device.run("shell", "cat", stat_path), worker)
    for attempt in range(2):
        raw = device.run("shell", "debuggerd", "-b", str(worker), timeout=15)
        try:
            found = namespace["select_unity_main_tid"](raw, expected_pid=worker, expected_package=ORIGINAL_WORKER,
                                                       expected_unity_build_id=build_ids[0])
            break
        except namespace["TidProofError"]:
            if attempt == 1:
                raise
    tid = found["main_tid"]
    comm = device.run("shell", "cat", f"/proc/{worker}/task/{tid}/comm").strip()
    ensure(comm == "UnityMain" and start_time == namespace["proc_stat_starttime"](device.run("shell", "cat", stat_path), worker),
           "The native worker identity changed during main thread validation")
    return {"pid": worker, "tid": tid, "comm": comm, "source": "native-debuggerd-engine-loop-and-proc-comm",
            "nativeBacktraceSha256": sha256(raw.encode()).hexdigest()}


def numeric_tree(value):
    if isinstance(value, dict):
        return {key: value if (key in {"flare", "donorEffects"} and isinstance(value, dict)) or (key == "source" and isinstance(value, str)
                and value in {"PostProcessingBehaviour.profile", "LiveCoreCameraPostProcess.profile"})
                or (key == "shader" and isinstance(value, str) and (value in ("AS/Member", "Hidden/InternalErrorShader")
                    or value in ("AS/MemberProp", "Elichika/Member/stage_9300001_0ee810d2111877bc_tone_balanced",
                                 "Elichika/MemberProp/9300001_0ee810d2111877bc_solid",
                                 "Elichika/MemberProp/9300001_0ee810d2111877bc_fur",
                                 "Elichika/MemberProp/9300001_0ee810d2111877bc_solid_lit",
                                 "Elichika/MemberProp/9300001_0ee810d2111877bc_fur_lit")
                    or re.fullmatch(r"Elichika/Member/stage_9300001_[0-9a-f]{16}_balanced", value)
                    or re.fullmatch(r"Elichika/Member/elichika_mv_suit_93000_1_[0-9a-f]{16}(?:_balanced)?", value)))
                or (key == "part" and value in ("Body", "Head"))
                or (key in ("materialAsset", "meshAsset") and isinstance(value, str)
                    and (re.fullmatch(r"ch0009_[0-9A-Za-z_]{1,55}", value)
                         or value in ("nicomic_mt", "nicomic_fur_mt")))
                or (key in ("rendererAsset", "textureAsset") and isinstance(value, str)
                    and re.fullmatch(r"[0-9A-Za-z_.() -]{1,60}", value))
                or (key == "propReadIssue" and isinstance(value, str)
                    and re.fullmatch(r"(?:Error: )?MVDUMP_[0-9A-Za-z_.: -]{1,140}", value))
                or (key == "name" and value in ("LeftUpLeg", "RightUpLeg"))
                else numeric_tree(value) for key, value in value.items()}
    if isinstance(value, list):
        return [numeric_tree(item) for item in value]
    return value if value is None or type(value) in (int, float, bool) else None


def start_observer_server(device, executable):
    command = "/data/local/tmp/elichika-original-readback"
    pid_file = command + ".pid"
    running = device.run("shell", "sh", "-c",
                         f"'if test -s {pid_file} && kill -0 $(cat {pid_file}) 2>/dev/null; then echo running; fi'",
                         timeout=8).strip()
    if running != "running":
        device.run("push", str(executable), command, timeout=20)
        device.run("shell", "chmod", "755", command)
        device.run("shell", "sh", "-c",
                   f"'nohup {command} -l 127.0.0.1:27042 >/dev/null 2>&1 </dev/null & echo $! > {pid_file}'",
                   timeout=8)
        time.sleep(.6)


@contextmanager
def observe(device, worker, apk, toolkit, executable, *, body=False, playing=False, held_face=False):
    import frida

    proof = main_thread_proof(device, worker, apk, toolkit)
    bundle = Path(__file__).resolve().parents[3] / "qa-mvdump" / "unity_ui.mvdump.bundle.js"
    raw = bundle.read_bytes()
    manifest = json.loads(bundle.with_suffix(".manifest.json").read_text())
    anchor = b"  globalThis.QA_MVDUMP_EXT ="
    ensure(sha256(raw).hexdigest() == manifest["sha256"] and raw.count(anchor) == 1,
           "The pinned read-only runtime observer changed")
    extension = AGENT.encode()
    if body:
        path = Path(__file__)
        extension = path.with_name("signed_stage_body_observer.js").read_bytes()
        marker = b"__STAGE_BODY_PATHS__"
        ensure(extension.count(marker) == 1, "BODY_JOINT_CONFIG_ANCHOR_CHANGED")
        joint_paths = json.loads(path.with_name("signed_stage_body_paths.json").read_bytes())
        extension = extension.replace(marker, json.dumps(joint_paths, separators=(",", ":")).encode())
    if held_face:
        path = Path(__file__)
        extension = path.with_name("signed_stage_actor_lighting.js").read_bytes() + b"\n"
        extension += path.with_name("signed_stage_gaze_observer.js").read_bytes() + b"\n"
        extension += path.with_name("signed_stage_held_face_observer.js").read_bytes()
    if playing:
        path = Path(__file__)
        extension = path.with_name("signed_stage_actor_lighting.js").read_bytes() + b"\n"
        extension += path.with_name("signed_stage_skirt_observer.js").read_bytes() + b"\n"
        extension += path.with_name("signed_stage_playing_observer.js").read_bytes()
    source = b"globalThis.QA_CACHED_BOOTSTRAP_ONLY=true;\n" + raw.replace(anchor, extension + b"\n" + anchor)
    start_observer_server(device, executable)
    with forwarded(device, 27042) as port:
        manager = frida.get_device_manager()
        remote = bounded(lambda: manager.add_remote_device(f"127.0.0.1:{port}"))
        session = bounded(lambda: remote.attach(worker))
        observer = session.create_script(source.decode())
        try:
            bounded(observer.load)
            observed = bounded(lambda: observer.exports_sync.enablecached(proof), timeout=16)
            ensure(observed.get("mainIdentityProof") == proof, "Unity did not confirm the independently observed thread")
            if held_face:
                methods = {"arm":observer.exports_sync.stageheldarm, "read":observer.exports_sync.stageheldread,
                           "fur-visibility":observer.exports_sync.stageheldfurvisibility,
                           "finish":observer.exports_sync.stageheldfinish}
                yield lambda operation, *args: numeric_tree(bounded(lambda: methods[operation](*args),timeout=16))
            elif playing:
                methods = {"arm": observer.exports_sync.stagecapturearm, "finish": observer.exports_sync.stagecapturefinish}
                yield lambda operation, *args: numeric_tree(bounded(lambda: methods[operation](*args)))
            elif body:
                methods = {"arm": observer.exports_sync.signedstagearmbody,
                           "progress": observer.exports_sync.signedstagebodyprogress,
                           "finish": observer.exports_sync.signedstagebodyfinish}

                def read_body(operation, *args):
                    return numeric_tree(bounded(lambda: methods[operation](*args)))

                yield read_body
            else:
                yield lambda: numeric_tree(bounded(observer.exports_sync.signedstagepost))
        finally:
            try:
                if held_face:
                    bounded(observer.exports_sync.stageheldfinish, timeout=5)
                elif playing:
                    bounded(observer.exports_sync.stagecapturefinish, timeout=5)
                elif body:
                    bounded(observer.exports_sync.signedstagebodyfinish, timeout=5)
                disposal = bounded(observer.exports_sync.dispose, timeout=5)
                if disposal.get("redirected") is True:
                    bounded(observer.unload, timeout=5)
                    bounded(session.detach, timeout=5)
            except Exception:
                # An unresolved posted delegate must remain loaded until the disposable guest exits.
                if body or playing or held_face:
                    raise
            if body or playing or held_face:
                ensure(disposal.get("redirected") is True, "BODY_OBSERVER_WORKER_RESTART_REQUIRED")
