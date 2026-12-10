"""Assemble a new GL Android .sifasmv from already prepared song fixtures."""

import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
from shutil import copyfileobj
import sys
from tempfile import TemporaryDirectory
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

import mv_song_pack as pack
from adminui.addon_files import _rename_no_replace
from mv_song_catalog_delta import export_delta, validate_delta
from sifac_pack_gate import require_song_pack_gate


SLOT_CLONE_REFUSAL = ("Balanced costume-specific lighting creates per-song performer costumes (slot clones). "
                      "SIFAC ports carry performer lighting on the stage carrier instead; pass "
                      "--test-only-slot-costume-clones only for a test pack.")
CARRIER_SUIT_REFUSAL = "The package embeds the stage performer-lighting carrier and unexpectedly owns a cloned costume."


def _encode(document):
    return json.dumps(document, ensure_ascii=False, allow_nan=False, separators=(",", ":"),
                      sort_keys=True).encode("utf-8")


def _entry(name):
    item = ZipInfo(name)
    item.compress_type = ZIP_DEFLATED
    item.external_attr = 0o600 << 16
    return item


def _catalog_pack_sizes(delta):
    sizes = {}
    for tables in delta["catalogs"].values():
        for table in ("m_asset_package_mapping", "live_timeline", "stage", "stage_effect", "live_prop_skeleton", "member_model"):
            entry = tables.get(table)
            if entry is not None:
                size_column = "file_size" if table == "m_asset_package_mapping" else "size"
                if size_column not in entry["columns"]:
                    continue
                name, size = (entry["columns"].index(column) for column in ("pack_name", size_column))
                for _, row in entry["rows"]:
                    sizes.setdefault(row[name], set()).add(row[size])
    return sizes


def _owned_suits(delta):
    suits = delta["catalogs"].get("masterdata.db", {}).get("m_suit")
    return [row for _, row in suits["rows"]] if suits else []


def _profile(stock, fixture, target, live_id, member_costumes, source_lighting):
    delta = export_delta(stock, fixture)
    generated = source_lighting.apply(fixture, delta, live_id, target=target) if source_lighting else {}
    for costume in member_costumes:
        costume.apply(delta)
        generated[f"static/{costume.pack_name}"] = costume.encrypted
    carrier = source_lighting is not None and source_lighting.target_lighting.get(target, {}).get("mode") == "shared-directional"
    if carrier and _owned_suits(delta):
        raise ValueError(CARRIER_SUIT_REFUSAL)
    identity = validate_delta(delta, live_id=live_id)
    song = delta["catalogs"]["masterdata.db"]["_elichika_mv_studio_song"]
    title = song["rows"][0][1][song["columns"].index("title")]
    asset_id = identity["assetId"]
    chart = f"assets/stages/{live_id * 1000 + 301}.json"
    motion = f"native-stage-motion/{asset_id}.bin"
    sources = {f"static/{name}": pack.MAX_ASSET for name in identity["packNames"]}
    sources[chart] = pack.MAX_JSON
    if target == "editor":
        sources[motion] = pack.MAX_MOTION
    elif (fixture / motion).exists():
        raise ValueError("The standalone fixture must carry its stage motion in Unity assets.")

    sizes = _catalog_pack_sizes(delta)
    files, payloads = {}, {}
    for relative, limit in sorted(sources.items()):
        if relative in generated:
            payload = generated[relative]
            size = len(payload)
        else:
            payload = pack._destination(fixture, relative)
            size = payload.stat().st_size if payload.is_file() else 0
        if not 0 < size <= limit:
            raise ValueError(f"Missing, empty or oversized {target} payload: {relative}")
        if isinstance(payload, bytes):
            digest = sha256(payload).hexdigest()
        else:
            with payload.open("rb") as source:
                digest = file_digest(source, "sha256").hexdigest()
        if relative.startswith("static/"):
            name = Path(relative).name
            if not name.startswith(f"mvstudio_{digest[:16]}_"):
                raise ValueError(f"Payload bytes do not match the catalog pack name: {relative}")
            if sizes.get(name) != {size}:
                raise ValueError(f"Payload bytes do not match the catalog pack size: {relative}")
        files[relative] = {"bytes": size, "sha256": digest}
        payloads[digest] = payload
    catalog = _encode(delta)
    profile = {"catalog": {"bytes": len(catalog), "sha256": sha256(catalog).hexdigest()}, "files": files}
    return (title, asset_id, identity["musicId"]), catalog, profile, payloads


