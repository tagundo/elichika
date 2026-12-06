"""Add a shared Android 3D Stage performer light and the source 0540 prop tint."""

import argparse
import gc
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from build_sifac_0540_native_ambient import (
    ANDROID_CATALOGS, MODEL_KEY, REPO, SUIT_ID, RevisionSource, _managed_bundle, _managed_row, _payload_bytes,
    _replace_pack, _write_revision, prepare_stock_model,
)
from live_install_core import encrypt_bytes
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import EDITOR_MOTION_PATH, _json, _new_pack, _replace_rows, _rows
from sifasmv_member_costume import MAIN, WRAPPER, _shader


F_SOURCE = RevisionSource(
    "7e88b0acc2a169b8a2877b5a0ef1a425e5f73165c3e3bb9347cb0b48dc3a03d0",
    {
        "editor": ("ed2d0d6d6370daf7d125dfa61c48aadea0f6b0483c1b506fd5637017813580ae", 11, 10),
        "standalone": ("f4bfa9f3250e8835dfbf2738fefe47676a164622e542779bd909cf70ddbbd484", 13, 11),
    },
    "mvstudio_0af65fbfab9719d7_0e691d654945", (0, 0), False,
)
STOCK_MODEL_PACK = "mvstudio_e98d505cd5754a96_dd98cc8f99a1"
STOCK_MODEL_SHA256 = "e98d505cd5754a9698c0428510f2167453fd099cb3365d9b56fe6c3260165a1f"
PROP_SHA256 = "8ccda877910dd8ea417fe2d830b62fd3482014135c207a9743e3bc8a54cc9ffa"
TINTED_PROP_SHA256 = "c0666369725e31e20736cefdb85b6d9507b8188d3c0db050804a17cfdf2d4330"
PROP_SOCKET = "Reference/Move/Hips_Position/Hips/Spine/Spine1/Spine2/LeftShoulder/LeftArm/LeftForeArm/LeftHand"
PROP_TINTS = {"nicomic_mt": (1., 1., 1., 1.), "nicomic_fur_mt": (1., 1., 1., 1.)}
STAGE_KEY = "mvstage_39cf0ee3dbd0c5c5"
STAGE_SCENE = "bg0006_01_s1"
KEYED_MOTION_SHA256 = "17305f9a1641ce6d63b036835855bed3352c33163d805b6709c7676e315b921a"


def _register_replacements(catalogs, replacements):
    bundles = {}
    files = {}
    for table, key, old, new, payload in replacements:
        owners = set()
        for filename in ANDROID_CATALOGS:
            owners.update(_replace_pack(catalogs[filename], table, key, old, new, len(payload)))
        bundles[table] = sorted(owners)
        files[f"static/{old}"] = (f"static/{new}", payload)

    def revise(song):
        owned = json.loads(song["owned"])
        for _, _, old, new, payload in replacements:
            check(old in owned["packs"] and new not in owned["packs"],
                  "The registered 0540 song does not exclusively own its retired pack.")
            del owned["packs"][old]
            owned["packs"][new] = len(payload)
        # Timeline and audio content fingerprints still describe identical payloads.
        song["owned"] = _json(owned).decode()
        song["revision"] += 1

    _replace_rows(catalogs["masterdata.db"], "_elichika_mv_studio_song", revise)
    return files, bundles


