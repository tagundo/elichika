#!/usr/bin/env python3
"""Compose one song's SIFAC stage for port_song P1: the generic per-stage compose of the stage registry.

usage: sifac_stage_compose.py --stage stNNN --modtools DIR --noesis-tools DIR [--registry R.json] [--data-root DIR]
           [--python PY] [--take-storage auto|unrolled|stored] [--engine-options JSON] [--keep-intermediates]
           BTLB SCORE TIMELINE ANIMATOR DURATION BSCAM START PALETTE_A PALETTE_B OUTDIR

The positional arguments are the port_song P1 contract (the song's stage BTLB, chart score, P7 Timeline, animator
bundle, duration in seconds, MV camera, the camera frame of song frame 0, the controller palette, the output
directory); the options are the registry entry's composeArgs (sifac_stage_registry.config_entry), which P1 puts in
front of them. PALETTE_A / PALETTE_B are member palette indices, or "none" when the palette rule has no value.

Everything comes from this checkout, its gitlinked ModTools (--modtools, checked against the gitlink) and the pinned
noesis tools (--noesis-tools, checked against sifac_port_tools.NOESIS_TOOLS_PIN); the stage inputs come from the stage
data root, each checked against the registry pin. The script re-runs itself under --python (default: this
interpreter) as `python -P -s -B` with PYTHONHASHSEED=0, OPENBLAS_NUM_THREADS=1, OPENBLAS_CORETYPE=Haswell,
SIFAC_TOOLS_DIR=<noesis tools> and PYTHONPATH=<server>:<checkout>:<ModTools>, the environment of the R18c compose.

Before anything else it reads the stage animation slot of TIMELINE by structure (stage_compose_slot.py's
set_stage_slot: the 12035 donor keeps its verified pins, a group template gets its own slot) and prints the slot as
one JSON line on stderr, which port_song P1 checks for group songs.

Phases (each recorded in OUTDIR/compose/report.json; a failing phase stops the run, exit status 1):
  inputs           every registry input against its pin; the tool trees against theirs
  load_native      the source stage (skinned multi-joint draws are read when the stage has them)
  cue_table        compile_cues on the song's BTLB with the stage's motion archive entries (ModTools' default engine
                   clip lookup) and the lane rules of the profile; P1 reads its events. A song whose compiled cues
                   read the gameplay controller palette (kind-1 cues with materialPalette selectorMode 1) is refused
                   when the palette rule gave no value. On a tree with the D02 static stage route (stage_static) a
                   song that gives the stage no stage command gets no event and the static ledger (cue_tracks), as
                   prepare_stage does there; an Aqours / Saint Snow stage (op 2xx unit commands) stops here with
                   NoStageCues unit_stage_commands until the unit stage command compiler is wired
  prepare_stage    sifac_0540_stage.prepare_stage with the profile (below), the song's camera near fade, the palette,
                   and the take storage rule
  install          stage_timeline_transforms.install on the P7 Timeline (node alpha on; the skin template is the
                   laser skin when the stage schedules source lasers)
  diffusion        sifac_stage_diffusion.apply_stage_overlay when the stage LGT enables diffusion (mix > 0): the four
                   camera passes authored in the stage's shared assets (the lineage form of the R4 overlay plus the
                   R6 shared carrier); skipped and recorded otherwise
  cube_lookup      when the registry names a probe material: read-only checks of the source cube lookup (the R18c
                   "R5 --cube-lookup source" checks): the stage is unchanged
  scene_identity, member_light_profile   as the R18c compose
Outputs: compose/report.json, compose/timeline.unity3d, compose/motion.json, layers/r6-stage.unity3d (the final
stage; the name is port_song P9's), layers/r6-stage.unity3d.json and bundles.sha256 (the standalone and installed
intermediates are hashed there; --keep-intermediates also writes them).

Profile "r18c": the prepare_stage flag set of Daring R18c on st011 (R18b + env programs), all generic source rules:
skip_empty_laser_rig, source_render_states, source_draw_order, byte_quantized_ramps, time_varying_takes,
l0_lane_ends, loop2="finish_cycle_hold", material_lane_ends, cull_rule="mesh_5e", bc7_reserved="zero",
uv_transform="mate", env_programs=<sh_custom.pac>; skinned_draws with the registry skin template when the stage has
multi-joint draws; node_near_fade on the song's camera (BSCAM) from START. Song values come only from the arguments:
nothing of Daring (its palette 6 6, camera, start frame 256, duration 97.5) is in the profile.

Take storage (--take-storage, default the registry's, "auto"): "unrolled" (the R18c form) or "stored"
(prepare_stage take_storage="stored": each time-varying take stored once and looped, the user decision for takes over
the motion budget). "auto" composes unrolled and, only when the stage clip would exceed the key budget
(stage_scene_motion.MAX_KEYS; prepare_stage refuses it with the node alpha curves), composes again stored. The report
records which form was used and why.

Engine options (--engine-options, default none = off): a JSON object passed through unchanged, for the engine rule work
that is not wired here: {"prepareStage": {keyword: value}, "compileCues": {keyword: value}}. "prepareStage" keywords go
to prepare_stage as extra keyword arguments; each must be a parameter of the installed prepare_stage and may not be
one the compose sets itself. "compileCues" keywords go to the cue_table phase's compile_cues, so the cue table P1
reads follows the same cue rules as prepare_stage. The switch goes in the registry stage entry as
compose.engineOptions (sifac_stage_registry.config_entry turns it into this option for every song on the stage), or
on one command line. With no engine options the calls are exactly the ones described above.
"""

