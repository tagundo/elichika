"""Restore 0540 megaphone fur and join the megaphone to its native stage lighting."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from build_sifac_0540_native_ambient import ANDROID_CATALOGS, REPO, RevisionSource, _managed_bundle, _managed_row, _write_revision
from build_sifac_0540_shared_lighting import PROP_SOCKET, STOCK_MODEL_PACK, TINTED_PROP_SHA256, _register_replacements
from build_sifac_0540_stock_color import LIGHT_SHA256
from live_install_core import encrypt_bytes
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _new_pack, _rows
from sifasmv_member_costume import _shader


SOURCE = RevisionSource(
    "0bf7efc4dff44be4aec0ebba3f9ea1521bc9a6c3cd7d2c9f543bf150c4c68633",
    {
        "editor": ("600f548d8a26f56fd07f3ea3a97bf765fff8c666e305e165a922cee69e2ac94e", 16, 12),
        "standalone": ("155de2961a720c0c6ce1d0e2058aded10ad4bd541690f9516d3721ac2ed5934d", 14, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
PROP_PACKS = {"editor": "mvstudio_f677a14d0c3b359c_6d38cbea14bf",
              "standalone": "mvstudio_f677a14d0c3b359c_502e3bcbdb06"}
FUR_NOISE_SHA256 = "333c1433e19cd9413494f69c0f57d0a07b7db9771cbf33088524d6c27814feef"

# The BML kakuseiki_fur mesh disables face culling. The casing uses Cull Back.
FUR_CULL_MODE = 0
SINGLE_SIDED_FUR = RevisionSource(
    "b093e21f9e81f539ec9b3c3ab67c1b41706db41dbde347bc1e461075ed9d6d04",
    {
        "editor": ("0f790563e4ac4e60aaa6d23879a45d953d961e26f45dc769bfa490d2d2f4d3c7", 17, 12),
        "standalone": ("c1778199f814a1d95a41a5120779b17d8a2e623d6e35585f88b6706a1b37efb7", 15, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
SINGLE_SIDED_PROP_PACKS = {"editor": "mvstudio_718cda5e2bed8030_6dd2e0a768cf",
                           "standalone": "mvstudio_718cda5e2bed8030_95752d9bc71a"}


def _write_prop_revision(archive, output, source, packs, encrypted_sha256, raw_sha256, update):
    replacement = None

    def rewrite(base, profile, delta, target, _manifest):
        nonlocal replacement
        catalogs = delta["catalogs"]
        live, = _rows(catalogs["masterdata.db"], "m_live_3d_asset")
        key = live["live_prop_skeleton_asset_path"]
        row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_prop_skeleton", key)
        old = packs[target]
        check(live["id"] == 9300001 and row["pack_name"] == old and
              profile.files[f"static/{old}"].sha256 == encrypted_sha256,
              "Choose the verified original 0540 megaphone payload.")
        if replacement is None:
            raw = _managed_bundle(base, profile, row)
            check(sha256(raw).hexdigest() == raw_sha256, "The source 0540 prop differs from its pinned native prefab.")
            revised, receipt = update(raw, live["id"])
            replacement = (encrypt_bytes(revised), {**receipt, "propSha256": sha256(revised).hexdigest()})
        encrypted, receipt = replacement
        new = _new_pack(target, old, encrypted)
        files, packages = _register_replacements(catalogs, [("live_prop_skeleton", key, old, new, encrypted)])
        check(packages == {"live_prop_skeleton": ["live:9300001"]}, "The megaphone has unexpected native package owners.")
        return files, {"propRelighting": receipt, "propKey": key}

    return _write_revision(archive, output, source, rewrite, {target: {"live_prop_skeleton"} for target in source.catalogs},
                           retain_latest_predecessors=tuple(source.catalogs))


def build(archive, output, light, noise, wrapper, main):
    from member_prop_directional_shader import PropFurSource
    from member_prop_fur import prepare_fur_material
    from member_prop_relighting import PROP_MAIN, PROP_WRAPPER, relight_prop

    check(light and light["lightSha256"] == LIGHT_SHA256, "Choose the verified original Pedestrian Mall lights.")
    templates = (_shader(wrapper, PROP_WRAPPER), _shader(main, PROP_MAIN))
    # Original BMD fur_simple controls. Reflect the world-space velocity on Z
    # to match the imported Unity coordinate basis.
    fur = PropFurSource(length=0.02, gravity=(0., -0.2, -0.2), tiling=10., threshold=(0., 1.))

    def prepare_fur(bundle, material):
        report = prepare_fur_material(bundle, material, noise, noise_sha256=FUR_NOISE_SHA256,
                                      shell_layers=fur.shell_count, shell_length=fur.length, uv_stride=fur.uv_stride)
        check(report["verticesPerLayer"] == 231 and report["noiseMipCount"] == 4,
              "The source 0540 fur shells or texture mip layout differs.")
        return fur, report

    def update(raw, asset):
        revised, receipt = relight_prop(raw, light, *templates, asset=asset, member=1, socket=PROP_SOCKET,
                                       fur_name="nicomic_fur_mt", prepare_fur=prepare_fur, fur_cull=FUR_CULL_MODE)
        check(receipt["shaders"]["solid"]["materials"] == ["nicomic_mt"],
              "The new solid shader must only affect the megaphone material.")
        return revised, receipt

    return _write_prop_revision(archive, output, SOURCE, PROP_PACKS,
                                "f677a14d0c3b359c809bbae336da2d37c4e2bcf700d13901b51723c5f178861f",
                                TINTED_PROP_SHA256, update)


def restore_fur_culling(archive, output):
    import UnityPy

    from member_prop_relighting import _fingerprints, _tree, set_fur_culling

    def update(raw, _asset):
        environment = UnityPy.load(raw)
        material, = (obj for obj in environment.objects if obj.type.name == "Material"
                     and _tree(obj)["m_Name"] == "nicomic_fur_mt")
        before, streams = _fingerprints(environment)
        tree = _tree(material)
        check(tree["m_CustomRenderQueue"] == 3000 and set_fur_culling(tree, FUR_CULL_MODE) == 2.,
              "Choose the previous single-sided megaphone fur material.")
        material.save_typetree(tree)
        key = (material.assets_file.name, material.path_id)
        before[key] = sha256(material.data).digest()
        revised = environment.file.save(packer="lz4")
        check(_fingerprints(UnityPy.load(revised)) == (before, streams),
              "The culling repair modified another Unity object or resource stream.")
        return revised, {"furMaterial": tree["m_Name"], "previousCullMode": 2, "cullMode": FUR_CULL_MODE}

    return _write_prop_revision(archive, output, SINGLE_SIDED_FUR, SINGLE_SIDED_PROP_PACKS,
                                "718cda5e2bed80306551566cc96f9a241886c8f868f2a4d34a800f1e21df6d76",
                                "e13d80eef5070d76dc63df756f5b3954fb8d5f0ee14922737b03927e7275f80f", update)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--restore-fur-culling", action="store_true", help="Update the preceding 0540 fur archive.")
    parser.add_argument("--stage-pac", type=Path)
    parser.add_argument("--fur-noise", type=Path)
    parser.add_argument("--prop-wrapper", type=Path)
    parser.add_argument("--prop-main", type=Path)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    if args.restore_fur_culling:
        print(json.dumps(restore_fur_culling(args.archive, args.output), ensure_ascii=False))
        return
    missing = [name for name in ("stage_pac", "fur_noise", "prop_wrapper", "prop_main", "noesis_tools")
               if getattr(args, name) is None]
    if missing:
        parser.error("the initial prop build requires " + ", ".join("--" + name.replace("_", "-") for name in missing))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))

    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    light = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    print(json.dumps(build(args.archive, args.output, light, args.fur_noise.read_bytes(), args.prop_wrapper, args.prop_main),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
