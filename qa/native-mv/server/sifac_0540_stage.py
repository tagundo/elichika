"""Prepare a compatible SIFAC stage with its original lighting, materials and laser cues."""

import argparse
from hashlib import sha256
import json
import math
from pathlib import Path

import UnityPy

from plan_sifac_stage_effects import describe_effects
from stage_cracker_asset import cracker_cues, prepare_cracker_stage, read_cracker_atlas, read_cracker_effect
from stage_laser_scene import add_laser_meshes
from stage_scene_fixture import require
from stage_scene_hierarchy import replace_sifac_stage
from stage_shaft_scene import add_shaft_meshes, shaft_alpha_curves
from stage_spotlight_asset import plan_spotlight_assets
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


DURATION = 5_313_601 / 48_000


def _template(path, type_, name=None):
    objects = [obj for obj in UnityPy.load(path.read_bytes()).objects if obj.type.name == type_
               and (name is None or obj.read().m_ParsedForm.m_Name == name)]
    if len(objects) != 1:
        raise ValueError("The original Android stage template has an unexpected asset layout.")
    return objects[0]


def write_standalone_stage(output, stock, stage, materials, source_receipt, options, *, shafts=None, spotlight_surface=None):
    from stage_timeline_materials import GEOMETRY_COUNTS, MATERIAL_TARGETS_SCHEMA, split_material_renderers

    hierarchy, targets = split_material_renderers(stage["hierarchy"], {row["material"] for row in materials})
    data, receipt = replace_sifac_stage(stock, {**stage, "hierarchy": hierarchy}, shafts=shafts,
                                       spotlight_surface=spotlight_surface, **options)
    geometry = {key: receipt[key] for key in GEOMETRY_COUNTS}
    require(geometry == {key: source_receipt[key] for key in GEOMETRY_COUNTS},
            "Splitting the standalone material renderers changed the source geometry inventory.")
    descriptor = {"schema": MATERIAL_TARGETS_SCHEMA, "stageSha256": sha256(data).hexdigest(),
                  "geometry": geometry, "targets": targets}
    if shafts is not None:
        from stage_timeline_shafts import shaft_targets

        descriptor["shaftWindows"] = shaft_targets(shafts)
    output.mkdir(mode=0o700)
    (output / "stage.unity3d").write_bytes(data)
    (output / "material-targets.json").write_text(json.dumps(descriptor, separators=(",", ":")), encoding="utf-8")
    return receipt.get("crackerClock"), receipt.get("spotlightSurface")


