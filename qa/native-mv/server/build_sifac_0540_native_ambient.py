"""Revise the installed 0540 pack with native stock Nico materials and performer lighting."""

import argparse
from dataclasses import dataclass
from hashlib import sha256
import json
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from build_mv_song_pack import REPO, _verify_written
from adminui.addon_files import _rename_no_replace
from live_install_core import encrypt_bytes
from mv_song_catalog_delta import MAX_PREDECESSORS, validate_delta
from mv_song_pack import _archive, _copy_verified, _json as _archive_json, _read_package, describe
from mv_studio_manage import _package_version
from prepare_sifac_0540_body_audio import NICO_CAB, NICO_MODEL, check
from revise_sifac_0540_pack import (
    _catalog_revision, _descriptor, _entry, _json, _new_pack, _previous_catalogs, _replace_rows, _rows,
    _write_previous,
)
from sifac_pack_gate import require_song_pack_gate


EXPANDED_D = "9578b0780407db9856985c5662cf80ef4ac933f9025ffdaae45a2dad2379d7d4"
D_MODEL_PACK = "mvstudio_801f8faf63653ca2_15766da37d7f"
D_CATALOGS = {
    "editor": ("f36af084d82b1d077fd373953784520e22311d1635d463c7d70e0fcf63c49f3c", 9, 8),
    "standalone": ("39b0fd07e6b4f354ce67fba558411c7b13f51eb3dc9e21c9cb187097595c2340", 11, 9),
}
MODEL_KEY = "elichika_mv_suit_93000_1"
SUIT_ID = 1000930001
SLOT = 1
ANDROID_CATALOGS = tuple(f"asset_a_{locale}.db" for locale in ("en", "ko", "zh"))
_MEMBER_SHADER = (1, 8291131735116688333)


@dataclass(frozen=True)
class RevisionSource:
    archive_sha256: str
    catalogs: dict
    model_pack: str
    detach_counts: tuple[int, int]
    directional_as_ambient: bool


D_SOURCE = RevisionSource(EXPANDED_D, D_CATALOGS, D_MODEL_PACK, (3, 105), True)


def _model_shader_pointers(raw):
    import UnityPy

    asset, = UnityPy.load(raw).assets
    check(int(asset.target_platform) == 13 and not any(obj.type.name == "Shader" for obj in asset.objects.values()),
          "The native Nico model must use only the stock external shaders.")
    pointers = {}
    for obj in asset.objects.values():
        if obj.type.name == "Material":
            material = obj.read_typetree(check_read=True)
            link = material["m_Shader"]
            pointers[material["m_Name"]] = (link["m_FileID"], link["m_PathID"])
    check(all(pointers.get(f"ch0009_co0011_{part}") == _MEMBER_SHADER for part in ("head", "body")),
          "The native Nico face and body must point at the original AS/Member wrapper.")
    return asset.name, pointers


def prepare_stock_model(raw):
    from costume_clone_assets import isolate_bundle
    from webtools.core.bundle_identity import verify_identity_only

    check(sha256(raw).hexdigest() == NICO_MODEL[2], "Choose the pinned stock GL Android Nico outfit bundle.")
    source_cab, source_pointers = _model_shader_pointers(raw)
    namespace = f"{MODEL_KEY}_native_ambient"
    model = isolate_bundle(raw, namespace)
    proof = verify_identity_only(raw, model, namespace)
    model_cab, model_pointers = _model_shader_pointers(model)
    check(source_cab == NICO_CAB and model_cab != source_cab and source_pointers == model_pointers,
          "The private Nico model did not preserve every stock material shader pointer.")
    return model, {**proof, "stockMaterialShaderPointers": model_pointers, "suitId": SUIT_ID, "modelKey": MODEL_KEY}


def _managed_row(tables, table, key):
    row, = (row for row in _rows(tables, table) if row["asset_path"] == key)
    check((row["head"], row["key1"], row["key2"]) == (0, 0, 0),
          "The replacement must target a whole-file managed Android pack.")
    return row


