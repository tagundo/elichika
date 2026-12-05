"""Verify a live native accessory observation against a private registration receipt."""

import re


_SEGMENT = r"[A-Za-z0-9_.-]{1,64}"
_PATH = rf"{_SEGMENT}(?:/{_SEGMENT}){{0,31}}"
_OBSERVATION = re.compile(
    rf"\bOriginal member prop asset=([1-9]\d*) member=([1-9]\d*) keyHex=([0-9a-f]{{2,126}}) "
    rf"timeMS=(\d+) handMM=(-?\d+,-?\d+,-?\d+) socket=({_PATH}) draws=([^\s]+)"
)
_MERGED = re.compile(
    rf"\bOriginal merged member prop asset=([1-9]\d*) member=([1-9]\d*) keyHex=([0-9a-f]{{2,126}}) "
    rf"timeMS=(\d+) handMM=(-?\d+,-?\d+,-?\d+) socket=({_PATH}) materials=([^\s]+)"
)
_SUBMESH = re.compile(r"([A-Za-z0-9_]+):([1-9]\d*):([1-9]\d*):([1-9]\d*):([01]):(\d+)x(\d+)")
_DRAW = re.compile(rf"({_PATH}):([1-9]\d*):([1-9]\d*):(\d+):([01]):([01]):(\d+x\d+(?:\+\d+x\d+)*)")


def _draws(value):
    observed = {}
    for record in value.split(","):
        match = _DRAW.fullmatch(record)
        if match is None or match[1] in observed:
            return {}
        path, vertices, triangles, bones, enabled, visible, sizes = match.groups()
        observed[path] = {"shape": (int(vertices), int(triangles), int(bones),
                                   tuple(tuple(map(int, size.split("x"))) for size in sizes.split("+"))),
                          "enabled": enabled == "1", "anyCameraVisible": visible == "1"}
    return observed


def verify_live_member_prop(log, receipt):
    """Require the selected hand and every prepared renderer in one live sample."""
    expected = {row["path"]: (row["vertices"], row["triangles"], len(row["skinBones"]),
                              tuple(tuple(material["size"]) for material in row["materials"]))
                for row in receipt["draws"]}
    if not expected or len(expected) != len(receipt["draws"]):
        raise ValueError("The native member prop receipt has an invalid renderer inventory")
    identity = (str(receipt["assetId"]), str(receipt["memberId"]), receipt["propKey"].encode("ascii").hex())
    socket = receipt["coverage"]["binding"]["bone"]
    samples, all_visible = set(), 0
    for asset, member, key, time, hand, path, draw_records in _OBSERVATION.findall(log):
        if (asset, member, key) != identity or path != socket:
            continue
        draws = _draws(draw_records)
        if draws.keys() != expected.keys() or any(not row["enabled"] or row["shape"] != expected[name]
                                                  for name, row in draws.items()):
            continue
        position = tuple(map(int, hand.split(",")))
        frame = (int(time), position)
        if frame in samples or max(map(abs, position)) > 10_000_000:
            continue
        samples.add(frame)
        all_visible += all(draw["anyCameraVisible"] for draw in draws.values())
    if not samples:
        return _verify_merged(log, receipt, identity, socket)
    return {"nativeRendererCount": len(expected), "nativeHandAttachmentVerified": True,
            "nativeHandTransformSamples": len(samples), "nativeHandMoved": len({position for _, position in samples}) > 1,
            "allRenderersUnityVisibleSamples": all_visible}



def _verify_merged(log, receipt, identity, socket):
    expected = {row["materials"][0]["name"]: (row["triangles"] * 3, row["vertices"], len(row["skinBones"]),
                tuple(row["materials"][0]["size"])) for row in receipt["draws"] if len(row["materials"]) == 1}
    samples, all_visible, observed_slots = set(), 0, 0
    for asset, member, key, time, hand, path, material_records in _MERGED.findall(log):
        if (asset, member, key) != identity or path != socket or len(expected) != len(receipt["draws"]):
            continue
        submeshes = {}
        for record in material_records.split(","):
            match = _SUBMESH.fullmatch(record)
            if match is None:
                break
            name, indices, vertices, bones, visible, width, height = match.groups()
            submeshes.setdefault(name, []).append(
                (int(indices), int(vertices), int(bones), visible == "1", (int(width), int(height))))
        else:
            if submeshes.keys() != expected.keys():
                continue
            # Unity may partition one source skin into several GPU draws
            # with fewer bones, duplicating vertices at partition boundaries.
            if not all(
                sum(row[0] for row in parts) == expected[name][0]
                and sum(row[1] for row in parts) >= expected[name][1]
                and sum(row[2] for row in parts) >= expected[name][2]
                and all(row[4] == expected[name][3] for row in parts)
                for name, parts in submeshes.items()
            ):
                continue
            frame = (int(time), tuple(map(int, hand.split(","))))
            if frame in samples:
                continue
            samples.add(frame)
            all_visible += all(row[3] for parts in submeshes.values() for row in parts)
            observed_slots = max(observed_slots, sum(len(parts) for parts in submeshes.values()))
    if not samples:
        raise RuntimeError("The native member prop did not resolve its material slots and skin joints on the calibrated hand")
    return {"sourceMaterialSlots": len(expected), "nativeMaterialSubmeshCount": observed_slots,
            "nativeHandAttachmentVerified": True, "nativeHandTransformSamples": len(samples), "nativeHandMoved": len({position for _, position in samples}) > 1,
            "allMaterialSubmeshesUnityVisibleSamples": all_visible}
