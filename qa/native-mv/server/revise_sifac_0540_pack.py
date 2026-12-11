"""Build a private 0540 revision from separately verified Unity asset payloads."""

import argparse
from copy import deepcopy
from hashlib import sha256
import json
import os
from pathlib import Path
from shutil import copyfileobj
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from live_install_core import encrypt_bytes
from mv_song_catalog_delta import MAX_PREDECESSORS, standalone_difficulty_aliases, validate_delta
from mv_song_pack import MAX_MOTION, _archive, _json as _archive_json, _previous_entries, _read_package
from mv_studio_manage import _package_version
from sifac_pack_gate import require_song_pack_gate


LEGACY_ARCHIVE_SHA256 = "1d7fdb8bfa2fab89e87fecb968de02f220e7d7a2f31ba39072a172cdd0cb01f5"
STANDALONE_STAGE_SLOTS = ((1000601, 1), (1000702, 2), (1000801, 3))
EDITOR_MOTION_PATH = "native-stage-motion/9300001.bin"


def _json(value):
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True).encode()


def _descriptor(data):
    return {"sha256": sha256(data).hexdigest(), "bytes": len(data)}


def _rows(tables, table):
    entry = tables[table]
    return [dict(zip(entry["columns"], after)) for before, after in entry["rows"] if before is None]


def _replace_rows(tables, table, update):
    entry = tables[table]
    for pair in entry["rows"]:
        if pair[0] is None:
            row = dict(zip(entry["columns"], pair[1]))
            update(row)
            pair[1] = [row[column] for column in entry["columns"]]


def _standalone_stock_deck(master):
    # GL's deck scene has three serialized stage settings. Keep 0540's Special
    # first and fill the remaining settings using the stock 12035 stage IDs.
    entry = master["m_live_mv"]
    intended = [{"live_id": 93000, "live_stage_master_id": stage, "position": position,
                 "live_3d_asset_master_id": 9300001} for stage, position in STANDALONE_STAGE_SLOTS]
    current = sorted(_rows(master, "m_live_mv"), key=lambda row: row["position"])
    if current == intended and len(entry["rows"]) == len(intended):
        return
    if current != intended[:1] or len(entry["rows"]) != 1:
        raise ValueError("The standalone 0540 catalog does not have its expected Special stage slot.")
    entry["rows"].extend([None, [row[column] for column in entry["columns"]]] for row in intended[1:])


def _add_standalone_difficulty_aliases(master):
    entry = master["m_live_difficulty"]
    advanced, = _rows(master, "m_live_difficulty")
    aliases = standalone_difficulty_aliases(advanced)
    entry["rows"].extend([None, [row[column] for column in entry["columns"]]] for row in aliases.values())


def _new_pack(profile, previous, data):
    digest = sha256(data).hexdigest()
    suffix = sha256(f"{profile}:{previous}:{digest}".encode()).hexdigest()[:12]
    return f"mvstudio_{digest[:16]}_{suffix}"


def _include_android_prop(catalogs, android, old_pack):
    for name, tables in catalogs.items():
        if not name.startswith("asset_a_") or "live_prop_skeleton" in tables:
            continue
        for table in ("live_prop_skeleton", "live_prop_skeleton_dependency"):
            tables[table] = deepcopy(android[table])
        for table in ("m_asset_pack", "m_asset_package_mapping"):
            entry = android[table]
            column = entry["columns"].index("pack_name")
            matches = [pair for pair in entry["rows"] if pair[0] is None and pair[1][column] == old_pack]
            tables[table]["rows"].extend(deepcopy(matches))