import argparse
import inspect
import json
import os
from collections import Counter
from hashlib import sha256
from pathlib import Path
import shutil
import sys
import time
import traceback

SCHEMA = "sifac-stage-compose/1"
HERE = Path(__file__).resolve().parent
CHECKOUT = HERE.parents[2]
SLOT_RUNNER = "stage_compose_slot.py"  # port_song.require_slot_compose looks for this name in the compose script
CHILD_ENV = {"PYTHONHASHSEED": "0", "OPENBLAS_NUM_THREADS": "1", "OPENBLAS_CORETYPE": "Haswell"}
PASSED_ENV = ("PATH", "HOME", "TMPDIR", "LANG", "LC_ALL")
NO_PALETTE = "none"
TAKE_STORAGE = ("auto", "unrolled", "stored")
PROFILES = {
    "r18c": {"skip_empty_laser_rig": True, "source_render_states": True, "source_draw_order": True,
             "byte_quantized_ramps": True, "time_varying_takes": True, "l0_lane_ends": True,
             "loop2": "finish_cycle_hold", "material_lane_ends": True, "cull_rule": "mesh_5e", "bc7_reserved": "zero",
             "uv_transform": "mate"},
}
# Keywords the compose itself passes to prepare_stage; engine options may not override them.
COMPOSE_KEYWORDS = frozenset({"standalone_output", "stage_pac", "stage_timeline_path", "score_path", "duration",
                              "controller_palette", "env_programs", "skinned_draws", "skin_template", "node_near_fade",
                              "take_storage", *PROFILES["r18c"]})
BUDGET_REFUSAL = "The stage clip would hold "  # prepare_stage's node alpha key budget refusal
OUTPUT_FILES = ("compose/timeline.unity3d", "compose/motion.json", "layers/r6-stage.unity3d")


class ComposeError(ValueError):
    pass


def require(condition, message):
    if not condition:
        raise ComposeError(message)


def digest(path):
    value = sha256()
    with open(path, "rb") as stream:
        for block in iter(lambda: stream.read(1 << 20), b""):
            value.update(block)
    return value.hexdigest()


