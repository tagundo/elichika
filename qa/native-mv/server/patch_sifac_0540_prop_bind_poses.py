#!/usr/bin/env python3
"""Repair near-unit native bind columns in the retained 0540 Android prop pack."""

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

import numpy as np
import UnityPy

from live_install_core import encrypt_bytes
from member_prop_skin import normalize_bind_poses
from stage_scene_mesh import require


SOURCE_SHA256 = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"
PROP_SHA256 = "bf80d93d8525a0271e6fdb09635a3b9b661bf0858180f6e07a75ed758fd90d50"


def bad_columns(rows):
    columns = np.array([[[matrix[f"e{row}{column}"] for row in range(4)]
                        for column in range(3)] for matrix in rows], dtype="<f4")
    norms = np.linalg.norm(columns, axis=2)
    return int(np.count_nonzero(np.abs(norms - 1) >= 1e-6 * np.maximum(1., np.abs(norms))))


def make_prop(package):
    with package.open("rb") as stream:
        require(hashlib.file_digest(stream, "sha256").hexdigest() == SOURCE_SHA256,
                "The input is not the exact retained Android 0540 package.")
    with zipfile.ZipFile(package) as archive:
        receipt = json.loads(archive.read("receipts/editor-prop.json"))
        require(receipt["propPackSha256"] == PROP_SHA256, "The retained Android prop receipt differs.")
        raw = archive.read("payload/" + PROP_SHA256)
    require(hashlib.sha256(raw).hexdigest() == PROP_SHA256, "The retained Android prop pack differs.")
    original = encrypt_bytes(raw)
    scene = UnityPy.load(original)
    originals = {obj.path_id: obj.get_raw_data() for obj in scene.objects}
    corrected = {}
    failed = 0
    for renderer in scene.objects:
        if renderer.type.name != "SkinnedMeshRenderer":
            continue
        native = renderer.read()
        require(native.m_RootBone.read().m_GameObject.read().m_Name == "ElichikaHandProp",
                "The retained pack includes an unrelated skinned prop.")
        mesh = native.m_Mesh.deref()
        tree = mesh.read_typetree()
        previous = tree["m_BindPose"]
        failed += bad_columns(previous)
        current = normalize_bind_poses(previous)
        if current != previous:
            corrected[mesh.path_id] = (dict(tree), current)
            tree["m_BindPose"] = current
            mesh.save_typetree(tree)
    require(failed == 4 and corrected, "The retained prop did not have the four known invalid Unity bind columns.")

    plain = scene.file.save("lz4")
    patched = {obj.path_id: obj for obj in UnityPy.load(plain).objects}
    require(patched.keys() == originals.keys(), "Correcting the prop changed the native object inventory.")
    for path, obj in patched.items():
        if path in corrected:
            previous, current = corrected[path]
            actual = obj.read_typetree()
            rows = actual.pop("m_BindPose")
            expected = previous.pop("m_BindPose")
            require(actual == previous and rows == current and not bad_columns(rows)
                    and all(before[f"e{row}3"] == after[f"e{row}3"]
                            for before, after in zip(expected, rows) for row in range(4)),
                    "The corrected prop lost mesh data or still has an illegal bind.")
        else:
            require(obj.get_raw_data() == originals[path], "Correcting the prop changed an unrelated native object.")
    encrypted = encrypt_bytes(plain)
    return plain, encrypted, {"illegalColumnsBefore": failed, "illegalColumnsAfter": 0,
                              "correctedMeshes": len(corrected), "preservedObjects": len(originals) - len(corrected)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--package", type=Path, required=True)
    parser.add_argument("--plain", type=Path, required=True)
    parser.add_argument("--encrypted", type=Path, required=True)
    args = parser.parse_args()
    plain, encrypted, result = make_prop(args.package)
    for path, data in ((args.plain, plain), (args.encrypted, encrypted)):
        with path.open("xb") as stream:
            stream.write(data)
    result.update(plainSha256=hashlib.sha256(plain).hexdigest(),
                  encryptedSha256=hashlib.sha256(encrypted).hexdigest())
    print(json.dumps(result, sort_keys=True))


if __name__ == "__main__":
    main()
