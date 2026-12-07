"""Register a slot-specific Android performer costume and build the 0540 variant."""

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
from prepare_sifac_0540_body_audio import NICO_CAB, NICO_MODEL, NICO_SUIT, check, digest
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows, build


LIVE_ID = 93000
ASSET_ID = 9300001
WRAPPER = (8291131735116688333, "70c454eb4ce024ea86e0a12db1cdd7c3f2467a91209e81d47b49cc4c6e5319b9")
MAIN = (44896306225227252, "27b1cc044ab5d0cab641e7124375ed7f5ef1fa60771c932fab6659d63f4457fb")
CATALOGS = tuple(f"asset_{platform}_{locale}.db" for platform in "ai" for locale in ("en", "ko", "zh"))


@dataclass(frozen=True)
class MemberSlot:
    live_id: int
    position: int
    member_id: int
    source_suit_id: int

    def __post_init__(self):
        check(type(self.live_id) is int and 93_000 <= self.live_id <= 200_000
              and type(self.position) is int and 0 <= self.position < 10
              and all(type(value) is int and 0 < value < 2**31 for value in (self.member_id, self.source_suit_id)),
              "Choose a registered GL MV member slot and its stock costume.")

    @property
    def suit_id(self):
        return 1_000_000_000 + self.live_id * 10 + self.position

    @property
    def model_path(self):
        return f"elichika_mv_suit_{self.live_id}_{self.position}"

    @property
    def package_key(self):
        return f"suit:{self.suit_id}"


NICO_SLOT = MemberSlot(live_id=LIVE_ID, position=1, member_id=9, source_suit_id=NICO_SUIT)


def _shader(path, pin):
    return _shader_from_bytes(path.read_bytes(), pin)


def _shader_from_bytes(raw, pin):
    import UnityPy

    path_id, expected = pin
    check(sha256(raw).hexdigest() == expected, "Choose the pinned Android stock member Shader bundle.")
    asset, = UnityPy.load(raw).assets
    shader = asset.objects[path_id]
    check(int(asset.target_platform) == 13 and shader.type.name == "Shader", "The pinned stock Shader ABI differs.")
    return shader


def prepare_directional_model(stock_model, wrapper, main, profile, slot, *, expected_cab=None, balanced=False,
                              stock_color=False):
    """Preserve the stock model's prefab, rig and texture refs; own only the light shader and CAB."""
    import UnityPy

    from member_shader_directional import bind_member_directional_shaders, directional_identity

    assets = list(UnityPy.load(stock_model).assets)
    check(len(assets) == 1 and (expected_cab is None or assets[0].name.casefold() == expected_cab.casefold()),
          "Choose one verified stock costume UnityFS bundle.")
    asset, = assets
    scope = f"mv{slot.live_id}_{slot.position}" if stock_color else slot.model_path
    identity = f"{scope}_{profile['lightSha256'][:16]}"
    receipt = bind_member_directional_shaders(asset, wrapper, main, profile, identity, balanced=balanced,
                                              stock_color=stock_color)
    namespace = directional_identity(identity, balanced=balanced, stock_color=stock_color)
    model = isolate_bundle(asset.parent.save(packer="lz4"), namespace)
    return model, receipt


def prepare_model(stock_model, wrapper, main, stage):
    from build_sifac_0540_pedestrian import STAGE_SHA256
    from sifac_member_light_source import read_member_light_profile

    raw = stock_model.read_bytes()
    check(sha256(raw).hexdigest() == NICO_MODEL[2], "Choose the pinned stock Android Nico model.")
    profile = read_member_light_profile(stage, expected_sha256=STAGE_SHA256)
    check(profile is not None, "The Pedestrian Mall stage has no performer lights.")
    return prepare_directional_model(raw, _shader(wrapper, WRAPPER), _shader(main, MAIN), profile, NICO_SLOT,
                                     expected_cab=NICO_CAB)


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


def _stock_suit(stock, slot):
    with closing(_connect(_catalog(stock, "masterdata.db"), "ro")) as connection:
        schema, donors = _read_rows(connection, "m_suit", "id", slot.source_suit_id)
        check(len(donors) == 1 and donors[0]["member_m_id"] == slot.member_id and donors[0]["model_asset_path"],
              "The selected stock costume does not belong to the MV member or has no native model.")
        donor, = donors
        check(not _read_rows(connection, "m_suit", "id", slot.suit_id)[1] and all(
            not _read_rows(connection, table, "suit_master_id", slot.source_suit_id)[1]
            for table in ("m_suit_view", "m_suit_attach")),
            "The slot costume already exists or the source requires additional costume variants.")
        clone = {**donor, "id": slot.suit_id, "model_asset_path": slot.model_path, "display_order": 0,
                 "suit_release_route": 2, "suit_release_value": 0}
        return donor["model_asset_path"], (schema, clone)


