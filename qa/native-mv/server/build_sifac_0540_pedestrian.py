"""Switch the verified Nico 0540 Android pack to an original PS4 stage."""

import argparse
from hashlib import file_digest
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from build_mv_song_pack import _verify_written
from live_install_core import encrypt_bytes
from mv_song_pack import _archive, _catalog, _copy_verified, _read_package, describe
from patch_sifac_0540_pedestrian_mask import patch_pedestrian_mask
from revise_sifac_0540_pack import _rows, build
from sifac_0540_stage import DURATION, prepare_stage
from sifac_member_light_source import read_member_light_profile
from sifac_member_lighting import apply_performer_lighting
from stage_scene_fixture import require
from stage_timeline_transforms import install


PREVIOUS_SHA256 = "27219152408b5287aabbe788e92a6cecc1d8958ae908c8727e7e60bf3633460e"
STAGE_SHA256 = "8d07663c140c3118635b40b4b2faf25d3ed7924420908793f86a08408e3af875"
RETIRED_PREDECESSORS = (
    "05e7126bc0dddec39b8d1c75f25941b433190ffb959368e886afff38f695611b",
    "4092ad7663e480ce67c569e8ea6092a823d7e581516ae0e06a064a05e40a77b8",
)
FILENAME = "SIFAC-0540-Mahoutsukai-Pedestrian-Mall.sifasmv"


def _digest(path):
    with path.open("rb") as stream:
        return file_digest(stream, "sha256").hexdigest()


def _read_templates(previous):
    with _archive(previous, expected_sha256=PREVIOUS_SHA256) as archive:
        package = _read_package(archive)
        def read(profile, row):
            content = profile.files["static/" + row["pack_name"]]
            require(content.bytes == row["size"] and (row["head"], row["key1"], row["key2"]) == (0, 0, 0),
                    "Expected a verified standalone bundle for the timeline or stage Animator.")
            data = bytearray()
            _copy_verified(archive, "payload/" + content.sha256, content, data.extend)
            return encrypt_bytes(data)

        timelines = {}
        animator = None
        for target in ("editor", "standalone"):
            profile = package.profiles[target]
            snapshot, _, _ = _catalog(archive, package, target, profile)
            catalogs = snapshot["catalogs"]
            asset, = _rows(catalogs["masterdata.db"], "m_live_3d_asset")
            timeline, = (row for row in _rows(catalogs["asset_a_en.db"], "live_timeline")
                         if row["asset_path"] == asset["timeline"])
            timelines[target] = read(profile, timeline)
            if target == "standalone":
                stage, = _rows(catalogs["masterdata.db"], "m_live_stage")
                stage_model, = (row for row in _rows(catalogs["asset_a_en.db"], "stage")
                                if row["asset_path"] == stage["stage_model_asset_path"])
                animator = read(profile, stage_model)
        return timelines, animator


def build_variant(inputs, output):
    original = inputs / "st004.pac"
    require(_digest(original) == STAGE_SHA256, "Choose the exact PS4 Pedestrian Mall stage archive.")
    previous = inputs / "previous.sifasmv"
    require(_digest(previous) == PREVIOUS_SHA256, "Choose the verified 0540 Night Stage pack.")
    templates = inputs / "templates"
    output.mkdir(mode=0o700)
    archive = output / FILENAME
    with TemporaryDirectory(prefix=".pedestrian-mall-", dir=output.parent) as scratch:
        stage_dir = Path(scratch) / "standalone"
        editor, motion, source_receipt = prepare_stage(
            inputs / "source", templates / "stock-stage.unity3d", templates / "stage-shader.unity3d",
            templates / "cube.unity3d", templates / "laser-shader.unity3d", stage_pac=original,
            standalone_output=stage_dir)
        require(source_receipt["laserEmitters"] == 2 and len(motion["materialCurves"]) == 3,
                "The original Pedestrian Mall lighting cues did not resolve.")
        print(json.dumps({"preparedStage": source_receipt}), flush=True)
        member = (templates / "member.unity3d").read_bytes()
        timelines, animator = _read_templates(previous)
        targets = json.loads((stage_dir / "material-targets.json").read_text(encoding="utf-8"))
        standalone, timelines["standalone"], binding_receipt = install(
            (stage_dir / "stage.unity3d").read_bytes(), timelines["standalone"], animator, motion,
            material_targets=targets, laser_skin_template=member)
        light = read_member_light_profile(original, expected_sha256=STAGE_SHA256)
        performer_lighting = {}
        for target, original_timeline in timelines.items():
            lit, performer_lighting[target] = apply_performer_lighting(original_timeline, light, DURATION,
                                                                     member_slots=(1,))
            require(performer_lighting[target]["applied"], "The Pedestrian Mall performer ambient was not applied.")
            timelines[target] = encrypt_bytes(lit)
        editor, editor_display = patch_pedestrian_mask(editor)
        standalone, standalone_display = patch_pedestrian_mask(standalone)
        build(previous, archive, timelines, None,
              stages={"editor": editor, "standalone": standalone}, editor_stage_motion=motion,
              retired_predecessors=RETIRED_PREDECESSORS)
    _verify_written(archive)
    receipt = {"st004Sha256": STAGE_SHA256, "previousSha256": PREVIOUS_SHA256,
               "pack": describe(archive, include_sha256=True), "sourceStage": source_receipt,
               "standaloneBinding": binding_receipt,
               "performerLighting": performer_lighting,
               "nativeDisplay": {"editor": editor_display, "standalone": standalone_display}}
    (output / "receipt.json").write_text(json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return receipt


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inputs", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build_variant(args.inputs, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
