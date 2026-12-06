"""Replace the inherited flare Timeline in the 0540 Android editor pack."""

import argparse
import gc
from hashlib import sha256
import json
from pathlib import Path

from build_sifac_0540_native_ambient import (
    ANDROID_CATALOGS, RevisionSource, _managed_bundle, _managed_row, _replace_pack, _write_revision,
)
from live_install_core import encrypt_bytes
from patch_sifac_0540_post import _OVERLAY_GROUP, remove_donor_overlay_track
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows


SOURCE = RevisionSource(
    "0f4e0af7883b870fa5015929dd44ea612c1f58ca8627bf901770abe43578a083",
    {
        "editor": ("b546b23084bcdd1591af9dc8559c9847a21923cd603d1f1d2aab4a42c3b8b653", 12, 11),
        "standalone": ("155de2961a720c0c6ce1d0e2058aded10ad4bd541690f9516d3721ac2ed5934d", 14, 12),
    },
    "mvstudio_e98d505cd5754a96_dd98cc8f99a1", (0, 0), False,
)
TIMELINE_KEY = "6842da74"
TIMELINE_PACK = "mvstudio_a433bc3e6102c47f_f853a89d2747"
TIMELINE_SHA256 = "9d0cc9d01a089c744a7a4a6c437f4fa97996ef461321e4e2b175aec66a39c23c"


def _fingerprints(environment):
    objects = {(obj.assets_file.name, obj.path_id): (obj.type.name, sha256(obj.get_raw_data()).digest())
               for obj in environment.objects}
    streams = {name: sha256(file.bytes).digest() for name, file in environment.file.files.items()
               if not hasattr(file, "objects")}
    return objects, streams


def patch_timeline(raw):
    import UnityPy

    check(sha256(raw).hexdigest() == TIMELINE_SHA256, "Choose the verified 0540 G editor Timeline.")
    source = UnityPy.load(raw)
    original, streams = _fingerprints(source)
    objects = {obj.path_id: obj for obj in source.objects}
    check(remove_donor_overlay_track(objects), "The verified 0540 editor overlay was not connected.")
    group = (objects[_OVERLAY_GROUP].assets_file.name, _OVERLAY_GROUP)
    output = source.file.save(packer="lz4")
    del objects, source
    gc.collect()

    verified = UnityPy.load(output)
    revised, final_streams = _fingerprints(verified)
    check(revised.keys() == original.keys() and final_streams == streams and
          [key for key, digest in original.items() if revised[key] != digest] == [group],
          "An unrelated Timeline object or stream changed while disconnecting the overlay.")
    objects = {obj.path_id: obj for obj in verified.objects}
    check(not remove_donor_overlay_track(objects), "The 0540 overlay group still contains its donor track.")
    return output, {"detachedOverlayGroup": _OVERLAY_GROUP, "unchangedTimelineObjects": len(original) - 1,
                    "unchangedTimelineStreams": len(streams), "timelineSha256": sha256(output).hexdigest()}


def _rewrite(base, profile, delta, target, _manifest):
    if target != "editor":
        return {}, {}
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    live, = _rows(master, "m_live_3d_asset")
    row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", TIMELINE_KEY)
    check(live["id"] == 9300001 and live["timeline"] == TIMELINE_KEY and row["pack_name"] == TIMELINE_PACK,
          "The verified 0540 editor Timeline no longer matches its catalog.")
    output, receipt = patch_timeline(_managed_bundle(base, profile, row))
    encrypted = encrypt_bytes(output)
    replacement = _new_pack(target, TIMELINE_PACK, encrypted)
    for filename in ANDROID_CATALOGS:
        check(_replace_pack(catalogs[filename], "live_timeline", TIMELINE_KEY, TIMELINE_PACK, replacement,
                            len(encrypted)) == ["live:9300001"], "The 0540 editor Timeline has an unexpected owner.")

    def revise(song):
        owned = json.loads(song["owned"])
        check(owned["packs"].get(TIMELINE_PACK) == row["size"] and replacement not in owned["packs"]
              and owned["content"]["android"] == TIMELINE_SHA256,
              "The 0540 registry does not own the verified editor Timeline.")
        del owned["packs"][TIMELINE_PACK]
        owned["packs"][replacement] = len(encrypted)
        owned["content"]["android"] = receipt["timelineSha256"]
        song["owned"] = _json(owned).decode()
        fingerprints = json.loads(song["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        song["fingerprints"] = _json(fingerprints).decode()
        song["revision"] += 1

    _replace_rows(master, "_elichika_mv_studio_song", revise)
    return {f"static/{TIMELINE_PACK}": (f"static/{replacement}", encrypted)}, receipt


def build(archive, output):
    return _write_revision(archive, output, SOURCE, _rewrite, {"editor": {"live_timeline"}, "standalone": set()})


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    print(json.dumps(build(args.archive, args.output), ensure_ascii=False))


if __name__ == "__main__":
    main()