def _verify_written(path):
    with pack._archive(path) as archive:
        package = pack._read_package(archive)
        checked = set()
        for target, profile in package.profiles.items():
            pack._catalog(archive, package, target, profile)
            if target == "editor":
                pack._motion_version(archive, package, profile)
                motion = profile.files[f"native-stage-motion/{package.asset_id}.bin"]
                if motion.bytes <= 24:
                    raise ValueError("The editor needs a complete prepared stage-motion packet.")
            for relative, content in profile.files.items():
                if content.sha256 in checked:
                    continue
                member = "payload/" + content.sha256
                if relative == f"assets/stages/{package.stage_id}.json":
                    chart = bytearray()
                    pack._copy_verified(archive, member, content, chart.extend)
                    document = pack._json(chart)
                    if not isinstance(document, dict) or document.get("live_difficulty_id") != package.stage_id:
                        raise ValueError("The chart does not belong to the registered song.")
                else:
                    pack._copy_verified(archive, member, content, lambda _: None)
                checked.add(content.sha256)


def build_package(stock, fixtures, live_id, output, *, member_costumes=(), stage_pac=None, duration=None,
                  pack_roots=(), directional_as_ambient=False, balanced_directional=False, shared_directional=False,
                  allow_test_slot_costume_clones=False, nodescale_reference=None, nodescale_source_travel=None,
                  nodescale_require_proof=True):
    """Publish a fresh MV, using both native performer lights from a selected SIFAC stage.

    The staged pack gets its delivery name only after sifac_pack_gate passes (node scaling R1-R5, a
    travel proof for every member body clip, and no owned costume next to the stage carrier). The proof
    is nodescale_source_travel ({clip name: source root motion samples}), a nodescale_reference pack
    whose body clips are travel anchors, or a body clip that is itself an anchor. A body clip without a
    proof fails; nodescale_require_proof=False exists for tests only.
    """
    if not fixtures or set(fixtures) - set(pack.TARGETS):
        raise ValueError("Choose an editor fixture, a standalone fixture, or both.")
    if balanced_directional and not allow_test_slot_costume_clones:
        raise ValueError(SLOT_CLONE_REFUSAL)
    if (directional_as_ambient or balanced_directional or shared_directional) and stage_pac is None:
        raise ValueError("Choose the original SIFAC stage PAC to apply a performer lighting variant.")
    output = Path(output)
    output = output.parent.resolve(strict=True) / output.name
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    stock = Path(stock).resolve(strict=True)
    manifest = {"schema": pack.SCHEMA, "liveId": live_id, "region": "gl",
                "nativeAssetPlatform": "android", "targets": {}}
    member_costumes = tuple(member_costumes)
    source_lighting = None
    if stage_pac is not None:
        shared_directional = shared_directional or not (directional_as_ambient or balanced_directional)
        if member_costumes and balanced_directional:
            raise ValueError("Balanced costume-specific lighting creates its own performer costumes.")
        from sifac_song_lighting import SifacSongLighting

        source_lighting = SifacSongLighting(stock, stage_pac, duration=duration, pack_roots=pack_roots,
                                            directional_as_ambient=directional_as_ambient,
                                            balanced_directional=balanced_directional,
                                            shared_directional=shared_directional)
    identity = None
    catalogs, payloads = {}, {}
    for target, root in sorted(fixtures.items()):
        candidate, catalog, profile, sources = _profile(stock, Path(root).resolve(strict=True), target, live_id,
                                                        member_costumes, source_lighting)
        if identity is not None and candidate != identity:
            raise ValueError("The editor and standalone fixtures describe different songs.")
        identity = candidate
        manifest["targets"][target] = profile
        catalogs[target] = catalog
        payloads.update(sources)
    title, asset_id, _ = identity
    manifest.update(name=title, assetId=asset_id)
    with TemporaryDirectory(prefix=".mv-song-pack-", dir=output.parent) as workspace:
        staged = Path(workspace) / "song.sifasmv"
        with ZipFile(staged, "x") as archive:
            archive.writestr(_entry("manifest.json"), _encode(manifest))
            for target, catalog in catalogs.items():
                archive.writestr(_entry(f"catalog/{target}.json"), catalog)
            for digest, payload in sorted(payloads.items()):
                entry = _entry("payload/" + digest)
                if isinstance(payload, bytes):
                    archive.writestr(entry, payload)
                else:
                    with payload.open("rb") as source, archive.open(entry, "w") as destination:
                        copyfileobj(source, destination, pack.CHUNK)
        _verify_written(staged)
        node_scaling = require_song_pack_gate(staged, reference=nodescale_reference,
                                              source_travel=nodescale_source_travel,
                                              require_proof=nodescale_require_proof)
        staged.chmod(0o600)
        if os.name == "nt":
            os.rename(staged, output)
        else:
            folder = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
            try:
                _rename_no_replace(folder, staged.relative_to(output.parent), output.name)
            finally:
                os.close(folder)
    result = pack.describe(output, include_sha256=True)
    result["nodeScaling"] = node_scaling
    if source_lighting:
        result["performerLighting"] = source_lighting.report()
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--stock", required=True, type=Path, help="unchanged GL catalog data root")
    parser.add_argument("--editor", type=Path, help="prepared 3D Stage data root with its stage-motion packet")
    parser.add_argument("--standalone", type=Path, help="prepared standalone SIFAS data root")
    parser.add_argument("--live-id", required=True, type=int)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--stage-pac", type=Path, help="Original SIFAC stage used by the song. Imports both performer lights.")
    lighting = parser.add_mutually_exclusive_group()
    lighting.add_argument("--directional-as-ambient", action="store_true",
                          help="Trial: fold directional color into native ambient without increasing tint luma.")
    lighting.add_argument("--balanced-directional", action="store_true",
                          help="Test only: clone each Original lineup costume with balanced directional lighting. "
                               "Refused unless --test-only-slot-costume-clones is also given.")
    lighting.add_argument("--shared-directional", action="store_true",
                          help="Apply the stage's performer lighting to all outfits in the Android original engine "
                               "(default when a source stage PAC is supplied).")
    parser.add_argument("--duration", type=float, help="Measured soundtrack length. Required for shared lighting on a "
                                                       "static editor stage without a stage-motion file.")
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools", help="ModTools checkout for SIFAC imports.")
    parser.add_argument("--noesis-tools", type=Path, help="Noesis tools directory for reading the original stage.")
    parser.add_argument("--asset-pack-root", type=Path, action="append", default=[],
                        help="Additional existing native pack cache.")
    parser.add_argument("--test-only-slot-costume-clones", action="store_true",
                        help="Allow --balanced-directional to create per-song costumes. Never for a release pack.")
    parser.add_argument("--nodescale-reference", type=Path,
                        help="Pack whose body travel each body clip must equal (node-scaling gate). It proves the "
                             "travel only where its body clip is a travel anchor (data/sifac_body_travel_anchors.json).")
    parser.add_argument("--nodescale-source-travel", type=Path,
                        help='JSON {"clips": {"<clip name>": [[x, y, z], ...]}}: the source root motion each body '
                             "clip was baked from (node-scaling gate).")
    parser.add_argument("--nodescale-require-proof", action="store_true",
                        help="Kept for older scripts: every build already fails a body clip without a travel proof.")
    args = parser.parse_args()
    fixtures = {target: getattr(args, target) for target in pack.TARGETS if getattr(args, target) is not None}
    try:
        source_travel = None
        if args.nodescale_source_travel is not None:
            from nodescale_safe import Stop, load_source_travel

            try:
                source_travel = load_source_travel(args.nodescale_source_travel)
            except Stop as error:
                raise ValueError(str(error)) from None
        if args.stage_pac is not None:
            sys.path.insert(0, str(args.modtools.resolve(strict=True)))
            if args.noesis_tools is not None:
                os.environ["SIFAC_TOOLS_DIR"] = str(args.noesis_tools.resolve(strict=True))
        result = build_package(args.stock, fixtures, args.live_id, args.output, stage_pac=args.stage_pac,
                               duration=args.duration, pack_roots=args.asset_pack_root,
                               directional_as_ambient=args.directional_as_ambient,
                               balanced_directional=args.balanced_directional,
                               shared_directional=args.shared_directional,
                               allow_test_slot_costume_clones=args.test_only_slot_costume_clones,
                               nodescale_reference=args.nodescale_reference, nodescale_source_travel=source_travel)
    except (OSError, ValueError) as error:
        parser.exit(1, f"{error}\n")
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