def palette_value(text):
    return NO_PALETTE if text.casefold() == NO_PALETTE else int(text)


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--stage", required=True, help="stage registry id, e.g. st011")
    p.add_argument("--registry", type=Path, help="stage registry (default: the committed sifac_stage_registry.json)")
    p.add_argument("--data-root", type=Path, help="stage data root (default: $SIFAC_STAGE_DATA_ROOT)")
    p.add_argument("--modtools", type=Path, required=True, help="ModTools tree at this checkout's gitlink")
    p.add_argument("--noesis-tools", type=Path, required=True, help="tools/ of the pinned noesis checkout")
    p.add_argument("--python", help="interpreter of the compose (default: this one)")
    p.add_argument("--take-storage", choices=TAKE_STORAGE, help="default: the registry entry's (auto)")
    p.add_argument("--engine-options", help="JSON {prepareStage: {...}, compileCues: {...}} (default: none)")
    p.add_argument("--keep-intermediates", action="store_true", help="also write the standalone and installed stage")
    p.add_argument("--child", action="store_true", help=argparse.SUPPRESS)
    for name in ("btlb", "score", "timeline", "animator"):
        p.add_argument(name, type=Path)
    p.add_argument("duration", type=float)
    p.add_argument("bscam", type=Path)
    p.add_argument("start", type=int)
    p.add_argument("palette_a", type=palette_value)
    p.add_argument("palette_b", type=palette_value)
    p.add_argument("outdir", type=Path)
    return p


def engine_options(text):
    """The --engine-options document: {} (off) or {"prepareStage": {...}, "compileCues": {...}}."""
    if text is None:
        return {}
    value = json.loads(text)
    require(isinstance(value, dict) and set(value) <= {"prepareStage", "compileCues"}
            and all(isinstance(item, dict) for item in value.values()),
            "--engine-options must be a JSON object with prepareStage and/or compileCues objects")
    return {key: item for key, item in value.items() if item}


def engine_keywords(options, function, reserved=COMPOSE_KEYWORDS):
    """The engine keywords for `function`, refused when it lacks one or when the compose sets it itself."""
    parameters = inspect.signature(function).parameters
    unknown = sorted(set(options) - set(parameters))
    require(not unknown, f"engine options {unknown} are not parameters of {function.__module__}.{function.__name__}")
    taken = sorted(set(options) & set(reserved))
    require(not taken, f"engine options {taken} are compose options; they cannot be overridden")
    return dict(options)


def child_command(argv, python, modtools, noesis_tools, environ=None):
    """(argv, env) of the deterministic child run of this script."""
    environ = os.environ if environ is None else environ
    env = {key: environ[key] for key in PASSED_ENV if key in environ}
    env.update(CHILD_ENV, SIFAC_TOOLS_DIR=str(Path(noesis_tools).resolve()),
               PYTHONPATH=os.pathsep.join(map(str, (HERE, CHECKOUT, Path(modtools).resolve()))))
    return [str(python), "-P", "-s", "-B", str(Path(__file__).resolve()), "--child", *argv], env


def controller_palette_reads(tracks):
    """{cue id: name} of the compiled cue events that read the gameplay controller palette (kind-1 cues whose
    materialPalette selectorMode is 1, with a duration)."""
    found = {}
    for lane in tracks:
        for event in lane["events"]:
            cue = event.get("stageSourceCue") or {}
            mode = cue.get("materialPalette") or {}
            if event["duration"] > 0 and cue.get("kind") == 1 and mode.get("selectorMode") == 1:
                found[cue["id"]] = cue.get("name")
    return dict(sorted(found.items()))


def cue_tracks(stage_timeline, cues, options, lanes):
    """(tracks, static stage ledger or None) of the cue_table phase, compiled as prepare_stage compiles them.

    On a tree with the D02 static stage route (stage_static.stage_cue_tracks, the stage-rule work) a song whose
    timeline gives the stage no stage command gets no track and the static ledger, as prepare_stage does there; the
    lane rules apply only to a stage with cues. Without that module (this lineage) compile_cues raises NoStageCues
    for such a song, as prepare_stage does."""
    try:
        from stage_static import stage_cue_tracks
    except ImportError:
        from webtools.core.sifac_stage_program import compile_cues

        return compile_cues(stage_timeline, cues, **options, **lanes), None
    tracks, static = stage_cue_tracks(stage_timeline, cues, **options)
    if static is None and lanes:
        from webtools.core.sifac_stage_program import compile_cues

        tracks = compile_cues(stage_timeline, cues, **options, **lanes)
    return tracks, static