def prepare_stage(source_dir, stock_stage, stage_shader, stock_cube, laser_shader, *, standalone_output=None,
                  include_spotlight_shafts=False, standalone_spotlight_shafts=False, include_cracker_particles=False,
                  include_spotlight_surface=False, cracker_seed=540,
                  stage_pac=None, stage_timeline_path=None, score_path=None, duration=DURATION,
                  controller_palette=(9, 9)):
    require(not standalone_spotlight_shafts or standalone_output is not None,
            "Standalone shafts need a separate standalone stage output.")
    require(not include_spotlight_surface or standalone_spotlight_shafts,
            "Moving stage spotlights need the standalone source shafts.")
    require(math.isfinite(duration) and 0 < duration <= 3600, "Choose the source soundtrack's measured duration.")
    pac = stage_pac or source_dir / "stage/st001.pac"
    stage = sifac_stage_source.load_native(pac)
    stage_timeline = (stage_timeline_path or source_dir / "scene_stage_0540_00.btlb").read_bytes()
    lead, tempos = sifac_stage_program.score_clock(score_path or source_dir / "score.pac")
    codecs = sifac_stage_source.decoder_modules()
    native = codecs[0]
    packed, _ = sifac_stage_source._read_pac(pac, stage["sha256"])
    controls = sifac_stage_source._arc(sifac_stage_source._arc(packed, native)["data.pac"], native)
    character_params = (source_dir / "common/character_params.bin").read_bytes()
    palette = sifac_stage_emission.parse_image_color_palette(character_params)
    tracks = sifac_stage_program.compile_cues(
        stage_timeline, stage["sourceCues"], audio_lead=lead, tempos=tempos, source_id="sifac-stage",
        duration=duration, take_names={take.name for take in stage["motionTakes"]} |
        {take["name"] for take in stage["materialTakes"]})
    surface = sifac_stage_emission.compile_program(stage["sourceMaterialEmission"], stage["materialTakes"], tracks,
                                                  palette=palette, controller_palette=list(controller_palette), scene_mode=0)
    ordinary_stage = {**stage, "sourceSpotlightRotations": {}}
    transforms = sifac_native_stage.build_motion_curves(stage if include_spotlight_shafts else ordinary_stage,
                                                       tracks, duration)
    materials = sifac_stage_material_motion.compile_native_material_curves(surface, duration=duration)
    lasers = sifac_native_laser.compile_schedule(stage_timeline, controls["gimmick_data.gmk"], controls["laser_data.lsb"],
                                                 stage["hierarchy"], audio_lead=lead, tempos=tempos, duration=duration)
    texture = sifac_native_laser.decode_texture((source_dir / "common/laserbeam1.btx").read_bytes())
    stage, lasers = add_laser_meshes(stage, lasers, texture)
    stock = stock_stage.read_bytes()
    options = {"source_lighting": True, "emission_shader": _template(stage_shader, "Shader", "AS/Stage"),
               "cube_template": _template(stock_cube, "Cubemap"),
               "laser_shader": _template(laser_shader, "Shader", "AS/General/Transparent")}
    effect_dir = source_dir / "effect"
    scheduled_crackers = cracker_cues(tracks)
    effect = read_cracker_effect(effect_dir) if scheduled_crackers or include_cracker_particles else None
    require(not include_cracker_particles or effect is not None, "Supply the original source effect 005.")
    cracker = None
    if effect is not None:
        stage, cracker = prepare_cracker_stage(
            stage, scheduled_crackers, effect, lambda name: read_cracker_atlas(effect_dir, name), duration,
            seed=cracker_seed, character_params=character_params)
        options["cracker"] = {**cracker, "existingCurves": transforms, "duration": duration}
    shaft_stage, shaft_inputs, spotlights = stage, None, None
    if include_spotlight_shafts or standalone_spotlight_shafts:
        spotlights = plan_spotlight_assets(stage, tracks, duration)
        require(not spotlights["issues"], "Unsupported authored spotlights: " + ", ".join(
            f"{row['effect']}: {row['reason']}" for row in spotlights["issues"]))
        require(spotlights["windows"], "The source song has no resolved spotlight activation.")
        shaft_stage, shaft_inputs = add_shaft_meshes(stage, spotlights["windows"])
    editor_stage, shafts = (shaft_stage, shaft_inputs) if include_spotlight_shafts else (stage, None)
    data, receipt = replace_sifac_stage(stock, editor_stage, shafts=shafts, **options)
    cracker_clock = receipt.pop("crackerClock", None)
    if standalone_output is not None:
        standalone_transforms = transforms if include_spotlight_shafts == standalone_spotlight_shafts else (
            sifac_native_stage.build_motion_curves(stage if standalone_spotlight_shafts else ordinary_stage,
                                                  tracks, duration))
        standalone_stage, standalone_shafts = (shaft_stage, shaft_inputs) if standalone_spotlight_shafts else (stage, None)
        standalone_materials, spotlight_surface = materials, None
        if include_spotlight_surface:
            from stage_spotlight_surface import prepare_spotlight_surface, spotlight_clock_curves

            receivers = [item["name"] for item in standalone_stage["hierarchy"]["materials"]
                         if len(uniforms := stage["sourceMaterialEmission"].get(item["name"], {}).get("gEmissionByShader", ())) == 1
                         and uniforms[0]["shader"].startswith("ll3model-")]
            require(receivers, "The source has no stage materials that receive moving spotlights.")
            spotlight_surface = prepare_spotlight_surface(standalone_stage["hierarchy"]["nodes"], standalone_transforms,
                                                          standalone_shafts, duration)
            standalone_materials = [*materials, *spotlight_clock_curves(receivers, duration)]
        standalone_geometry = receipt
        if include_spotlight_shafts != standalone_spotlight_shafts:
            count = len(shaft_inputs["emitters"]) * (1 if standalone_spotlight_shafts else -1)
            standalone_geometry = {"draws": receipt["draws"] + count, "vertices": receipt["vertices"] + 4 * count,
                                   "triangles": receipt["triangles"] + 2 * count}
        standalone_clock, spotlight_receipt = write_standalone_stage(
            standalone_output, stock, standalone_stage, standalone_materials, standalone_geometry, options,
            shafts=standalone_shafts, spotlight_surface=spotlight_surface)
        if spotlight_receipt is not None:
            receipt["standaloneSpotlightSurface"] = spotlight_receipt
        require(standalone_clock == cracker_clock, "The editor and standalone particle clocks diverged.")
        if shaft_inputs is not None or standalone_clock is not None:
            if standalone_clock is not None:
                standalone_transforms = [*standalone_transforms, standalone_clock]
            standalone_motion = {"duration": duration, "laserMotion": lasers, "materialCurves": standalone_materials,
                                 "curves": standalone_transforms}
            if cracker is not None:
                standalone_motion["crackerWindows"] = cracker["windows"]
            (standalone_output / "motion.json").write_text(json.dumps(standalone_motion, separators=(",", ":")),
                                                          encoding="utf-8")
    if cracker_clock is not None:
        transforms = [*transforms, cracker_clock]
    motion = {"duration": duration, "curves": transforms, "materialCurves": materials, "laserMotion": lasers}
    resolved_assets = {}
    if cracker is not None:
        motion["crackerWindows"] = cracker["windows"]
        receipt["crackerSource"] = cracker["sourceEffect"]
        resolved_assets.update((cue["id"], "cracker") for cue in scheduled_crackers)
    if shafts is not None:
        motion["requiresCameraDepth"] = True
        alpha_curves = shaft_alpha_curves(shafts["materialGates"], duration)
        motion["materialCurves"] = materials + alpha_curves
        receipt["shaftStart"] = min(key[0] for curve in alpha_curves for key in curve["keys"] if key[1] == 1.)
    if spotlights is not None:
        receipt["sourceSpotlightPlan"] = {
            "scheduledWindows": len(spotlights["windows"]),
            "unscheduledAssets": [{"id": row["id"], "name": row["name"], "selectors": row["unknownIds"]}
                                  for row in spotlights["unscheduled"]],
        }
    return data, motion, {**receipt, "laserEmitters": len(lasers["emitters"]), "laserTextureSha256": texture["sourceSha256"],
                          "materialCurves": len(motion["materialCurves"]), "transformCurves": len(transforms),
                          "sourceEffectPlan": describe_effects(stage_timeline, tracks, resolved_assets=resolved_assets)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "stock-stage", "stage-shader", "stock-cube", "laser-shader", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, help="Original SIFAC stage PAC for a compatible native scene.")
    parser.add_argument("--stage-timeline", type=Path, help="Original scene_stage BTLB for the song.")
    parser.add_argument("--score", type=Path, help="Original channel 1 SCD or score PAC for the song.")
    parser.add_argument("--duration", type=float, help="Playback duration measured from the source audio.")
    parser.add_argument("--controller-palette", type=int, nargs=2, help="SIFAC light controller color indices.")
    parser.add_argument("--standalone-output", type=Path,
                        help="Write a separately split stage and material renderer targets.")
    parser.add_argument("--include-spotlight-shafts", action="store_true",
                        help="Include the original rear spotlight shafts in the original-engine editor stage.")
    parser.add_argument("--standalone-spotlight-shafts", action="store_true",
                        help="Also include the original rear shaft geometry and activation in the standalone stage.")
    parser.add_argument("--include-spotlight-surface", action="store_true",
                        help="Import the original moving spotlight contribution to the standalone stage materials.")
    parser.add_argument("--include-cracker-particles", action="store_true",
                        help="Require the show to provide a resolvable source cracker effect.")
    parser.add_argument("--cracker-seed", type=int, default=540,
                        help="Fixed seed for repeatable rendering of the original effect distributions.")
    args = parser.parse_args()
    timing = (args.stage_timeline, args.score, args.duration)
    require(all(value is None for value in timing) or all(value is not None for value in timing),
            "Supply the new song's stage commands, score and playback duration together.")
    require(args.standalone_output is None or args.standalone_output.resolve() != args.output.resolve(),
            "The editor and standalone stage outputs need separate folders.")
    data, motion, coverage = prepare_stage(args.source, args.stock_stage, args.stage_shader, args.stock_cube,
                                          args.laser_shader, standalone_output=args.standalone_output,
                                          include_spotlight_shafts=args.include_spotlight_shafts,
                                          standalone_spotlight_shafts=args.standalone_spotlight_shafts,
                                          include_cracker_particles=args.include_cracker_particles,
                                          include_spotlight_surface=args.include_spotlight_surface,
                                          cracker_seed=args.cracker_seed,
                                          stage_pac=args.stage_pac, stage_timeline_path=args.stage_timeline,
                                          score_path=args.score, duration=DURATION if args.duration is None else args.duration,
                                          controller_palette=args.controller_palette or (9, 9))
    args.output.mkdir(mode=0o700)
    (args.output / "stage.unity3d").write_bytes(data)
    (args.output / "motion.json").write_text(json.dumps(motion, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({**coverage, "sha256": sha256(data).hexdigest()}))


if __name__ == "__main__":
    main()
