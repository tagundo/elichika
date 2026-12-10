"""Disconnect the donor effects from the source-stage 0540 Android package."""

import argparse
from hashlib import sha256
import json
from pathlib import Path

from build_sifac_0540_native_ambient import ANDROID_CATALOGS, RevisionSource, _managed_bundle, _managed_row, _replace_pack, _write_revision
from build_sifac_0540_shared_lighting import STOCK_MODEL_PACK
from live_install_core import encrypt_bytes
from mv_studio_manage import _package_version
from prepare_sifac_0540_body_audio import check
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows
from strip_0540_donor_effect_tracks import strip_0540_donor_effect_tracks


SOURCE = RevisionSource(
    "4b33da120dfacf2890a1d4f441fc0248fac407d48c400f68d3ec804c7c04e338",
    {
        "editor": ("912092bd4072b3fa1dc76f13aec1016037e2166c027f2b8a1f057873715ffd83", 20, 12),
        "standalone": ("a0092cdcc3683074412b8a7037fb47d2258f225a4ebfcb28bc59ede8c63ec0fe", 18, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
COMPATIBLE_SOURCE = RevisionSource(
    "7bfd9aaf2f6f8e59fe34957a92bf6a675d1d18f454053bf04411d30f36aad96e",
    {
        "editor": ("14efccefd10100bc16112cd6b517f2c41cbe69ef08bdb1e34bdd4fd8cb2e960f", 21, 12),
        "standalone": ("a52f8ff29180ba51a51c35b4a7237d619fc6626741b08db46901e724746b2308", 19, 12),
    },
    STOCK_MODEL_PACK, (0, 0), False,
)
TIMELINES = {
    "editor": ("6842da74", "mvstudio_cf1f5a8ba3b0d356_93bd9163b5b5"),
    "standalone": ("2bbd7694", "mvstudio_a513adf6ea032dd1_ae584ca03924"),
}
COMPATIBLE_TIMELINES = {
    "editor": ("6842da74", "mvstudio_830e737211e99b08_82fc44addf40"),
    "standalone": ("2bbd7694", "mvstudio_80ed06dbad70a8b5_28eec2c4b6cf"),
}
DONOR_EFFECT = "`fg"
DONOR_PACKS = {"a": ("delkx5", 1401125), "i": ("4xjg4s", 1402672)}
LIVE_PACKAGE = "live:9300001"


def _replace_effect(catalogs, effect, payloads):
    def rebind(asset):
        check(asset["id"] == 9300001 and asset["stage_effect_asset_path"] == DONOR_EFFECT,
              "Choose the 0540 asset with the original donor effect binding.")
        asset["stage_effect_asset_path"] = effect

    _replace_rows(catalogs["masterdata.db"], "m_live_3d_asset", rebind)
    changed = []
    for name, tables in catalogs.items():
        if not name.startswith("asset_"):
            continue
        platform = name.split("_")[1]
        old_name, old_size = DONOR_PACKS[platform]
        removed = {"package_key": LIVE_PACKAGE, "pack_name": old_name, "file_size": old_size,
                   "metapack_name": None, "metapack_offset": 0, "category": 0}
        mapping = tables["m_asset_package_mapping"]
        previous = [None, [removed[column] for column in mapping["columns"]]]
        check(mapping["rows"].count(previous) == 1, "The donor stage effects have unexpected package ownership.")
        mapping["rows"].remove(previous)
        pack_name, data = payloads[platform]
        mapped = {**removed, "pack_name": pack_name, "file_size": len(data)}
        mapping["rows"].append([None, [mapped[column] for column in mapping["columns"]]])
        pack = tables["m_asset_pack"]
        check(pack["columns"] == ["pack_name", "auto_delete"] and "stage_effect" not in tables,
              "The source catalog already declares native stage effect ownership.")
        pack["rows"].append([None, [pack_name, 0]])
        tables["stage_effect"] = {"columns": ["asset_path", "pack_name", "head", "size", "key1", "key2"],
                                  "primaryKey": ["asset_path"],
                                  "rows": [[None, [effect, pack_name, 0, len(data), 0, 0]]]}
        owned = [row for row in _rows(tables, "m_asset_package_mapping") if row["package_key"] == LIVE_PACKAGE]

        def update(header):
            if header["package_key"] == LIVE_PACKAGE:
                header.update(version=_package_version(owned), pack_num=len(owned))

        _replace_rows(tables, "m_asset_package", update)
        changed.append(name)
    return changed


def build(archive, output, *, effects=None, legacy=False):
    check(legacy and effects is None or not legacy and effects is not None and effects.keys() == {"a", "i"},
          "Choose either both platform stage effect prefabs or the existing app compatibility mode.")
    if legacy:
        from hide_0540_donor_effect_branches import hide_0540_donor_effect_branches
    else:
        from neutral_0540_stage_effect import build_neutral_stage_effect

        prefab = {platform: build_neutral_stage_effect(raw) for platform, raw in effects.items()}
        encrypted_effects = {platform: encrypt_bytes(value[0]) for platform, value in prefab.items()}
        key_suffix = sha256(prefab["a"][0] + prefab["i"][0]).hexdigest()[:16]
        effect = f"mvstagefx_{key_suffix}"
    source, timelines = (SOURCE, TIMELINES) if legacy else (COMPATIBLE_SOURCE, COMPATIBLE_TIMELINES)

    def rewrite(base, profile, delta, target, _manifest):
        catalogs = delta["catalogs"]
        master = catalogs["masterdata.db"]
        key, original = timelines[target]
        row = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", key)
        live, = _rows(master, "m_live_3d_asset")
        check(live["timeline"] == key and row["pack_name"] == original,
              "The source 0540 timeline no longer matches the verified catalog.")
        raw = _managed_bundle(base, profile, row)
        timeline, receipt = strip_0540_donor_effect_tracks(raw, target, keep_suppression=legacy)
        if legacy:
            timeline, suppression = hide_0540_donor_effect_branches(timeline, target)
            receipt.update(suppression)
            receipt["timelineSha256"] = sha256(timeline).hexdigest()
        encrypted = encrypt_bytes(timeline)
        replacement = _new_pack(target, original, encrypted)
        for catalog in ANDROID_CATALOGS:
            check(_replace_pack(catalogs[catalog], "live_timeline", key, original, replacement,
                                len(encrypted)) == [LIVE_PACKAGE], "The 0540 timeline has an unexpected owner.")
        files = {f"static/{original}": (f"static/{replacement}", encrypted)}
        payloads = {}
        if not legacy:
            payloads = {platform: (_new_pack(target, effect, data), data) for platform, data in encrypted_effects.items()}
            changed = _replace_effect(catalogs, effect, payloads)
            for name, data in payloads.values():
                path = f"static/{name}"
                files[path] = (path, data)
            receipt.update(stageEffect=effect, removedStageEffect=DONOR_EFFECT, effectCatalogs=changed,
                           effectPrefabs={platform: value[1] for platform, value in prefab.items()})

        def revise(song):
            owned = json.loads(song["owned"])
            check(owned["packs"].get(original) == row["size"] and replacement not in owned["packs"]
                  and owned["content"]["android"] == sha256(raw).hexdigest(),
                  "The installed 0540 timeline is outside the registered MV package.")
            del owned["packs"][original]
            owned["packs"][replacement] = len(encrypted)
            for name, data in payloads.values():
                check(name not in owned["packs"], "The neutral stage effect would replace a registered asset.")
                owned["packs"][name] = len(data)
            if not legacy:
                owned["stageEffects"] = [effect]
            owned["content"]["android"] = receipt["timelineSha256"]
            fingerprints = json.loads(song["fingerprints"] or "{}")
            fingerprints.pop("android", None)
            song.update(owned=_json(owned).decode(), fingerprints=_json(fingerprints).decode(),
                        revision=song["revision"] + 1)

        _replace_rows(master, "_elichika_mv_studio_song", revise)
        return files, receipt

    android_tables = {"live_timeline"} if legacy else {"live_timeline", "stage_effect"}
    ios_tables = () if legacy else {"m_asset_pack", "m_asset_package", "m_asset_package_mapping", "stage_effect"}
    return _write_revision(archive, output, source, rewrite, dict.fromkeys(source.catalogs, android_tables),
                           retain_latest_predecessors=tuple(source.catalogs), allowed_master=() if legacy else {"m_live_3d_asset"},
                           allowed_ios=ios_tables, allow_added_payloads=not legacy)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--android-effect", type=Path, help="Verified decrypted stock Android stage effect prefab.")
    parser.add_argument("--ios-effect", type=Path, help="Verified decrypted stock iOS stage effect prefab.")
    parser.add_argument("--legacy", action="store_true", help="Keep the donor prefab and deactivate its native effect objects.")
    args = parser.parse_args()
    if args.legacy == bool(args.android_effect or args.ios_effect) or bool(args.android_effect) != bool(args.ios_effect):
        parser.error("choose --legacy or supply both --android-effect and --ios-effect")
    effects = None if args.legacy else {"a": args.android_effect.read_bytes(), "i": args.ios_effect.read_bytes()}
    print(json.dumps(build(args.archive, args.output, effects=effects, legacy=args.legacy), ensure_ascii=False))


if __name__ == "__main__":
    main()