def _revision_replacements(base, profile, delta, target, light, shaders, stock_model):
    from sifac_member_prop_lighting import apply_prop_lighting

    catalogs = delta["catalogs"]
    android = catalogs[ANDROID_CATALOGS[0]]
    master = catalogs["masterdata.db"]
    live, = _rows(master, "m_live_3d_asset")
    suit, = _rows(master, "m_suit")
    check(live["id"] == 9300001 and (suit["id"], suit["model_asset_path"]) == (SUIT_ID, MODEL_KEY),
          "The preceding 0540 pack has an unexpected native outfit graph.")
    prop_key = live["live_prop_skeleton_asset_path"]
    prop = _managed_row(android, "live_prop_skeleton", prop_key)
    prop_raw = _managed_bundle(base, profile, prop)
    check(sha256(prop_raw).hexdigest() == PROP_SHA256, "The preceding 0540 hand prop is not the verified original one.")
    tinted, prop_receipt = apply_prop_lighting(prop_raw, light, member=1, socket=PROP_SOCKET, source_tints=PROP_TINTS)
    prop_sha = sha256(tinted).hexdigest()
    check(prop_sha == TINTED_PROP_SHA256, "The source 0540 megaphone tint differs from the verified native readback.")
    old_prop = prop["pack_name"]
    encrypted = encrypt_bytes(tinted)
    replacements = [("live_prop_skeleton", prop_key, old_prop, _new_pack(target, old_prop, encrypted), encrypted)]
    receipt = {"propLighting": prop_receipt, "propKey": prop_key, "propSha256": prop_sha}

    if target == "editor":
        from stage_performer_lighting import embed_performer_lighting
        from stage_scene_motion import enable_member_lighting

        stage, = _rows(master, "m_live_stage")
        check((stage["scene_name"], stage["stage_model_asset_path"]) == (STAGE_SCENE, STAGE_KEY),
              "The preceding 3D Stage has an unexpected scene or asset key.")
        model = _managed_row(android, "stage", STAGE_KEY)
        old_stage = model["pack_name"]
        stage_bytes, stage_receipt = embed_performer_lighting(_managed_bundle(base, profile, model), light,
                                                              live["id"], *shaders)
        # Release UnityPy's discarded serialized object graphs before encrypting the large stage.
        gc.collect()
        encrypted = encrypt_bytes(stage_bytes)
        replacements.extend((
            ("stage", STAGE_KEY, old_stage, _new_pack(target, old_stage, encrypted), encrypted),
            ("member_model", MODEL_KEY, F_SOURCE.model_pack, STOCK_MODEL_PACK, stock_model),
        ))
        source_motion = _payload_bytes(base, profile, EDITOR_MOTION_PATH)
        check(source_motion.startswith(b"MVSTG03\0") and sha256(source_motion).hexdigest() == KEYED_MOTION_SHA256,
              "The source 3D Stage motion does not match its verified V3 data.")
        motion = enable_member_lighting(source_motion)
        check(motion[:8] == b"MVSTG05\0" and motion[8:28] == source_motion[8:28]
              and motion[28] == 6 and motion[29:] == source_motion[28:],
              "The 3D Stage capability upgrade changed the existing motion or shader-free packet fields.")
        receipt.update(sharedPerformerLighting=stage_receipt, stageKey=STAGE_KEY, stageScene=STAGE_SCENE,
                       motion={"version": 5, "memberLighting": True, "sha256": sha256(motion).hexdigest()})
    else:
        check(_managed_row(android, "member_model", MODEL_KEY)["pack_name"] == F_SOURCE.model_pack,
              "The standalone fallback must retain the preceding scoped lighting model.")

    files, receipt["packages"] = _register_replacements(catalogs, replacements)
    if target == "editor":
        files[EDITOR_MOTION_PATH] = (EDITOR_MOTION_PATH, motion)
        check(receipt["packages"]["stage"] == ["live:1900000001", "live:9300001"],
              "The shared 3D Stage payload did not replace both references in the native packages.")
    return files, receipt


def build(archive, output, stock, light, wrapper, main, outline, depth):
    from stage_performer_lighting import OUTLINE, DEPTH

    model, stock_proof = prepare_stock_model(stock)
    encrypted = encrypt_bytes(model)
    check(sha256(encrypted).hexdigest() == STOCK_MODEL_SHA256,
          "Choose the stock identity-only Nico outfit used by the native ambient revision.")
    shaders = tuple(_shader(path, pin) for path, pin in ((wrapper, WRAPPER), (main, MAIN),
                                                        (outline, OUTLINE), (depth, DEPTH)))

    def rewrite(base, profile, delta, target, _manifest):
        return _revision_replacements(base, profile, delta, target, light, shaders, encrypted)

    allowed = {"editor": {"stage", "member_model", "live_prop_skeleton"}, "standalone": {"live_prop_skeleton"}}
    return {**_write_revision(archive, output, F_SOURCE, rewrite, allowed), "editorStockModel": stock_proof}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--stock-model", type=Path, required=True)
    for shader in ("wrapper", "main", "outline", "depth"):
        parser.add_argument(f"--member-{shader}", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))
    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    light = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    check(light, "The original Pedestrian Mall PAC has no source performer lighting.")
    print(json.dumps(build(args.archive, args.output, args.stock_model.read_bytes(), light, args.member_wrapper,
                           args.member_main, args.member_outline, args.member_depth), ensure_ascii=False))


if __name__ == "__main__":
    main()