def _rewrite_catalog(snapshot, profile, timeline, body, prop, stage=None):
    catalogs = snapshot["catalogs"]
    master = catalogs["masterdata.db"]
    asset, = _rows(master, "m_live_3d_asset")
    android = catalogs["asset_a_en.db"]
    rows = {row["asset_path"]: row for row in _rows(android, "live_timeline")}
    old_timeline = rows.pop(asset["timeline"])
    old_body, = rows.values()
    old_prop, = _rows(android, "live_prop_skeleton")
    if prop is not None:
        _include_android_prop(catalogs, android, old_prop["pack_name"])
    payloads = [(old_timeline, timeline), (old_body, body), (old_prop, prop)]
    if stage is not None:
        stage_row, = _rows(master, "m_live_stage")
        old_stage, = (row for row in _rows(android, "stage")
                      if row["asset_path"] == stage_row["stage_model_asset_path"])
        payloads.append((old_stage, stage))
    replacements = {}
    for old, data in payloads:
        if (old["head"], old["key1"], old["key2"]) != (0, 0, 0):
            raise ValueError("The 0540 assets must use whole-file managed packs.")
        if data is not None:
            previous = old["pack_name"]
            replacements[previous] = (_new_pack(profile, previous, data), data)

    def rebind(row, size_column=None):
        replacement = replacements.get(row["pack_name"])
        if replacement is not None:
            row["pack_name"], data = replacement
            if size_column is not None:
                row[size_column] = len(data)

    for name, tables in catalogs.items():
        if not name.startswith("asset_a_"):
            continue
        _replace_rows(tables, "live_timeline", lambda row: rebind(row, "size"))
        if "live_prop_skeleton" in tables:
            _replace_rows(tables, "live_prop_skeleton", lambda row: rebind(row, "size"))
        if stage is not None and "stage" in tables:
            _replace_rows(tables, "stage", lambda row: rebind(row, "size"))
        _replace_rows(tables, "m_asset_package_mapping", lambda row: rebind(row, "file_size"))
        _replace_rows(tables, "m_asset_pack", rebind)
        by_package = {}
        for row in _rows(tables, "m_asset_package_mapping"):
            by_package.setdefault(row["package_key"], []).append(row)

        def package_header(row):
            mappings = by_package[row["package_key"]]
            row.update(version=_package_version(mappings), pack_num=len(mappings))

        _replace_rows(tables, "m_asset_package", package_header)

    def revision(row):
        owned = json.loads(row["owned"])
        for old, (new, data) in replacements.items():
            owned["packs"].pop(old, None)
            owned["packs"][new] = len(data)
        if timeline is not None:
            decoded = encrypt_bytes(timeline)
            if not decoded.startswith(b"UnityFS\x00"):
                raise ValueError("Expected a verified encrypted Unity timeline pack.")
            owned.setdefault("content", {})["android"] = sha256(decoded).hexdigest()
        row["owned"] = _json(owned).decode()
        fingerprints = json.loads(row["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        row["fingerprints"] = _json(fingerprints).decode()
        row["revision"] += 1

    _replace_rows(master, "_elichika_mv_studio_song", revision)
    return replacements


def _entry(name):
    entry = ZipInfo(name)
    entry.compress_type = ZIP_DEFLATED
    entry.external_attr = 0o600 << 16
    return entry


def _legacy_catalogs(path):
    if path is None:
        return {}
    with _archive(path, expected_sha256=LEGACY_ARCHIVE_SHA256) as archive:
        package = _read_package(archive)
        catalogs = {target: archive.read(f"catalog/{target}.json") for target in package.profiles}
    for raw in catalogs.values():
        validate_delta(_archive_json(raw), live_id=93000, asset_id=9300001)
    return catalogs


def _write_previous(updated, target, profile, snapshots):
    entries = {_descriptor(raw)["sha256"]: raw for raw in snapshots}
    if not entries:
        return
    if len(entries) > MAX_PREDECESSORS:
        raise ValueError("The 0540 update exceeds the supported predecessor limit.")
    descriptors = [_descriptor(raw) for raw in entries.values()]
    profile["replaces"] = descriptors[0] if len(entries) == 1 else descriptors
    for digest, raw in entries.items():
        suffix = f".{digest}" if len(entries) > 1 else ""
        updated.writestr(_entry(f"catalog/{target}.previous{suffix}.json"), raw)


def _catalog_revision(snapshot):
    song, = _rows(snapshot["catalogs"]["masterdata.db"], "_elichika_mv_studio_song")
    return song["revision"]


def _previous_catalogs(base, target, profile, current):
    snapshots = []
    for name, descriptor in _previous_entries(target, profile.replaces):
        raw = base.read(name)
        if _descriptor(raw) != {"sha256": descriptor.sha256, "bytes": descriptor.bytes}:
            raise ValueError("The previous catalog differs from its manifest.")
        snapshot = _archive_json(raw)
        validate_delta(snapshot, live_id=93000, asset_id=9300001)
        if (snapshot["catalogs"].keys() != current["catalogs"].keys() or
                not _catalog_revision(snapshot) < _catalog_revision(current)):
            raise ValueError("The previous 0540 snapshot does not match the older catalog generation.")
        snapshots.append(raw)
    return snapshots


def _encode_editor_motion(document, stage, snapshot):
    from stage_scene_fixture import scene_identity
    from stage_scene_motion import encode_motion

    row, = _rows(snapshot["catalogs"]["masterdata.db"], "m_live_stage")
    scene = scene_identity(stage)[0]
    if scene != row["scene_name"]:
        raise ValueError("The editor stage replacement has a different scene identity from its catalog.")
    return encode_motion(document, 9300001, scene, row["stage_model_asset_path"])


def _write_package(archive, output, timelines, body, prop, legacy_catalogs, *, stages=None, standalone_stock_deck=False,
                   standalone_difficulty_aliases=False, retired_predecessors=(), editor_stage_motion=None,
                   member_costume=None):
    retired_predecessors = set(retired_predecessors)
    retired = set()
    stages = stages or {}
    if editor_stage_motion is not None and stages.get("editor") is None:
        raise ValueError("An editor stage motion replacement needs a corresponding editor stage bundle.")
    if editor_stage_motion is not None:
        from stage_scene_motion import refuse_stored_takes

        refuse_stored_takes(editor_stage_motion)
    if any(data is not None and not data.startswith(b"UnityFS\x00") for data in (body, prop, *stages.values())):
        raise ValueError("Expected verified plaintext Unity bundles for actor and stage payloads.")
    encrypted_body, encrypted_prop = (encrypt_bytes(data) if data is not None else None for data in (body, prop))
    encrypted_stages = {profile: encrypt_bytes(data) for profile, data in stages.items()}
    standalone_metadata = standalone_stock_deck or standalone_difficulty_aliases
    with _archive(archive) as base, ZipFile(output, "x") as updated:
        package = _read_package(base)
        if (set(timelines) | set(stages)) - set(package.profiles):
            raise ValueError("The 0540 archive is missing a requested playback profile.")
        if standalone_metadata and "standalone" not in package.profiles:
            raise ValueError("The 0540 archive has no standalone profile to update.")
        manifest = _archive_json(base.read("manifest.json"))
        if (manifest["liveId"], manifest["assetId"]) != (93000, 9300001):
            raise ValueError("Expected the 0540 full MV pack.")
        manifest.pop("registeredEditorWitness", None)
        if member_costume is not None:
            manifest["nicoCostumeId"] = member_costume.suit_id
        included = set()
        for target, profile in manifest["targets"].items():
            name = f"catalog/{target}.json"
            previous = base.read(name)
            if _descriptor(previous) != profile["catalog"]:
                raise ValueError("The old catalog differs from its manifest.")
            stage = encrypted_stages.get(target)
            payload_changed = any(data is not None for data in (timelines.get(target), encrypted_body, encrypted_prop, stage))
            keep_editor = standalone_metadata and target == "editor" and not payload_changed and member_costume is None
            snapshot = _archive_json(previous)
            if target == "editor" and editor_stage_motion is not None:
                packet = _encode_editor_motion(editor_stage_motion, stages["editor"], snapshot)
                descriptor = _descriptor(packet)
                profile["files"][EDITOR_MOTION_PATH] = descriptor
                member = "payload/" + descriptor["sha256"]
                if member not in included:
                    updated.writestr(_entry(member), packet)
                    included.add(member)
            inherited = []
            for candidate in _previous_catalogs(base, target, package.profiles[target], snapshot):
                digest = sha256(candidate).hexdigest()
                if digest in retired_predecessors:
                    retired.add(digest)
                    continue
                inherited.append(candidate)
            replacements = {}
            if not standalone_metadata or payload_changed or member_costume is not None:
                replacements = _rewrite_catalog(snapshot, target, timelines.get(target), encrypted_body, encrypted_prop, stage)
            if member_costume is not None:
                member_costume.apply(snapshot)
                descriptor = _descriptor(member_costume.encrypted)
                profile["files"]["static/" + member_costume.pack_name] = descriptor
                member = "payload/" + descriptor["sha256"]
                if member not in included:
                    updated.writestr(_entry(member), member_costume.encrypted)
                    included.add(member)
            if standalone_metadata and target == "standalone":
                master = snapshot["catalogs"]["masterdata.db"]
                if standalone_stock_deck:
                    _standalone_stock_deck(master)
                if standalone_difficulty_aliases:
                    _add_standalone_difficulty_aliases(master)
                if not payload_changed and member_costume is None:
                    _replace_rows(master, "_elichika_mv_studio_song", lambda row: row.update(revision=row["revision"] + 1))
            for old, (new, data) in replacements.items():
                del profile["files"]["static/" + old]
                descriptor = _descriptor(data)
                profile["files"]["static/" + new] = descriptor
                member = "payload/" + descriptor["sha256"]
                if member not in included:
                    updated.writestr(_entry(member), data)
                    included.add(member)
            validate_delta(snapshot, live_id=93000, asset_id=9300001,
                           pack_names={Path(path).name for path in profile["files"] if path.startswith("static/")})
            catalog = previous if keep_editor else _json(snapshot)
            updated.writestr(_entry(name), catalog)
            if not keep_editor:
                inherited.insert(0, previous)
                if target in legacy_catalogs:
                    inherited.append(legacy_catalogs[target])
            _write_previous(updated, target, profile, inherited)
            profile["catalog"] = _descriptor(catalog)
            for item in profile["files"].values():
                member = "payload/" + item["sha256"]
                if member not in included:
                    with base.open(member) as source, updated.open(_entry(member), "w") as dest:
                        copyfileobj(source, dest)
                    included.add(member)
        if retired != retired_predecessors:
            raise ValueError("A retired predecessor does not match an older catalog in the source archive.")
        updated.writestr(_entry("manifest.json"), _json(manifest))


def build(archive, output, timelines, body, prop=None, *, stages=None, legacy_archive=None, standalone_stock_deck=False,
          standalone_difficulty_aliases=False, retired_predecessors=(), editor_stage_motion=None, member_costume=None):
    legacy_catalogs = _legacy_catalogs(legacy_archive)
    with TemporaryDirectory(prefix=".sifac-0540-revision-", dir=output.parent) as temporary:
        package = Path(temporary) / output.name
        _write_package(archive, package, timelines, body, prop, legacy_catalogs,
                       stages=stages, standalone_stock_deck=standalone_stock_deck,
                       standalone_difficulty_aliases=standalone_difficulty_aliases,
                       retired_predecessors=retired_predecessors, editor_stage_motion=editor_stage_motion,
                       member_costume=member_costume)
        if member_costume is not None:
            from build_mv_song_pack import _verify_written

            _verify_written(package)
        # The revision's body travel must equal the pack it was built from, and that travel must be proven
        # against the source (a travel anchor): an input that already hides a division is refused.
        require_song_pack_gate(package, reference=archive)
        package.chmod(0o600)
        os.link(package, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--editor-timeline", type=Path)
    parser.add_argument("--standalone-timeline", type=Path)
    parser.add_argument("--editor-stage", type=Path)
    parser.add_argument("--standalone-stage", type=Path)
    parser.add_argument("--editor-stage-motion", type=Path,
                        help="Stage motion JSON for the replacement editor stage.")
    parser.add_argument("--body", type=Path)
    parser.add_argument("--prop", type=Path)
    parser.add_argument("--legacy-archive", type=Path, help="The exact released r1 SIFAC-0540-Install.zip")
    parser.add_argument("--standalone-stock-deck", action="store_true",
                        help="Complete the stock Unity stage selector in the standalone profile only.")
    parser.add_argument("--standalone-difficulty-aliases", action="store_true",
                        help="Add the two chartless Unity MV selector difficulty aliases to the standalone profile.")
    parser.add_argument("--retire-predecessor", action="append", default=[], metavar="SHA256",
                        help="Exclude an exact older QA catalog from the supported predecessor list.")
    args = parser.parse_args()
    editor_stage_motion = None
    if args.editor_stage_motion is not None:
        if args.editor_stage is None:
            parser.error("--editor-stage-motion requires --editor-stage.")
        with args.editor_stage_motion.open("rb") as source:
            raw = source.read(MAX_MOTION * 8 + 1)
        if len(raw) > MAX_MOTION * 8:
            parser.error("The stage motion JSON exceeds the input limit.")
        editor_stage_motion = _archive_json(raw)
        if not isinstance(editor_stage_motion, dict):
            parser.error("Choose a stage motion JSON object.")
    timelines = {name: path.read_bytes() for name, path in (("editor", args.editor_timeline),
                 ("standalone", args.standalone_timeline)) if path is not None}
    stages = {name: path.read_bytes() for name, path in (("editor", args.editor_stage),
              ("standalone", args.standalone_stage)) if path is not None}
    if not (timelines or stages or args.body is not None or args.prop is not None or args.standalone_stock_deck
            or args.standalone_difficulty_aliases):
        parser.error("Supply the verified revised payloads or select a standalone metadata update.")
    build(args.archive, args.output, timelines, args.body.read_bytes() if args.body else None,
          args.prop.read_bytes() if args.prop else None, stages=stages, legacy_archive=args.legacy_archive,
          standalone_stock_deck=args.standalone_stock_deck, standalone_difficulty_aliases=args.standalone_difficulty_aliases,
          retired_predecessors=args.retire_predecessor, editor_stage_motion=editor_stage_motion)


if __name__ == "__main__":
    main()