def _stock_registration(stock, filename, slot, stock_model, pack_name, size):
    android = filename.startswith("asset_a_")
    stock_key = f"suit:{slot.source_suit_id}"
    with closing(_connect(_catalog(stock, filename), "ro")) as connection:
        model_schema, models = _read_rows(connection, "member_model", "asset_path", stock_model)
        dependency_schema, dependencies = _read_rows(connection, "member_model_dependency", "asset_path", stock_model)
        header_schema, headers = _read_rows(connection, "m_asset_package", "package_key", stock_key)
        mapping_schema, mappings = _read_rows(connection, "m_asset_package_mapping", "package_key", stock_key)
        check(len(models) == len(headers) == 1 and headers[0]["pack_num"] == len(mappings)
              and any(row["pack_name"] == models[0]["pack_name"] for row in mappings)
              and not _read_rows(connection, "member_model", "asset_path", slot.model_path)[1]
              and not _read_rows(connection, "m_asset_package", "package_key", slot.package_key)[1],
              f"The stock costume package graph is incomplete or the private slot already exists in {filename}.")
        model, = models
        registration = {}
        target_model = {**model, "asset_path": slot.model_path}
        target_mappings = [{**row, "package_key": slot.package_key} for row in mappings]
        if android:
            pack_schema, present = _read_rows(connection, "m_asset_pack", "pack_name", pack_name)
            check(not present, "The new performer light payload already exists in the stock catalog.")
            registration["m_asset_pack"] = (pack_schema, [{"pack_name": pack_name, "auto_delete": 0}])
            target_model.update(pack_name=pack_name, head=0, size=size, key1=0, key2=0)
            primary, = [row for row in target_mappings if row["pack_name"] == model["pack_name"]]
            mapping = dict(package_key=slot.package_key, pack_name=pack_name, file_size=size,
                           metapack_name=None, metapack_offset=0, category=3)
            if model["head"] == 0 and model["size"] == primary["file_size"]:
                primary.update(mapping)
            else:
                target_mappings.append(mapping)
        # Shared GL masterdata must remain readable on iOS. Its catalog aliases
        # this logical costume to the original iOS bundle, with no Android shader.
        target_dependencies = [{**row, "asset_path": slot.model_path} for row in dependencies]
        target_header = {"package_key": slot.package_key, "version": _package_version(target_mappings),
                         "pack_num": len(target_mappings)}
        registration.update(member_model=(model_schema, [target_model]), m_asset_package=(header_schema, [target_header]),
                            m_asset_package_mapping=(mapping_schema, target_mappings))
        if dependencies:
            registration["member_model_dependency"] = (dependency_schema, target_dependencies)
        return registration


@dataclass(frozen=True)
class MemberCostume:
    slot: MemberSlot
    encrypted: bytes
    pack_name: str
    suit: tuple
    catalogs: dict

    @property
    def suit_id(self):
        return self.slot.suit_id

    @classmethod
    def from_stock(cls, stock, slot, model):
        """Read the original outfit graph and register an already built private Android UnityFS."""
        check(model.startswith(b"UnityFS\0"), "The private member costume must be a UnityFS bundle.")
        stock_model, suit = _stock_suit(stock, slot)
        encrypted = encrypt_bytes(model)
        pack_name = _new_pack("android-performer-light", slot.model_path, encrypted)
        definitions = {name: _stock_registration(stock, name, slot, stock_model, pack_name, len(encrypted))
                       for name in CATALOGS}
        return cls(slot, encrypted, pack_name, suit, definitions)

    def apply(self, snapshot):
        catalogs = snapshot["catalogs"]
        master = catalogs["masterdata.db"]
        slot = self.slot
        mappings = [row for row in _rows(master, "m_live_member_mapping") if row["position"] == slot.position]
        check(len(mappings) == 1 and (mappings[0]["mapping_id"], mappings[0]["member_master_id"], mappings[0]["suit_master_id"]) ==
              (slot.live_id, slot.member_id, slot.source_suit_id) and set(CATALOGS) <= catalogs.keys(),
              "The source package has a different Original deck or already contains a private costume.")

        def select_costume(row):
            if row["position"] == slot.position:
                row.update(suit_master_id=slot.suit_id)

        _replace_rows(master, "m_live_member_mapping", select_costume)
        _add(master, "m_suit", self.suit[0], [self.suit[1]])
        for filename, registration in self.catalogs.items():
            for table, (schema, rows) in registration.items():
                _add(catalogs[filename], table, schema, rows)

        def own_costume(row):
            owned = json.loads(row["owned"])
            owned["packs"][self.pack_name] = len(self.encrypted)
            owned["packages"] = sorted(set(owned["packages"]) | {slot.package_key})
            owned["suits"] = sorted(set(owned.get("suits", ())) | {slot.suit_id})
            owned["memberModels"] = sorted(set(owned.get("memberModels", ())) | {slot.model_path})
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
    costume = MemberCostume.from_stock(args.stock, NICO_SLOT, model)
    build(args.archive, args.output, {}, None, retired_predecessors=args.retire_predecessor, member_costume=costume)
    print(json.dumps({"sourceArchiveSha256": args.expected_archive_sha256, "archive": describe(args.output),
                      "archiveSha256": digest(args.output), "suitId": NICO_SLOT.suit_id, "logicalModel": NICO_SLOT.model_path,
                      "packName": costume.pack_name, "modelSha256": sha256(model).hexdigest(), "lighting": lighting}))


if __name__ == "__main__":
    main()
