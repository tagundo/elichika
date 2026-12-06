"""Add a private performer-lit Nico costume to the Android 0540 MV pack."""

import argparse
from contextlib import closing
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import sys


REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO))

from costume_clone_assets import isolate_bundle
from live_install_core import encrypt_bytes
from mv_song_catalog_delta import _catalog, _columns, _connect, _encoded
from mv_song_pack import _archive, _read_package, describe
from mv_studio_manage import _package_version
from prepare_sifac_0540_body_audio import NICO_CAB, NICO_MODEL, NICO_SUIT, check, digest, verified_asset
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows, build


LIVE_ID = 93000
ASSET_ID = 9300001
MEMBER_ID = 9
POSITION = 1
SUIT_ID = 1_000_000_000 + LIVE_ID * 10 + POSITION
MODEL_PATH = f"elichika_mv_suit_{LIVE_ID}_{POSITION}"
PACKAGE_KEY = f"suit:{SUIT_ID}"
STOCK_KEY = f"suit:{NICO_SUIT}"
WRAPPER = (8291131735116688333, "70c454eb4ce024ea86e0a12db1cdd7c3f2467a91209e81d47b49cc4c6e5319b9")
MAIN = (44896306225227252, "27b1cc044ab5d0cab641e7124375ed7f5ef1fa60771c932fab6659d63f4457fb")
CATALOGS = tuple(f"asset_{platform}_{locale}.db" for platform in "ai" for locale in ("en", "ko", "zh"))


def _shader(path, pin):
    import UnityPy

    raw = path.read_bytes()
    path_id, expected = pin
    check(sha256(raw).hexdigest() == expected, "Choose the pinned Android stock member Shader bundle.")
    asset, = UnityPy.load(raw).assets
    shader = asset.objects[path_id]
    check(int(asset.target_platform) == 13 and shader.type.name == "Shader", "The pinned stock Shader ABI differs.")
    return shader


def prepare_model(stock_model, wrapper, main, stage):
    """Preserve the stock model's prefab, rig and texture refs; own only the light shader and CAB."""
    from build_sifac_0540_pedestrian import STAGE_SHA256
    from member_shader_directional import bind_member_directional_shaders
    from sifac_member_light_source import read_member_light_profile

    raw = stock_model.read_bytes()
    check(sha256(raw).hexdigest() == NICO_MODEL[2], "Choose the pinned stock Android Nico model.")
    asset = verified_asset(raw, NICO_CAB)
    profile = read_member_light_profile(stage, expected_sha256=STAGE_SHA256)
    check(profile is not None, "The Pedestrian Mall stage has no performer lights.")
    identity = f"{MODEL_PATH}_{profile['lightSha256'][:16]}"
    receipt = bind_member_directional_shaders(asset, _shader(wrapper, WRAPPER), _shader(main, MAIN), profile, identity)
    model = isolate_bundle(asset.parent.save(packer="lz4"), identity)
    return model, receipt


def _read_rows(connection, table, field, value):
    columns, primary_key = _columns(connection, "main", table)
    rows = [dict(zip(columns, row)) for row in connection.execute(
        f'SELECT * FROM "{table}" WHERE "{field}"=? ORDER BY ' + ",".join(primary_key), (value,))]
    return (columns, primary_key), rows


def _add(tables, table, schema, rows):
    columns, primary_key = schema
    if table not in tables:
        tables[table] = {"columns": columns, "primaryKey": primary_key, "rows": []}
    entry = tables[table]
    check((entry["columns"], entry["primaryKey"]) == schema,
          f"Stock and registered catalog disagree on the {table} schema.")
    entry["rows"].extend([None, _encoded(tuple(row[column] for column in columns))] for row in rows)


def _stock_suit(stock):
    with closing(_connect(_catalog(stock, "masterdata.db"), "ro")) as connection:
        schema, donors = _read_rows(connection, "m_suit", "id", NICO_SUIT)
        donor, = donors
        check(donor["member_m_id"] == MEMBER_ID and donor["model_asset_path"] == NICO_MODEL[0],
              "The stock Original deck no longer has the verified Nico costume.")
        check(not _read_rows(connection, "m_suit", "id", SUIT_ID)[1] and all(
            not _read_rows(connection, table, "suit_master_id", NICO_SUIT)[1]
            for table in ("m_suit_view", "m_suit_attach")), "The verified stock costume binding changed.")
        return schema, {**donor, "id": SUIT_ID, "model_asset_path": MODEL_PATH, "display_order": 0,
                        "suit_release_route": 2, "suit_release_value": 0}


