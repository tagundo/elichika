"""Build a balanced-directional 0540 trial from the exact native ambient revision."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import sys

from build_sifac_0540_native_ambient import REPO, RevisionSource, build_revision
from prepare_sifac_0540_body_audio import NICO_CAB, NICO_MODEL, check
from sifasmv_member_costume import NICO_SLOT, WRAPPER, MAIN, _shader, prepare_directional_model


E_SOURCE = RevisionSource(
    "8d985f861d56c1478be9d55dccdbc61a6b13a5ef408bacf025cb1422293c8a02",
    {
        "editor": ("5a241d94cae6c5c23eb19cec7a64c61ceb74941d484b3e35191293c2c471eea6", 10, 9),
        "standalone": ("e29cc171008654cfe838bd4fac9d831fea01e14b942c55ed0a45446f1a1ac712", 12, 10),
    },
    "mvstudio_e98d505cd5754a96_dd98cc8f99a1", (0, 0), False,
)
SOURCE_AMBIENT = {"r": 210 / 255, "g": 200 / 255, "b": 200 / 255, "a": 1.0}


def _verify_balanced_model(stock, model, shader):
    import UnityPy

    original, = UnityPy.load(stock).assets
    revised, = UnityPy.load(model).assets
    new_ids = {shader["wrapperPathId"], shader["mainPathId"]}
    check(int(original.target_platform) == int(revised.target_platform) == 13 and revised.name != original.name
          and set(revised.objects) - set(original.objects) == new_ids and set(original.objects) <= set(revised.objects),
          "The balanced-directional model has unexpected native assets.")
    original_streams = {name.replace(original.name, revised.name): sha256(file.bytes).digest()
                        for name, file in original.parent.files.items() if not hasattr(file, "objects")}
    revised_streams = {name: sha256(file.bytes).digest()
                       for name, file in revised.parent.files.items() if not hasattr(file, "objects")}
    check(original_streams == revised_streams, "The balanced model changed a streamed stock resource.")
    old_dependencies = [(item.path, item.guid, item.type) for item in original.externals]
    new_dependencies = [(item.path, item.guid, item.type) for item in revised.externals]
    check(new_dependencies[:len(old_dependencies)] == old_dependencies,
          "The balanced model changed an existing stock dependency.")
    for path_id, name in ((shader["wrapperPathId"], "wrapper"), (shader["mainPathId"], "main")):
        obj = revised.objects[path_id]
        check(obj.type.name == "Shader" and obj.read_typetree()["m_ParsedForm"]["m_Name"] == shader[name],
              "The balanced-directional shader did not retain its scoped identity.")
    material_names = {"ch0009_co0011_body", "ch0009_co0011_head"}
    check(set(shader["materials"]) == material_names, "Only the original Nico face and body may use this trial shader.")
    same_objects = 0
    local_pointer = {"m_FileID": 0, "m_PathID": shader["wrapperPathId"]}
    for path_id, incoming in original.objects.items():
        outgoing = revised.objects[path_id]
        check(incoming.type.name == outgoing.type.name, "The balanced model changed a stock object's type.")
        if incoming.type.name == "AssetBundle":
            continue
        if incoming.type.name == "Material":
            source, target = (item.read_typetree(check_read=True) for item in (incoming, outgoing))
            if source["m_Name"] in material_names:
                check(target["m_Shader"] == local_pointer, "The face or body did not bind the scoped shader.")
                target["m_Shader"] = source["m_Shader"]
            check(target == source, "The balanced model changed an unrelated stock material property.")
        else:
            expected = incoming.get_raw_data().replace(original.name.lower().encode(), revised.name.lower().encode())
            expected = expected.replace(original.name.encode(), revised.name.encode())
            check(outgoing.get_raw_data() == expected, "The balanced model changed a stock object's payload.")
        same_objects += 1
    return {"modelSha256": sha256(model).hexdigest(), "stockCab": original.name, "balancedCab": revised.name,
            "checkedStockObjects": same_objects, "verifiedStreams": len(revised_streams),
            "changedMaterialPointers": sorted(material_names)}


def build(archive, output, stock, wrapper, main, profile):
    from sifac_member_lighting import performer_tint

    check(sha256(stock).hexdigest() == NICO_MODEL[2], "Choose the pinned stock GL Android Nico outfit bundle.")
    check(performer_tint(profile) == SOURCE_AMBIENT,
          "The balanced-directional trial must use original performer ambient without folding.")
    model, shader = prepare_directional_model(stock, _shader(wrapper, WRAPPER), _shader(main, MAIN), profile, NICO_SLOT,
                                              expected_cab=NICO_CAB, balanced=True)
    check(shader.get("balancedDirectional") and shader["variants"] == 8, "Choose the balanced directional shader output.")
    model_proof = _verify_balanced_model(stock, model, shader)
    receipt = build_revision(archive, output, model, profile, E_SOURCE)
    return {**receipt, "balancedDirectionalModel": {**model_proof, "shader": shader}}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--stock-model", type=Path, required=True)
    parser.add_argument("--member-wrapper", type=Path, required=True)
    parser.add_argument("--member-main", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))
    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    profile = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    check(profile, "The original Pedestrian Mall PAC has no source performer lighting.")
    print(json.dumps(build(args.archive, args.output, args.stock_model.read_bytes(), args.member_wrapper,
                           args.member_main, profile), ensure_ascii=False))


if __name__ == "__main__":
    main()
