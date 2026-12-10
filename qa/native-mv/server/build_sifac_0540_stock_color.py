"""Update the material lighting in the 0540 Android 3D Stage song pack."""

import argparse
import gc
from hashlib import sha256
import json
import math
import os
from pathlib import Path
import sys

from build_sifac_0540_native_ambient import (
    ANDROID_CATALOGS, REPO, SLOT, RevisionSource, _managed_bundle, _managed_row, _replace_pack, _write_revision,
)
from build_sifac_0540_overlay_fix import _fingerprints
from build_sifac_0540_shared_lighting import STAGE_KEY, STAGE_SCENE, STOCK_MODEL_PACK
from live_install_core import encrypt_bytes
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows
from sifasmv_member_costume import MAIN, WRAPPER, _shader


SOURCE = RevisionSource(
    "6f756e38f6ea4f20358954dcc0adf04ab51f4b2a8c0e7226946967734b3c5370",
    {
        "editor": ("1b31ae7ce777c86db373766abcd52c4db7de9502599a2069ef09af084dbd3993", 15, 12),
        "standalone": ("155de2961a720c0c6ce1d0e2058aded10ad4bd541690f9516d3721ac2ed5934d", 14, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
STAGE_PACK = "mvstudio_9f2f7029d66c0633_c8300a7b5590"
STAGE_PACK_SHA256 = "9f2f7029d66c0633f1835e40367b4f4554f796362974a2c7bffd85d1c6ea254c"
LIGHT_SHA256 = "0ee810d2111877bccdde6928607a9814ca34e7d69735022ce62f0449f56eaf10"
TIMELINE_KEY = "6842da74"
TIMELINE_PACK = "mvstudio_a5e87068be6976ae_fac27fb86412"
TIMELINE_SHA256 = "16cf211ba82a7bdff1e17a26c3c8e03551f9c0b09839f1875b686960c0d81bd1"


def _neutralize_timeline_tint(raw, light, duration):
    import UnityPy

    from sifac_member_lighting import _AMBIENT_CLIP, apply_performer_lighting

    check(sha256(raw).hexdigest() == TIMELINE_SHA256, "Choose the verified 0540 editor Timeline.")
    result, receipt = apply_performer_lighting(raw, light, duration, member_slots=(SLOT,), ambient_in_shader=True)
    source, revised = map(UnityPy.load, (raw, result))
    previous, previous_streams = _fingerprints(source)
    final, final_streams = _fingerprints(revised)
    edits = [key for key, digest in final.items() if previous.get(key) != digest]
    check(previous.keys() == final.keys() and previous_streams == final_streams and len(edits) == 1,
          "Only the imported performer tint playable should change in the 0540 Timeline.")
    cabinet, path_id = edits[0]
    before, after = (next(file.objects[path_id] for file in scene.assets if file.name == cabinet)
                     for scene in (source, revised))
    check(before.read().m_Script.read().m_ClassName == _AMBIENT_CLIP,
          "The stage tint change did not target the expected member ambient clip.")
    tree = before.read_typetree(check_read=True)
    check(all(math.isclose(tree["tintColor"][channel], value, abs_tol=1e-7)
              for channel, value in receipt["sourceAmbientTint"].items()), "The original 0540 tint differs.")
    tree["tintColor"] = receipt["ambientTint"]
    check(after.read_typetree(check_read=True) == tree, "A Timeline field other than tintColor changed.")
    return result, {**receipt, "timelineSha256": sha256(result).hexdigest(), "unchangedTimelineObjects": len(previous) - 1}


def _rewrite(base, profile, delta, target, source_light, templates, duration):
    from stage_performer_lighting import upgrade_performer_lighting

    if target != "editor":
        return {}, {}
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    live, = _rows(master, "m_live_3d_asset")
    stage, = _rows(master, "m_live_stage")
    row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "stage", STAGE_KEY)
    timeline = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", TIMELINE_KEY)
    check((live["id"], live["timeline"], stage["scene_name"], stage["stage_model_asset_path"], row["pack_name"],
           timeline["pack_name"]) == (9300001, TIMELINE_KEY, STAGE_SCENE, STAGE_KEY, STAGE_PACK, TIMELINE_PACK)
          and profile.files[f"static/{STAGE_PACK}"].sha256 == STAGE_PACK_SHA256,
          "Choose the verified 0540 Android 3D Stage pack.")
    output, lighting = upgrade_performer_lighting(_managed_bundle(base, profile, row), source_light,
                                                    live["id"], *templates)
    gc.collect()
    encrypted = encrypt_bytes(output)
    del output
    neutral_timeline, tint = _neutralize_timeline_tint(_managed_bundle(base, profile, timeline), source_light, duration)
    replacements = {}
    live_package = f"live:{live['id']}"
    for table, key, original, data, owners in (
        ("stage", STAGE_KEY, row, encrypted, [f"live:{stage['id']}", live_package]),
        ("live_timeline", TIMELINE_KEY, timeline, encrypt_bytes(neutral_timeline), [live_package]),
    ):
        old = original["pack_name"]
        replacement = _new_pack(target, old, data)
        for filename in ANDROID_CATALOGS:
            check(_replace_pack(catalogs[filename], table, key, old, replacement, len(data)) == owners,
                  f"The 0540 {table} has unexpected package owners.")
        replacements[old] = (original["size"], replacement, data)

    def revise(song):
        owned = json.loads(song["owned"])
        for old, (size, replacement, data) in replacements.items():
            check(owned["packs"].get(old) == size and replacement not in owned["packs"],
                  "The 0540 registry does not own the verified 3D Stage and Timeline.")
            del owned["packs"][old]
            owned["packs"][replacement] = len(data)
        check(owned["content"]["android"] == TIMELINE_SHA256, "The 0540 registry does not own the verified Timeline data.")
        owned["content"]["android"] = tint["timelineSha256"]
        song["owned"] = _json(owned).decode()
        fingerprints = json.loads(song["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        song["fingerprints"] = _json(fingerprints).decode()
        song["revision"] += 1

    _replace_rows(master, "_elichika_mv_studio_song", revise)
    files = {f"static/{old}": (f"static/{new}", data) for old, (_, new, data) in replacements.items()}
    return files, {"performerLighting": lighting, "nativeTint": tint}


def build(archive, output, light, wrapper, main, outline, depth):
    from stage_performer_lighting import DEPTH, OUTLINE

    check(light and light["lightSha256"] == LIGHT_SHA256, "Choose the verified original Pedestrian Mall lights.")
    templates = tuple(_shader(path, pin) for path, pin in
                      zip((wrapper, main, outline, depth), (WRAPPER, MAIN, OUTLINE, DEPTH)))

    def rewrite(base, profile, delta, target, manifest):
        return _rewrite(base, profile, delta, target, light, templates, manifest["durationSeconds"])

    return _write_revision(archive, output, SOURCE, rewrite, {"editor": {"stage", "live_timeline"}, "standalone": set()},
                           retain_latest_predecessors=("editor",))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    for shader in ("wrapper", "main", "outline", "depth"):
        parser.add_argument(f"--member-{shader}", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))

    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    light = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    gc.collect()
    print(json.dumps(build(args.archive, args.output, light, args.member_wrapper, args.member_main,
                           args.member_outline, args.member_depth), ensure_ascii=False))


if __name__ == "__main__":
    main()