def _replace_pack(tables, table, key, before, replacement, size):
    old = _managed_row(tables, table, key)
    check(old["pack_name"] == before and sum(row["pack_name"] == before for row in _rows(tables, "m_asset_pack")) == 1,
          "The expected owned pack differs between Android catalogs.")
    # Ensure the name being retired does not carry a second managed asset section.
    for name, pack_columns in (("member_model", ("pack_name",)), ("stage", ("pack_name",)),
                               ("live_timeline", ("pack_name",)), ("live_prop_skeleton", ("pack_name",)),
                               ("m_asset_sound", ("acb_pack_name", "awb_pack_name"))):
        for record in _rows(tables, name) if name in tables else ():
            if any(record.get(column) == before for column in pack_columns):
                check(name == table and record["asset_path"] == key, "The old pack is shared by another Android asset.")
    _replace_rows(tables, table, lambda row: row.update(pack_name=replacement, size=size)
                  if row["asset_path"] == key else None)
    _replace_rows(tables, "m_asset_pack", lambda row: row.update(pack_name=replacement)
                  if row["pack_name"] == before else None)
    mappings = _rows(tables, "m_asset_package_mapping")
    packages = {row["package_key"] for row in mappings if row["pack_name"] == before}
    check(packages and (table != "member_model" or packages == {f"suit:{SUIT_ID}"}),
          "The replacement has an unexpected set of owning Android packages.")
    _replace_rows(tables, "m_asset_package_mapping", lambda row: row.update(pack_name=replacement, file_size=size)
                  if row["pack_name"] == before else None)
    mappings = _rows(tables, "m_asset_package_mapping")
    _replace_rows(tables, "m_asset_package", lambda row: row.update(version=_package_version(
        [mapping for mapping in mappings if mapping["package_key"] == row["package_key"]]))
        if row["package_key"] in packages else None)
    return sorted(packages)


def _payload_bytes(base, profile, path):
    content = profile.files[path]
    data = bytearray()
    _copy_verified(base, f"payload/{content.sha256}", content, data.extend)
    return bytes(data)


def _managed_bundle(base, profile, row):
    path = f"static/{row['pack_name']}"
    check(profile.files[path].bytes == row["size"], "The Android asset size differs from its manifest.")
    raw = encrypt_bytes(_payload_bytes(base, profile, path))
    check(raw.startswith(b"UnityFS\0"), "The managed Android asset is not a Unity asset bundle.")
    return raw