def _stock_registration(stock, filename, pack_name, size):
    android = filename.startswith("asset_a_")
    with closing(_connect(_catalog(stock, filename), "ro")) as connection:
        model_schema, models = _read_rows(connection, "member_model", "asset_path", NICO_MODEL[0])
        model, = models
        dependency_schema, dependencies = _read_rows(connection, "member_model_dependency", "asset_path", NICO_MODEL[0])
        header_schema, headers = _read_rows(connection, "m_asset_package", "package_key", STOCK_KEY)
        mapping_schema, mappings = _read_rows(connection, "m_asset_package_mapping", "package_key", STOCK_KEY)
        check(len(headers) == 1 and dependencies and any(row["pack_name"] == model["pack_name"] for row in mappings)
              and not _read_rows(connection, "member_model", "asset_path", MODEL_PATH)[1]
              and not _read_rows(connection, "m_asset_package", "package_key", PACKAGE_KEY)[1],
              f"The stock Nico costume package graph differs in {filename}.")
        registration = {}
        target_model = {**model, "asset_path": MODEL_PATH}
        target_mappings = [{**row, "package_key": PACKAGE_KEY} for row in mappings]
        if android:
            check(model["pack_name"] == NICO_MODEL[1] and model["head"] == 0,
                  "The Android stock catalog no longer identifies the pinned Nico costume bundle.")
            pack_schema, present = _read_rows(connection, "m_asset_pack", "pack_name", pack_name)
            check(not present, "The new performer light payload already exists in the stock catalog.")
            registration["m_asset_pack"] = (pack_schema, [{"pack_name": pack_name, "auto_delete": 0}])
            target_model.update(pack_name=pack_name, head=0, size=size, key1=0, key2=0)
            primary, = [row for row in target_mappings if row["pack_name"] == model["pack_name"]]
            primary.update(pack_name=pack_name, file_size=size, metapack_name=None, metapack_offset=0, category=3)
        # Shared GL masterdata must remain readable on iOS. Its catalog aliases
        # this logical costume to the original iOS bundle, with no Android shader.
        target_dependencies = [{**row, "asset_path": MODEL_PATH} for row in dependencies]
        target_header = {"package_key": PACKAGE_KEY, "version": _package_version(target_mappings),
                         "pack_num": len(target_mappings)}
        registration.update(member_model=(model_schema, [target_model]),
                            member_model_dependency=(dependency_schema, target_dependencies),
                            m_asset_package=(header_schema, [target_header]),
                            m_asset_package_mapping=(mapping_schema, target_mappings))
        return registration


@dataclass(frozen=True)
class MemberCostume:
    encrypted: bytes
    pack_name: str
    suit: tuple
    catalogs: dict
    suit_id: int = SUIT_ID

    @classmethod
    def from_stock(cls, stock, model):
        check(model.startswith(b"UnityFS\0"), "The private member costume must be a UnityFS bundle.")
        encrypted = encrypt_bytes(model)
        pack_name = _new_pack("android-performer-light", MODEL_PATH, encrypted)
        definitions = {name: _stock_registration(stock, name, pack_name, len(encrypted)) for name in CATALOGS}
        return cls(encrypted, pack_name, _stock_suit(stock), definitions)

    def apply(self, snapshot):
        catalogs = snapshot["catalogs"]
        master = catalogs["masterdata.db"]
        mapping, = _rows(master, "m_live_member_mapping")
        check((mapping["mapping_id"], mapping["position"], mapping["member_master_id"], mapping["suit_master_id"]) ==
              (LIVE_ID, POSITION, MEMBER_ID, NICO_SUIT)
              and "m_suit" not in master and set(CATALOGS) <= catalogs.keys(),
              "The source package has a different Original deck or already contains a private costume.")
        _replace_rows(master, "m_live_member_mapping", lambda row: row.update(suit_master_id=self.suit_id))
        _add(master, "m_suit", self.suit[0], [self.suit[1]])
        for filename, registration in self.catalogs.items():
            for table, (schema, rows) in registration.items():
                _add(catalogs[filename], table, schema, rows)

        def own_costume(row):
            owned = json.loads(row["owned"])
            owned["packs"][self.pack_name] = len(self.encrypted)
            owned["packages"] = sorted(set(owned["packages"]) | {PACKAGE_KEY})
            owned["suits"] = [self.suit_id]
            owned["memberModels"] = [MODEL_PATH]
            row["owned"] = _json(owned).decode()

        _replace_rows(master, "_elichika_mv_studio_song", own_costume)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--archive", type=Path, required=True)
    parser.add_argument("--expected-archive-sha256", required=True)
    parser.add_argument("--stock", type=Path, required=True, help="Root of the unchanged GL catalog installation.")
    parser.add_argument("--stock-model", type=Path, required=True)
    parser.add_argument("--member-wrapper", type=Path, required=True)
    parser.add_argument("--member-main", type=Path, required=True)
    parser.add_argument("--stage", type=Path, required=True, help="The original Pedestrian Mall stage PAC.")
    parser.add_argument("--modtools", type=Path, default=REPO / "modtools")
    parser.add_argument("--noesis-tools", type=Path, required=True, help="The noesis-llsifac tools directory.")
    parser.add_argument("--retire-predecessor", action="append", default=[], metavar="SHA256")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    sys.path.insert(0, str(args.modtools.resolve(strict=True)))
    sys.path.insert(0, str(args.noesis_tools.resolve(strict=True)))
    with _archive(args.archive, expected_sha256=args.expected_archive_sha256) as archive:
        package = _read_package(archive)
        check((package.live_id, package.asset_id) == (LIVE_ID, ASSET_ID), "Choose the registered 0540 MV archive.")
    model, lighting = prepare_model(args.stock_model, args.member_wrapper, args.member_main, args.stage)
    costume = MemberCostume.from_stock(args.stock, model)
    build(args.archive, args.output, {}, None, retired_predecessors=args.retire_predecessor, member_costume=costume)
    print(json.dumps({"sourceArchiveSha256": args.expected_archive_sha256, "archive": describe(args.output),
                      "archiveSha256": digest(args.output), "suitId": SUIT_ID, "logicalModel": MODEL_PATH,
                      "packName": costume.pack_name, "modelSha256": sha256(model).hexdigest(), "lighting": lighting}))


if __name__ == "__main__":
    main()