def over_budget(motion):
    """The clip key count of a motion document when it is at or over stage_scene_motion.MAX_KEYS, else None."""
    from stage_node_fade import total_keys

    budget = total_keys(motion)
    return budget if budget["total"] >= budget["maxKeys"] else None


def prepare_with_storage(prepare, storage):
    """Run prepare(take_storage) by the take storage rule; returns (result, receipt)."""
    if storage != "auto":
        return prepare(storage), {"rule": storage, "used": storage}
    try:
        result = prepare("unrolled")
    except ValueError as error:
        if not str(error).startswith(BUDGET_REFUSAL):
            raise
        reason = {"refused": str(error)}
    else:
        budget = over_budget(result[1])
        if budget is None:
            return result, {"rule": "auto", "used": "unrolled"}
        reason = {"keyBudget": budget}
        del result
    return prepare("stored"), {"rule": "auto", "used": "stored", "unrolled": reason}


def read_stage_lgt(pac, expected_sha256):
    """The decompressed light_data.lgt of a SIFAC stage PAC, or None (as read_member_light_profile reads it)."""
    from webtools.core import sifac_stage_source as source

    raw, _ = source._read_pac(pac, expected_sha256)
    native, *_ = source.decoder_modules()
    controls = source._arc(raw, native).get("data.pac")
    lights = None if controls is None else source._arc(controls, native).get("light_data.lgt")
    if lights is not None and lights.startswith(b"cmp\0"):
        lights = source._decompress(lights, native)
    return lights


def check_source_cube_lookup(stage, probe_material, source_cube):
    """Read-only checks of the source cube lookup on a composed stage (the R18c R5 --cube-lookup source layer, D1c refl
    section 6): the source samples tEnvMap at world (Rx, Ry, -Rz) and the port world is diag(1, 1, -1) * source world,
    so texture(_Cube, stageReflection) is already the source lookup. Checks one verified StageEmission shader whose
    GLES cube programs hold the unswizzled source sample, the probe material on the source cube, and every two-sided
    StageEmission copy carrying the same programs with its cube users on those cubes."""
    import UnityPy
    import sifac_cube_orientation as orientation

    two_sided_name = "Elichika/StageEmissionTwoSided"
    env = UnityPy.load(stage)
    shader, tree = orientation._shader(env)
    users = orientation._cube_users(shader, probe_material=probe_material, source_cube=source_cube)
    _, programs = orientation._rewrite_blob(orientation._unpack(tree))  # raises unless only the source sample
    copies = [obj for obj in env.objects if obj.type.name == "Shader" and obj.peek_name() == two_sided_name]
    two_sided = []
    for copy in copies:
        copy_tree = copy.read_typetree(check_read=True)
        require(bytes(copy_tree["compressedBlob"]) == bytes(tree["compressedBlob"])
                and copy_tree["decompressedLengths"] == tree["decompressedLengths"],
                "The two-sided StageEmission copy does not carry the StageEmission programs.")
        for obj in copy.assets_file.objects.values():
            if obj.type.name != "Material":
                continue
            material = obj.read_typetree(check_read=True)
            if material["m_Shader"] != {"m_FileID": 0, "m_PathID": copy.path_id}:
                continue
            blend = dict(material["m_SavedProperties"]["m_Colors"]).get("_BlendColor", {})
            if not any(blend.get(lane, 0.0) > 0.0 for lane in "rgb"):
                continue
            ref = dict(material["m_SavedProperties"]["m_TexEnvs"]).get("_Cube", {}).get("m_Texture", {})
            cube = copy.assets_file.objects.get(ref.get("m_PathID"))
            require(ref.get("m_FileID") == 0 and cube is not None and cube.type.name == "Cubemap"
                    and cube.peek_name() == source_cube
                    and orientation._KEYWORDS.issubset(material["m_ShaderKeywords"].split()),
                    "A two-sided cube-enabled material uses an unverified SIFAC source binding.")
            two_sided.append({"shaderPathId": copy.path_id, "material": material["m_Name"],
                              "materialPathId": obj.path_id, "cubePathId": cube.path_id})
    require({row["cubePathId"] for row in two_sided} <= {cube for _, _, cube in users},
            "A two-sided cube user samples another cube.")
    return {"cubeLookup": "source", "shader": orientation._SHADER, "shaderPathId": shader.path_id,
            "sourceSampleGlesPrograms": programs, "sourceSample": orientation._SOURCE_SAMPLE.decode(),
            "texture": source_cube, "probeMaterial": probe_material,
            "cubeUsers": [{"material": name, "materialPathId": pid, "cubePathId": cid} for name, pid, cid in users],
            "twoSidedCubeUsers": sorted(two_sided, key=lambda row: (row["shaderPathId"], row["materialPathId"])),
            "twoSidedShaders": sorted(copy.path_id for copy in copies), "stageSha256": sha256(stage).hexdigest()}


