"""Patch the ten small-I clips in the exact 0540 donor's two Android timelines."""

import argparse
from hashlib import sha256
import json
from math import isclose
import os
from pathlib import Path
from struct import pack
import sys

import UnityPy
from UnityPy.helpers.TypeTreeHelper import write_typetree
from UnityPy.streams import EndianBinaryReader, EndianBinaryWriter

from llas_asset_extractor import FIXED_KEY0, decrypt_section
from mv_song_pack import _archive, _catalog, _copy_verified, _read_package


ARCHIVE_SHA256 = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"
TIMELINE_CAB = "CAB-2b0f3449d98ea2679bdee5e841dc2315"
MEMBER_BINDING = "/EntryPoint/Live/Members/Member1"
SMALL_I_FRAMES = (1602, 1638, 1647, 2025, 4716, 5400, 5499, 5535, 5688, 5787)


def _require(value, message):
    if not value:
        raise ValueError(message)


def _bundle(raw):
    bundle = UnityPy.load(raw).file
    _require(bundle.signature == "UnityFS" and bundle.version == 6
             and list(bundle.files) == [TIMELINE_CAB, TIMELINE_CAB + ".resS"],
             "The donor does not have the expected UnityFS timeline layout.")
    return bundle, bundle.files[TIMELINE_CAB], bundle.files[TIMELINE_CAB + ".resS"].bytes


def _track(parse_timeline, raw):
    tracks = parse_timeline(raw, "0540")["tracks"]
    matches = [track for track in tracks if track["kind"] == "mouth" and track["binding"] == MEMBER_BINDING]
    _require(len(matches) == 1, "The donor does not have exactly one Nico lip-sync track.")
    return matches[0]


def _positive(track):
    active = [event for event in track["events"] if event["duration"] > 0 and event["values"].get("weight", 0) > 0]
    _require(len(active) == 208, "The donor does not have all 208 Nico mouth cues.")
    return active


def _frame(seconds):
    frame = seconds * 60
    rounded = round(frame)
    _require(isclose(frame, rounded, rel_tol=0, abs_tol=1e-6), "A Nico cue is outside its expected source frame grid.")
    return rounded


def _serialized(obj, tree):
    writer = EndianBinaryWriter(endian=obj.reader.endian)
    write_typetree(tree, obj._get_typetree_node(), writer, assetsfile=obj.assets_file)
    return writer.bytes


def _clip_edits(cab, track):
    cues = [event for event in _positive(track) if event["values"].get("index") == 14]
    _require(tuple(_frame(event["start"]) for event in cues) == SMALL_I_FRAMES
             and all(_frame(event["duration"]) == 9 for event in cues),
             "The donor's ten small-I cues do not match the source frames.")
    track_id = track["id"]
    cabinet, path_id = track_id.rsplit(":", 1)
    _require(cabinet == TIMELINE_CAB.lower(), "The mouth track is not local to the timeline CAB.")
    clips = cab.objects[int(path_id)].read_typetree(check_read=True)["m_Clips"]
    edits = {}
    for cue in cues:
        identity, ordinal = cue["id"].rsplit(":", 1)
        _require(identity == track_id and cue["values"].get("playableClass") == "MemberLipSyncClip",
                 "A small-I cue does not use the native lip playable.")
        pointer = clips[int(ordinal)]["m_Asset"]
        path_id = pointer["m_PathID"]
        _require(pointer["m_FileID"] == 0 and path_id not in edits, "A small-I object is shared or external.")
        obj = cab.objects[path_id]
        _require(obj.type.name == "MonoBehaviour", "A small-I object has the wrong Unity type.")
        tree = obj.read_typetree(check_read=True)
        script = tree["m_Script"]
        _require(script["m_FileID"] == 0 and tree["index"] == 14 and type(tree["index"]) is int
                 and tree["weight"] == 1.0 and tree["paramName"] == "a", "A small-I playable has an unexpected ABI.")
        code = cab.objects[script["m_PathID"]]
        _require(code.type.name == "MonoScript" and code.read_typetree(check_read=True)["m_ClassName"] == "MemberLipSyncClip",
                 "The typed small-I playable is not MemberLipSyncClip.")

        original = obj.get_raw_data()
        revised = _serialized(obj, {**tree, "index": 2})
        _require(_serialized(obj, tree) == original and len(revised) == len(original),
                 "The lip playable did not round-trip at its exact serialized length.")
        changes = [i for i, (before, after) in enumerate(zip(original, revised)) if before != after]
        _require(len(changes) == 1, "The lip edit changed more than its index byte.")
        position, = changes
        endian = obj.reader.endian
        field = position if endian == "<" else position - 3
        _require(original[field:field + 4] == pack(endian + "i", 14)
                 and revised[field:field + 4] == pack(endian + "i", 2),
                 "The lip edit is not exactly one serialized AnimationIndex.")
        edits[path_id] = (obj.byte_start + position, revised[position], cue["id"])
    return edits


