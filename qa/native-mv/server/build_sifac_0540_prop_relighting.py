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

    replacement = None

    def rewrite(base, profile, delta, target, _manifest):
        nonlocal replacement
        catalogs = delta["catalogs"]
        live, = _rows(catalogs["masterdata.db"], "m_live_3d_asset")
        key = live["live_prop_skeleton_asset_path"]
        row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_prop_skeleton", key)
        old = PROP_PACKS[target]
        check(live["id"] == 9300001 and row["pack_name"] == old and
              profile.files[f"static/{old}"].sha256 == "f677a14d0c3b359c809bbae336da2d37c4e2bcf700d13901b51723c5f178861f",
              "Choose the verified original 0540 megaphone payload.")
        if replacement is None:
            raw = _managed_bundle(base, profile, row)
            check(sha256(raw).hexdigest() == TINTED_PROP_SHA256, "The source 0540 prop differs from its pinned native prefab.")
            revised, receipt = relight_prop(raw, light, *templates, asset=live["id"], member=1, socket=PROP_SOCKET,
                                           fur_name="nicomic_fur_mt", prepare_fur=prepare_fur)
            check(receipt["shaders"]["solid"]["materials"] == ["nicomic_mt"],
                  "The new solid shader must only affect the megaphone material.")
            replacement = (encrypt_bytes(revised), {**receipt, "propSha256": sha256(revised).hexdigest()})
        encrypted, receipt = replacement
        new = _new_pack(target, old, encrypted)
        files, packages = _register_replacements(catalogs, [("live_prop_skeleton", key, old, new, encrypted)])
        check(packages == {"live_prop_skeleton": ["live:9300001"]}, "The megaphone has unexpected native package owners.")
        return files, {"propRelighting": receipt, "propKey": key}

    return _write_revision(archive, output, SOURCE, rewrite, {target: {"live_prop_skeleton"} for target in SOURCE.catalogs},
                           retain_latest_predecessors=tuple(SOURCE.catalogs))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, required=True)
    parser.add_argument("--fur-noise", type=Path, required=True)
    parser.add_argument("--prop-wrapper", type=Path, required=True)
    parser.add_argument("--prop-main", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))

    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    light = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    print(json.dumps(build(args.archive, args.output, light, args.fur_noise.read_bytes(), args.prop_wrapper, args.prop_main),
                     ensure_ascii=False))


if __name__ == "__main__":
    main()