def _rewrite_profile(base, profile, delta, target, model, lighting_profile, duration, source):
    from sifac_member_lighting import apply_performer_lighting
    from sifac_performer_light_tracks import detach_borrowed_performer_lighting

    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    live, = _rows(master, "m_live_3d_asset")
    suit, = _rows(master, "m_suit")
    performer, = _rows(master, "m_live_member_mapping")
    check((live["id"], suit["id"], suit["model_asset_path"], performer["position"], performer["suit_master_id"]) ==
          (9300001, SUIT_ID, MODEL_KEY, SLOT, SUIT_ID), "The pack does not contain the known scoped Original outfit.")
    timeline_key = live["timeline"]
    timeline = _managed_row(catalogs[ANDROID_CATALOGS[0]], "live_timeline", timeline_key)
    detached, detached_proof = detach_borrowed_performer_lighting(_managed_bundle(base, profile, timeline))
    check((detached_proof["detachedTracks"], detached_proof["detachedClips"]) == source.detach_counts,
          "The 0540 donor lighting did not match the required detached state.")
    raw_timeline, lighting = apply_performer_lighting(detached, lighting_profile, duration, member_slots=(SLOT,),
                                                     directional_as_ambient=source.directional_as_ambient)
    folded = lighting.get("directionalAsAmbient", {}).get("applied", False)
    check(lighting["applied"] and lighting["tracks"] == 1 and folded == source.directional_as_ambient
          and raw_timeline != detached,
          "The revised native timeline must carry the source-derived performer ambient.")
    affected_packages = set()
    replacements = {}
    for table, key, old, encrypted, pack_scope in (
        ("live_timeline", timeline_key, timeline["pack_name"], encrypt_bytes(raw_timeline), target),
        ("member_model", MODEL_KEY, source.model_pack, model, "sifac-0540-native-model"),
    ):
        replacement = _new_pack(pack_scope, old, encrypted)
        check(replacement != old and f"static/{old}" in profile.files,
              "Expected a newly addressed replacement for each old Android payload.")
        for db in ANDROID_CATALOGS:
            affected_packages.update(_replace_pack(catalogs[db], table, key, old, replacement, len(encrypted)))
        replacements[old] = (replacement, encrypted)

    def revise(song):
        owned = json.loads(song["owned"])
        for old, (new, data) in replacements.items():
            check(old in owned["packs"], "The registered 0540 song does not own the retired pack.")
            del owned["packs"][old]
            owned["packs"][new] = len(data)
        owned["content"]["android"] = sha256(raw_timeline).hexdigest()
        song["owned"] = _json(owned).decode()
        fingerprints = json.loads(song["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        song["fingerprints"] = _json(fingerprints).decode()
        song["revision"] += 1

    _replace_rows(master, "_elichika_mv_studio_song", revise)
    files = {f"static/{old}": (f"static/{new}", data) for old, (new, data) in replacements.items()}
    return files, {"lighting": lighting, "detached": detached_proof, "timelineKey": timeline_key,
                   "timelineSha256": sha256(raw_timeline).hexdigest(), "packages": sorted(affected_packages)}


def _verify_catalog_scope(before, after, allowed_assets, *, allowed_master=(), allowed_ios=()):
    before, after = before["catalogs"], after["catalogs"]
    check(before.keys() == after.keys(), "The revised pack changed its supported catalog profiles.")
    allowed_android = allowed_assets | {"m_asset_pack", "m_asset_package", "m_asset_package_mapping"}
    for db, tables in before.items():
        allowed = allowed_android if db in ANDROID_CATALOGS else allowed_ios if db.startswith("asset_i_") else ()
        if db == "masterdata.db":
            allowed = {"_elichika_mv_studio_song", *allowed_master}
        check(tables.keys() <= after[db].keys() <= tables.keys() | set(allowed)
              and all(tables[name] == after[db][name] for name in tables if name not in allowed),
              f"The lighting revision unexpectedly changed an unrelated catalog table: {db}.")


def build_revision(archive_path, output, model, lighting_profile, source):
    check(model.startswith(b"UnityFS\0"), "Choose a verified plaintext Nico model bundle.")
    encrypted_model = encrypt_bytes(model)

    def rewrite(base, parsed, snapshot, target, manifest):
        return _rewrite_profile(base, parsed, snapshot, target, encrypted_model, lighting_profile,
                                manifest["durationSeconds"], source)

    return _write_revision(archive_path, output, source, rewrite,
                           {target: {"live_timeline", "member_model"} for target in source.catalogs})


def _write_revision(archive_path, output, source, rewrite, allowed_asset_tables, *, retain_latest_predecessors=(),
                    allowed_master=(), allowed_ios=(), allow_added_payloads=False):
    output = Path(output)
    output = output.parent.resolve(strict=True) / output.name
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with TemporaryDirectory(prefix=".0540-revision-", dir=output.parent) as temporary:
        staged = Path(temporary) / "song.sifasmv"
        profiles = {}
        with _archive(archive_path, source.archive_sha256) as base, ZipFile(staged, "x") as updated:
            package = _read_package(base)
            manifest = _archive_json(base.read("manifest.json"))
            check((package.live_id, package.asset_id, package.stage_id) == (93000, 9300001, 93000301)
                  and set(package.profiles) == set(source.catalogs), "Choose the full preceding 0540 pack.")
            included = set()
            for target, parsed in package.profiles.items():
                target_manifest = manifest["targets"][target]
                name = f"catalog/{target}.json"
                previous = base.read(name)
                check(_descriptor(previous) == target_manifest["catalog"], "The preceding catalog hash differs.")
                delta = _archive_json(previous)
                snapshot = _archive_json(previous)
                inherited = _previous_catalogs(base, target, parsed, snapshot)
                old_catalog, old_revision, old_history_count = source.catalogs[target]
                song, = _rows(snapshot["catalogs"]["masterdata.db"], "_elichika_mv_studio_song")
                check((sha256(previous).hexdigest(), song["revision"], len(inherited)) ==
                      (old_catalog, old_revision, old_history_count), "The input does not match the preceding catalog history.")
                replacements, receipt = rewrite(base, parsed, delta, target, manifest)
                _verify_catalog_scope(snapshot, delta, allowed_asset_tables[target], allowed_master=allowed_master,
                                      allowed_ios=allowed_ios)
                changed = bool(replacements) or delta != snapshot
                catalog = _json(delta) if changed else previous
                updated.writestr(_entry(name), catalog)
                target_manifest["catalog"] = _descriptor(catalog)
                history = [*inherited, previous] if changed else inherited
                if changed and target in retain_latest_predecessors and len(history) > MAX_PREDECESSORS:
                    # Imported histories can contain older catalogs appended out of revision order.
                    newest = set(sorted(history, key=lambda raw: _catalog_revision(_archive_json(raw)))[-MAX_PREDECESSORS:])
                    receipt = {**receipt, "retiredPreviousCatalogs": [_descriptor(raw) for raw in history if raw not in newest]}
                    history = [raw for raw in history if raw in newest]
                _write_previous(updated, target, target_manifest, history)
                files = target_manifest["files"]
                change_receipt, added_receipt = {}, {}
                for old, (new, data) in replacements.items():
                    if old in files:
                        check(old == new or new not in files, "A replacement conflicts with an existing 0540 payload.")
                        del files[old]
                        entries = change_receipt
                    else:
                        check(allow_added_payloads and old == new and new.startswith("static/"),
                              "An added 0540 payload must be an owned native static asset.")
                        entries = added_receipt
                    descriptor = files[new] = _descriptor(data)
                    member = f"payload/{descriptor['sha256']}"
                    if member not in included:
                        updated.writestr(_entry(member), data)
                        included.add(member)
                    entries[old] = {"path": new, **descriptor}
                validate_delta(delta, live_id=93000, asset_id=9300001,
                               pack_names={Path(path).name for path in files if path.startswith("static/")})
                unchanged = {path: content.sha256 for path, content in parsed.files.items() if path not in change_receipt}
                for path, content in parsed.files.items():
                    if path not in unchanged:
                        continue
                    check(files[path] == {"sha256": content.sha256, "bytes": content.bytes},
                          "The revised pack changed an unrelated payload descriptor.")
                    member = f"payload/{content.sha256}"
                    if member not in included:
                        with updated.open(_entry(member), "w") as destination:
                            _copy_verified(base, member, content, destination.write)
                        included.add(member)
                revised_song, = _rows(delta["catalogs"]["masterdata.db"], "_elichika_mv_studio_song")
                check(revised_song["revision"] == old_revision + int(changed),
                      "The registered song revision does not match the profile rewrite.")
                profiles[target] = {**receipt, "catalog": target_manifest["catalog"], "previousCatalogs": len(history),
                                    "revision": revised_song["revision"], "replaced": change_receipt,
                                    "unchanged": unchanged}
                if added_receipt:
                    profiles[target]["added"] = added_receipt
            updated.writestr(_entry("manifest.json"), _json(manifest))
        _verify_written(staged)
        # The revision's body travel must equal the pack it was built from, and that travel must be proven
        # against the source (a travel anchor): an input that already hides a division is refused.
        node_scaling = require_song_pack_gate(staged, reference=archive_path)
        staged.chmod(0o600)
        if os.name == "nt":
            os.rename(staged, output)
        else:
            directory = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                _rename_no_replace(directory, staged.relative_to(output.parent), output.name)
            finally:
                os.close(directory)
    return {"archive": describe(output, include_sha256=True), "bytes": output.stat().st_size,
            "previousArchiveSha256": source.archive_sha256, "profiles": profiles, "nodeScaling": node_scaling}


def build(archive_path, output, stock_model, lighting_profile):
    model, proof = prepare_stock_model(stock_model)
    return {**build_revision(archive_path, output, model, lighting_profile, D_SOURCE), "nativeStockModel": proof}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--stock-model", type=Path, required=True)
    parser.add_argument("--stage-pac", type=Path, required=True)
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))
    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    lighting = read_member_light_profile(args.stage_pac, expected_sha256=STAGE_SHA256)
    check(lighting, "The original Pedestrian Mall PAC has no source performer lighting.")
    print(json.dumps(build(args.archive, args.output, args.stock_model.read_bytes(), lighting), ensure_ascii=False))


if __name__ == "__main__":
    main()