def _layout(cab):
    return [(obj.path_id, obj.type_id, obj.byte_start, obj.byte_size) for obj in cab.objects.values()]


def patch_timeline(raw, parse_timeline):
    bundle, cab, resources = _bundle(raw)
    track = _track(parse_timeline, raw)
    edits = _clip_edits(cab, track)
    image = bytearray(cab.reader.bytes)
    for offset, value, _ in edits.values():
        _require(image[offset] == 14, "The expected index byte moved in the donor CAB.")
        image[offset] = value
    layout = _layout(cab)
    # Provide an already serialized CAB, so the UnityFS writer cannot move any objects.
    replacement = EndianBinaryReader(bytes(image))
    replacement.flags = cab.flags
    bundle.files[TIMELINE_CAB] = replacement
    revised = bundle.save(packer="original")
    _, reopened, reopened_resources = _bundle(revised)
    _require(reopened.reader.bytes == image and reopened_resources == resources and _layout(reopened) == layout,
             "The reopened bundle moved an object or changed another byte of serialized data.")

    selected = {event for _, _, event in edits.values()}
    candidates = _positive(_track(parse_timeline, revised))
    for before, after in zip(_positive(track), candidates):
        want_index = 2 if before["id"] in selected else before["values"]["index"]
        _require(after["id"] == before["id"] and after["start"] == before["start"]
                 and after["duration"] == before["duration"]
                 and after["values"] == {**before["values"], "index": want_index},
                 "The reopened mouth track changed values other than the selected indices.")
    return revised, sorted(edits)


def _new_rows(tables, name):
    table = tables[name]
    return (dict(zip(table["columns"], after)) for before, after in table["rows"] if before is None)


def _profile(archive, package, target, parse_timeline):
    profile = package.profiles[target]
    catalog, _, _ = _catalog(archive, package, target, profile)
    tables = catalog["catalogs"]
    asset, = _new_rows(tables["masterdata.db"], "m_live_3d_asset")
    row, = [row for row in _new_rows(tables["asset_a_en.db"], "live_timeline") if row["asset_path"] == asset["timeline"]]
    original = profile.files["static/" + row["pack_name"]]
    _require(row["head"] == 0 and row["size"] == original.bytes and row["key1"] == row["key2"] == 0,
             "The donor timeline is not a standalone encrypted pack section.")
    encrypted = bytearray()
    _copy_verified(archive, "payload/" + original.sha256, original, encrypted.extend)
    decrypt_section(encrypted, FIXED_KEY0, row["key1"], row["key2"])
    raw = bytes(encrypted)
    revised, changed = patch_timeline(raw, parse_timeline)
    encrypted = bytearray(revised)
    decrypt_section(encrypted, FIXED_KEY0, row["key1"], row["key2"])
    reopened = bytearray(encrypted)
    decrypt_section(reopened, FIXED_KEY0, row["key1"], row["key2"])
    _require(reopened == revised, "The revised timeline did not round-trip through catalog encryption.")
    return encrypted, {
        "previousCatalogSha256": profile.catalog.sha256, "previousTimeline": row,
        "previousPayloadSha256": original.sha256, "previousPlainSha256": sha256(raw).hexdigest(),
        "payloadFile": target + ".timeline.enc", "payloadBytes": len(encrypted),
        "payloadSha256": sha256(encrypted).hexdigest(), "plainSha256": sha256(revised).hexdigest(),
        "changedPathIds": changed,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True, help="Exact privately supplied .7 SIFAC-0540.sifasmv")
    parser.add_argument("--output", type=Path, required=True, help="A new private workspace directory")
    parser.add_argument("--modtools", type=Path, required=True, help="The local ModTools checkout paired with the APK")
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    from webtools.core.mv_studio_timeline import parse_timeline

    with _archive(args.archive, ARCHIVE_SHA256) as archive:
        package = _read_package(archive)
        _require((package.live_id, package.asset_id, package.region) == (93000, 9300001, "gl")
                 and set(package.profiles) == {"editor", "standalone"}, "The archived profiles are not the exact 0540 donor.")
        patched = {target: _profile(archive, package, target, parse_timeline) for target in ("editor", "standalone")}

    os.umask(0o077)
    args.output.mkdir(mode=0o700)
    receipt = {"archiveSha256": ARCHIVE_SHA256, "profiles": {}}
    for target, (encrypted, evidence) in patched.items():
        path = args.output / evidence["payloadFile"]
        with path.open("xb") as output:
            output.write(encrypted)
        _require(sha256(path.read_bytes()).hexdigest() == evidence["payloadSha256"], "The staged file did not match its digest.")
        receipt["profiles"][target] = evidence
    (args.output / "receipt.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