def _stringify(options):
    return {key: (str(value) if isinstance(value, Path) else
                  {k: (str(v) if isinstance(v, Path) else v) for k, v in value.items()} if isinstance(value, dict)
                  else list(value) if isinstance(value, tuple) else value)
            for key, value in sorted(options.items())}


def compose(args):
    """The child run: every phase, the outputs and report.json. Returns the report."""
    import sifac_port_tools
    import sifac_stage_registry as registry_module
    import stage_compose_slot

    slot = stage_compose_slot.set_stage_slot(args.timeline.read_bytes())
    print(json.dumps(slot), file=sys.stderr, flush=True)

    out = args.outdir
    (out / "compose").mkdir(parents=True)
    (out / "layers").mkdir()
    registry_path = (args.registry or registry_module.REGISTRY).resolve()
    report = {"schema": SCHEMA, "stage": args.stage, "complete": False, "phases": [],
              "registry": {"path": str(registry_path), "sha256": digest(registry_path)}, "stageSlot": slot}

    def phase(name, function):
        started = time.monotonic()
        row = {"phase": name}
        report["phases"].append(row)
        try:
            result = function()
            row.update(ok=True, seconds=round(time.monotonic() - started, 1))
            return result
        except Exception as error:  # noqa: BLE001 - record and stop
            row.update(ok=False, seconds=round(time.monotonic() - started, 1),
                       error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-4000:])
            raise

    try:
        def inputs():
            registry = registry_module.load(registry_path)
            entry = registry_module.stage(registry, args.stage)
            root = (args.data_root.resolve() if args.data_root is not None else registry_module.data_root())
            files = {role: registry_module.resolve_file(root, registry["files"][role], role)
                     for role in registry_module.FILE_ROLES}
            files["stagePac"] = registry_module.resolve_file(root, entry["pac"], f"{args.stage} stage PAC")
            tools = sifac_port_tools.resolve({"modtools": str(args.modtools), "noesisTools": str(args.noesis_tools)})
            import UnityPy
            import numpy

            report["toolchain"] = {"pins": tools["pins"], "python": sys.version.split()[0],
                                   "UnityPy": UnityPy.__version__, "numpy": numpy.__version__}
            report["inputs"] = {"dataRoot": str(root),
                                **{role: {"path": str(path), "sha256": (entry["pac"] if role == "stagePac" else
                                                                        registry["files"][role])["sha256"]}
                                   for role, path in files.items()},
                                **{name: {"path": str(getattr(args, name)), "sha256": digest(getattr(args, name))}
                                   for name in ("btlb", "score", "timeline", "animator", "bscam")}}
            return entry, root, files
        entry, root, files = phase("inputs", inputs)
        compose_entry = entry["compose"]
        profile = dict(PROFILES[compose_entry["profile"]])
        storage = args.take_storage or compose_entry.get("takeStorage", "auto")
        engine = engine_options(args.engine_options)
        palette = (args.palette_a, args.palette_b)
        require((NO_PALETTE in palette) == (palette == (NO_PALETTE, NO_PALETTE)),
                "Give both palette indices or none for both.")
        report.update(duration=args.duration, cameraStartFrame=args.start, profile=compose_entry["profile"],
                      engineOptions=engine)

        from webtools.core import sifac_stage_program, sifac_stage_source
        from sifac_0540_stage import _take_lengths, prepare_stage

        pac = files["stagePac"]
        pac_sha = entry["pac"]["sha256"]

        def load():
            stage = sifac_stage_source.load_native(pac, expected_sha256=pac_sha, skinned_draws=True,
                                                   bc7_reserved=profile["bc7_reserved"])
            cues = stage["sourceCues"]
            summary = {"hierarchyNodes": len(stage["hierarchy"]["nodes"]),
                       "motionTakes": sorted(take.name for take in stage["motionTakes"]),
                       "materialTakes": sorted(take["name"] for take in stage["materialTakes"]),
                       "sourceCues": len(cues),
                       "sourceCueKinds": dict(Counter(str(cue.get("kind")) for cue in cues)),
                       "spotlightRotations": sorted(stage.get("sourceSpotlightRotations", {})),
                       "skinnedDraws": len(stage.get("skinnedDraws") or ())}
            return stage, summary
        stage, report["sourceStage"] = phase("load_native", load)
        skinned = report["sourceStage"]["skinnedDraws"] > 0

        def cue_table():
            lead, tempos = sifac_stage_program.score_clock(args.score)
            names = ({take.name for take in stage["motionTakes"]} | {take["name"] for take in stage["materialTakes"]})
            lanes = {}  # the lane rules prepare_stage compiles its take (and, with material lane ends, material) cues with
            if profile["l0_lane_ends"] or profile["loop2"] != "lane":
                lanes = {"take_lengths": _take_lengths(stage),
                         **({"loop0": "clip_end"} if profile["l0_lane_ends"] else {}),
                         **({"loop2": profile["loop2"]} if profile["loop2"] != "lane" else {})}
            extra = engine_keywords(engine.get("compileCues", {}), sifac_stage_program.compile_cues,
                                    reserved={"audio_lead", "tempos", "source_id", "duration", "take_names",
                                              "motion_entries", "take_lengths", "loop0", "loop2"})
            entries = sifac_stage_source.read_motion_entries(pac, expected_sha256=pac_sha)
            options = {"audio_lead": lead, "tempos": tempos, "source_id": "sifac-stage", "duration": args.duration,
                       "take_names": names, "motion_entries": entries, **extra}
            tracks, static = cue_tracks(args.btlb.read_bytes(), stage["sourceCues"], options, lanes)
            rows = []
            for lane in tracks:
                for event in lane["events"]:
                    values, cue = event["values"], event.get("stageSourceCue") or {}
                    rows.append({"lane": lane.get("label"), "start": round(event["start"], 4),
                                 "duration": round(event["duration"], 4),
                                 **{k: values.get(k) for k in ("animationTake", "sourceCueKind", "gimmickGroup",
                                                               "repeat", "clipIn", "laneEnd") if k in values},
                                 **{("cue." + k): cue.get(k) for k in ("id", "kind", "loopMode", "attachment", "name")
                                    if k in cue}})
            reads = controller_palette_reads(tracks)
            require(not reads or NO_PALETTE not in palette,
                    f"cues {sorted(reads)} read the gameplay controller palette, and the palette rule gives this song "
                    "no value (no centre member)")
            return {"audioLead": lead, "laneOptions": sorted(lanes), "lanes": [lane.get("label") for lane in tracks],
                    "events": rows, "controllerPaletteReads": reads, **({"staticStage": static} if static else {})}
        report["cues"] = phase("cue_table", cue_table)
        del stage

        scratch = out / "compose" / "standalone"
        options = {**profile, "env_programs": files["envPrograms"],
                   **({"skinned_draws": True, "skin_template": files["skinTemplate"]} if skinned else {}),
                   "node_near_fade": {"camera": args.bscam, "cameraStartFrame": args.start}}
        extra = engine_keywords(engine.get("prepareStage", {}), prepare_stage)
        report["controllerPalette"] = {"argument": list(palette),
                                       "used": [0, 0] if NO_PALETTE in palette else list(palette),
                                       **({"note": "no value: the cue table showed no cue that reads it"}
                                          if NO_PALETTE in palette else {})}
        report["prepareStageOptions"] = _stringify({**options, **extra,
                                                    "controller_palette": report["controllerPalette"]["used"]})

        def prepare(storage_form):
            if scratch.exists():
                shutil.rmtree(scratch)
            return prepare_stage(
                root, files["stockStage"], files["stockStageShader"], files["stockStageCube"],
                files["stockLaserShader"], standalone_output=scratch, stage_pac=pac, stage_timeline_path=args.btlb,
                score_path=args.score, duration=args.duration,
                controller_palette=tuple(report["controllerPalette"]["used"]),
                **options, **({"take_storage": storage_form} if storage_form != "unrolled" else {}), **extra)
        (editor_scene, motion, receipt), report["takeStorage"] = phase(
            "prepare_stage", lambda: prepare_with_storage(prepare, storage))
        report["editorStage"] = {"bytes": len(editor_scene), "sha256": sha256(editor_scene).hexdigest()}
        del editor_scene
        report["prepareStage"] = receipt
        laser = motion.get("laserMotion")
        emitters = [] if laser is None else laser.get("emitters") or []
        motion_text = json.dumps(motion, separators=(",", ":"))
        report["motion"] = {"curves": len(motion["curves"]), "materialCurves": len(motion["materialCurves"]),
                            "laserMotion": laser is not None,
                            "laserEmitters": [{k: row[k] for k in ("name", "path", "preset") if k in row}
                                              for row in emitters],
                            "transformKeys": sum(len(curve["keys"]) for curve in motion["curves"]),
                            "materialKeys": sum(len(curve["keys"]) for curve in motion["materialCurves"]),
                            **({"nodeAlphaCurves": len(motion["nodeAlphaCurves"]),
                                "nodeAlphaKeys": sum(len(curve["keys"]) for curve in motion["nodeAlphaCurves"])}
                               if "nodeAlphaCurves" in motion else {}),
                            **({"storedTakes": True} if "storedTakes" in motion else {}),
                            "curveTargets": dict(Counter(curve["path"].rsplit("/", 1)[-1] + ":" +
                                                         curve["property"].split(".")[0]
                                                         for curve in motion["curves"])),
                            "sha256": sha256(motion_text.encode()).hexdigest()}
        (out / "compose/motion.json").write_text(motion_text + "\n")
        del motion_text
        materials = json.loads((scratch / "material-targets.json").read_text())
        report["materialTargets"] = materials
        standalone = (scratch / "stage.unity3d").read_bytes()
        report["standaloneStage"] = {"bytes": len(standalone), "sha256": sha256(standalone).hexdigest()}

        def bind():
            from stage_timeline_transforms import install

            skin = files["skinTemplate"].read_bytes() if emitters else None
            return install(standalone, args.timeline.read_bytes(), args.animator.read_bytes(), motion,
                           material_targets=materials, laser_skin_template=skin, node_alpha=True)
        stage_bytes, timeline, bindings = phase("install", bind)
        report["bindings"] = bindings
        del motion
        installed = {"bytes": len(stage_bytes), "sha256": sha256(stage_bytes).hexdigest()}

        def diffusion():
            from sifac_stage_diffusion import apply_stage_overlay, read_diffusion
            from webtools.core.sifac_stage_lighting import parse_stage_light_data

            lgt = read_stage_lgt(pac, pac_sha)
            if lgt is None or "diffusionData" not in parse_stage_light_data(lgt)["sections"]:
                return stage_bytes, {"applied": False, "reason": "the stage LGT has no diffusion record"}
            source = read_diffusion(lgt)
            if not source["mix"] > 0:
                return stage_bytes, {"applied": False, "reason": "the stage LGT diffusion mix is 0", **source}
            data, overlay = apply_stage_overlay(stage_bytes, files["stockLaserShader"].read_bytes(), lgt)
            return data, {"applied": True, "rule": "sifac_stage_diffusion.apply_stage_overlay (sharedAssets passes)",
                          **overlay}
        final, report["diffusion"] = phase("diffusion", diffusion)
        if args.keep_intermediates:
            (out / "compose/stage.unity3d").write_bytes(stage_bytes)
        del stage_bytes
        cube = compose_entry.get("cubeLookup")
        report["cubeLookup"] = (phase("cube_lookup", lambda: check_source_cube_lookup(
            final, cube["probeMaterial"], cube["sourceCube"])) if cube is not None else
            {"checked": False, "reason": "the registry names no cube probe material for this stage"})

        def identity():
            from stage_scene_fixture import scene_identity

            return scene_identity(final)
        scene, bundle, abi, dependencies, externals = phase("scene_identity", identity)
        report["scene"] = {"scene": scene, "bundle": bundle, "unityAbi": abi, "dependencyNames": sorted(dependencies),
                           "externals": sorted(externals)}

        def light_profile():
            from sifac_member_light_source import read_member_light_profile

            return read_member_light_profile(pac, expected_sha256=pac_sha)
        report["sourcePerformerLighting"] = phase("member_light_profile", light_profile)
        (out / "compose/timeline.unity3d").write_bytes(timeline)
        (out / "layers/r6-stage.unity3d").write_bytes(final)
        report["outputs"] = {"standalone.unity3d": report["standaloneStage"], "stage.unity3d": installed,
                             "timeline.unity3d": {"bytes": len(timeline), "sha256": sha256(timeline).hexdigest()},
                             "r6-stage.unity3d": {"bytes": len(final), "sha256": sha256(final).hexdigest()}}
        (out / "layers/r6-stage.unity3d.json").write_text(json.dumps(
            {"input": installed, "output": report["outputs"]["r6-stage.unity3d"], "diffusion": report["diffusion"],
             "cubeLookup": report["cubeLookup"]}, indent=1, default=str) + "\n")
        lines = [f"{report['standaloneStage']['sha256']}  compose/standalone.unity3d",
                 f"{installed['sha256']}  compose/stage.unity3d"]
        if args.keep_intermediates:
            (out / "compose/standalone.unity3d").write_bytes(standalone)
        lines += [f"{digest(out / name)}  {name}" for name in OUTPUT_FILES]
        (out / "bundles.sha256").write_text("\n".join(lines) + "\n")
        (scratch / "stage.unity3d").unlink()
        report["complete"] = True
    except Exception as error:  # noqa: BLE001 - recorded in its phase, or here when it is outside one
        report["complete"] = False
        if all(row.get("ok", True) for row in report["phases"]):
            report.update(error=f"{type(error).__name__}: {error}", traceback=traceback.format_exc()[-4000:])
    finally:
        (out / "compose/report.json").write_text(json.dumps(report, ensure_ascii=False, indent=1, default=str) + "\n")
    print(json.dumps({"complete": report["complete"],
                      "phases": [{k: v for k, v in row.items() if k != "traceback"} for row in report["phases"]],
                      **({"error": report["error"]} if "error" in report else {})}, indent=1), flush=True)
    return report


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    args = parser().parse_args(argv)
    if args.child:
        return 0 if compose(args)["complete"] else 1
    require(not args.outdir.exists(), f"refusing: {args.outdir} exists")
    python = shutil.which(args.python) if args.python else sys.executable
    require(python, f"no interpreter {args.python!r}")
    command, env = child_command(argv, python, args.modtools, args.noesis_tools)
    sys.stdout.flush()
    sys.stderr.flush()
    os.execve(command[0], command, env)


if __name__ == "__main__":
    sys.exit(main())
