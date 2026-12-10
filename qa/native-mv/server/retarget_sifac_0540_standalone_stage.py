"""Retarget the exact 0540 standalone Timeline to Unity's spawned stage Model."""

import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
from struct import pack

from live_install_core import encrypt_bytes
from mv_song_pack import _archive, _catalog, _copy_verified, _read_package
from patch_sifac_0540_lip_timeline import _bundle, _serialized
from revise_sifac_0540_pack import _rows
from stage_scene_fixture import require
from stage_timeline_transforms import BINDINGS, TRACK, TRACK_PATH


R4_SHA256 = "0d59c5c2b2e5e4e347b039bebf76fab92c2b19449e68d77cfe7d40b057c41de3"
R4_PAYLOAD_SHA256 = "38ef1abbda63031ffe369fdeefa4249682d07912bc3f0108c1535edadff2551a"
R4_TIMELINE_SHA256 = "d7097899386bbc9f862bb31724721a338e501bd879950f89d597db6b22adb6ae"
R4_CLIP_SHA256 = "426ec1e59ebef1b4c5cb51c4dd804a7d10cb55c14004eb1b625197e498c42c33"
OLD_TARGET = "/EntryPoint/Live/Stages/MainStage/bg0006_01_mdl/ElichikaStageRig"
NEW_TARGET = "/EntryPoint/Live/Stages/MainStage/Model/ElichikaStageRig"


def _aligned_string(text, endian):
    data = text.encode("ascii")
    return pack(endian + "i", len(data)) + data + bytes(-len(data) % 4)


def _objects(cab):
    return {obj.path_id: (obj.type_id, sha256(obj.get_raw_data()).hexdigest()) for obj in cab.objects.values()}


def _binding_slot(tree):
    rows = [row for row in tree["bindingInfos"] if row["playableAssetPath"] == TRACK_PATH]
    require(len(rows) == 1, "The verified Timeline needs one exact standalone Animator binding.")
    slot = rows[0]
    require(slot["bindReferenceType"] == 0 and slot["bindObjectTypeName"].startswith("UnityEngine.Animator, ")
            and slot["playableAssetTypeName"].startswith("UnityEngine.Timeline.AnimationTrack, "),
            "The standalone track does not bind an Animator by path.")
    return slot


def _track_witness(cab, payloads):
    track = cab.objects[TRACK].read_typetree(check_read=True)
    item, = track["m_Clips"]
    require(not track["m_Muted"] and item["m_Asset"]["m_FileID"] == 0, "The stage track is muted or external.")
    playable = cab.objects[item["m_Asset"]["m_PathID"]].read_typetree(check_read=True)
    require(playable["m_Clip"]["m_FileID"] == 0, "The stage track's animation is external.")
    clip = cab.objects[playable["m_Clip"]["m_PathID"]]
    require(clip.type.name == "AnimationClip" and payloads[clip.path_id][1] == R4_CLIP_SHA256,
            "The authored stage animation differs from the exact R4 clip.")
    fields = clip.read_typetree(check_read=True)["m_MuscleClip"]["m_Clip"]["data"]
    return {"trackPathId": TRACK, "clipPathId": clip.path_id, "trackSha256": payloads[TRACK][1],
            "clipSha256": payloads[clip.path_id][1], "durationSeconds": item["m_Duration"],
            "denseFrameCount": fields["m_DenseClip"]["m_FrameCount"],
            "streamedWordCount": len(fields["m_StreamedClip"]["data"])}


def retarget(raw):
    require(sha256(raw).hexdigest() == R4_TIMELINE_SHA256, "The plaintext standalone Timeline differs from exact R4.")
    bundle, cab, resources = _bundle(raw)
    require(int(cab.target_platform) == 13, "The Timeline bundle does not target Android.")
    objects = _objects(cab)
    timing = _track_witness(cab, objects)
    binding = cab.objects[BINDINGS]
    require(binding.type.name == "MonoBehaviour", "The binding object has the wrong Unity type.")
    tree = binding.read_typetree(check_read=True)
    slot = _binding_slot(tree)
    require(slot["bindObjectPath"] == OLD_TARGET, "The R4 stage binding path differs.")
    original = binding.get_raw_data()
    require(_serialized(binding, tree) == original, "The original binding typetree did not round-trip exactly.")
    old = _aligned_string(OLD_TARGET, binding.reader.endian)
    new = _aligned_string(NEW_TARGET, binding.reader.endian)
    require(original.count(old) == 1, "The original binding path is not uniquely serialized.")
    slot["bindObjectPath"] = NEW_TARGET
    revised = _serialized(binding, tree)
    require(revised == original.replace(old, new, 1), "Serializing the binding changed bytes outside its path.")
    binding.save_typetree(tree)
    result = bundle.save(packer="original")

    _, reopened, copied_resources = _bundle(result)
    new_objects = _objects(reopened)
    require(copied_resources == resources and objects.keys() == new_objects.keys(),
            "Reopening changed the Timeline resources or object inventory.")
    changed = [key for key in objects if objects[key] != new_objects[key]]
    require(changed == [BINDINGS] and reopened.objects[BINDINGS].get_raw_data() == revised
            and reopened.objects[BINDINGS].read_typetree(check_read=True) == tree,
            "Reopening changed another object or did not retain the exact stage binding.")
    return result, {"bindingPathId": BINDINGS, "playableAssetPath": TRACK_PATH, "before": OLD_TARGET,
                    "after": NEW_TARGET, "unchangedObjectPayloads": len(objects) - len(changed),
                    "resourceBytesIdentical": True, **timing}


def _read_timeline(path):
    with _archive(path, expected_sha256=R4_SHA256) as archive:
        package = _read_package(archive)
        profile = package.profiles["standalone"]
        snapshot, _, _ = _catalog(archive, package, "standalone", profile)
        catalogs = snapshot["catalogs"]
        asset, = _rows(catalogs["masterdata.db"], "m_live_3d_asset")
        row, = (row for row in _rows(catalogs["asset_a_en.db"], "live_timeline")
                if row["asset_path"] == asset["timeline"])
        content = profile.files["static/" + row["pack_name"]]
        require(content.sha256 == R4_PAYLOAD_SHA256 and content.bytes == row["size"]
                and (row["head"], row["key1"], row["key2"]) == (0, 0, 0),
                "The standalone profile does not identify the exact encrypted R4 Timeline.")
        data = bytearray()
        _copy_verified(archive, "payload/" + content.sha256, content, data.extend)
        return encrypt_bytes(data)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True, help="New private directory for the encrypted Timeline")
    args = parser.parse_args()
    result, details = retarget(_read_timeline(args.archive))
    encrypted = encrypt_bytes(result)
    require(encrypt_bytes(encrypted) == result, "The revised Timeline failed its encryption round-trip.")
    receipt = {"r4PackageSha256": R4_SHA256, "r4TimelineSha256": R4_TIMELINE_SHA256,
               "plainSha256": sha256(result).hexdigest(), "encryptedSha256": sha256(encrypted).hexdigest(),
               "encryptedBytes": len(encrypted), **details}
    os.umask(0o077)
    args.output.mkdir(mode=0o700)
    with (args.output / "standalone.timeline.enc").open("xb") as stream:
        stream.write(encrypted)
    (args.output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=2))


if __name__ == "__main__":
    main()
