"""Prepare the 0540 stage with its original lighting, materials, and laser cues."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

import UnityPy

from stage_laser_scene import add_laser_meshes
from stage_scene_fixture import require
from stage_scene_hierarchy import replace_sifac_stage
from webtools.core import sifac_native_laser, sifac_native_stage, sifac_stage_emission
from webtools.core import sifac_stage_material_motion, sifac_stage_program, sifac_stage_source


DURATION = 5_313_601 / 48_000


def _template(path, type_, name=None):
    objects = [obj for obj in UnityPy.load(path.read_bytes()).objects if obj.type.name == type_
               and (name is None or obj.read().m_ParsedForm.m_Name == name)]
    if len(objects) != 1:
        raise ValueError("The original Android stage template has an unexpected asset layout.")
    return objects[0]


def write_standalone_stage(output, stock, stage, materials, source_receipt, options):
    from stage_timeline_materials import GEOMETRY_COUNTS, MATERIAL_TARGETS_SCHEMA, split_material_renderers

    hierarchy, targets = split_material_renderers(stage["hierarchy"], {row["material"] for row in materials})
    data, receipt = replace_sifac_stage(stock, {**stage, "hierarchy": hierarchy}, **options)
    geometry = {key: receipt[key] for key in GEOMETRY_COUNTS}
    require(geometry == {key: source_receipt[key] for key in GEOMETRY_COUNTS},
            "Splitting the standalone material renderers changed the source geometry inventory.")
    descriptor = {"schema": MATERIAL_TARGETS_SCHEMA, "stageSha256": sha256(data).hexdigest(),
                  "geometry": geometry, "targets": targets}
    output.mkdir(mode=0o700)
    (output / "stage.unity3d").write_bytes(data)
    (output / "material-targets.json").write_text(json.dumps(descriptor, separators=(",", ":")), encoding="utf-8")


def prepare_stage(source_dir, stock_stage, stage_shader, stock_cube, laser_shader, *, standalone_output=None):
    pac = source_dir / "stage/st001.pac"
    stage = sifac_stage_source.load_native(pac)
    stage_timeline = (source_dir / "scene_stage_0540_00.btlb").read_bytes()
    lead, tempos = sifac_stage_program.score_clock(source_dir / "score.pac")
    codecs = sifac_stage_source.decoder_modules()
    native = codecs[0]
    packed, _ = sifac_stage_source._read_pac(pac, stage["sha256"])
    controls = sifac_stage_source._arc(sifac_stage_source._arc(packed, native)["data.pac"], native)
    palette = sifac_stage_emission.parse_image_color_palette((source_dir / "common/character_params.bin").read_bytes())
    tracks = sifac_stage_program.compile_cues(
        stage_timeline, stage["sourceCues"], audio_lead=lead, tempos=tempos, source_id="sifac-stage",
        duration=DURATION, take_names={take.name for take in stage["motionTakes"]} |
        {take["name"] for take in stage["materialTakes"]})
    surface = sifac_stage_emission.compile_program(stage["sourceMaterialEmission"], stage["materialTakes"], tracks,
                                                  palette=palette, controller_palette=[9, 9], scene_mode=0)
    transforms = sifac_native_stage.build_motion_curves(stage, tracks, DURATION)
    materials = sifac_stage_material_motion.compile_native_material_curves(surface, duration=DURATION)
    lasers = sifac_native_laser.compile_schedule(stage_timeline, controls["gimmick_data.gmk"], controls["laser_data.lsb"],
                                                 stage["hierarchy"], audio_lead=lead, tempos=tempos, duration=DURATION)
    texture = sifac_native_laser.decode_texture((source_dir / "common/laserbeam1.btx").read_bytes())
    stage, lasers = add_laser_meshes(stage, lasers, texture)
    stock = stock_stage.read_bytes()
    options = {"source_lighting": True, "emission_shader": _template(stage_shader, "Shader", "AS/Stage"),
               "cube_template": _template(stock_cube, "Cubemap"),
               "laser_shader": _template(laser_shader, "Shader", "AS/General/Transparent")}
    data, receipt = replace_sifac_stage(stock, stage, **options)
    if standalone_output is not None:
        write_standalone_stage(standalone_output, stock, stage, materials, receipt, options)
    motion = {"duration": DURATION, "curves": transforms, "materialCurves": materials, "laserMotion": lasers}
    return data, motion, {**receipt, "laserEmitters": len(lasers["emitters"]), "laserTextureSha256": texture["sourceSha256"],
                          "materialCurves": len(materials), "transformCurves": len(transforms)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for field in ("source", "stock-stage", "stage-shader", "stock-cube", "laser-shader", "output"):
        parser.add_argument("--" + field, type=Path, required=True)
    parser.add_argument("--standalone-output", type=Path,
                        help="Write a separately split stage and material renderer targets.")
    args = parser.parse_args()
    require(args.standalone_output is None or args.standalone_output.resolve() != args.output.resolve(),
            "The editor and standalone stage outputs need separate folders.")
    data, motion, coverage = prepare_stage(args.source, args.stock_stage, args.stage_shader, args.stock_cube,
                                          args.laser_shader, standalone_output=args.standalone_output)
    args.output.mkdir(mode=0o700)
    (args.output / "stage.unity3d").write_bytes(data)
    (args.output / "motion.json").write_text(json.dumps(motion, separators=(",", ":")), encoding="utf-8")
    print(json.dumps({**coverage, "sha256": sha256(data).hexdigest()}))


if __name__ == "__main__":
    main()
