"""Include the selected SIFAC stage's performer lights in a new GL Android MV."""

from contextlib import closing
from hashlib import sha256
import json

from live_install_core import encrypt_bytes
from member_shader_directional import directional_lights
from mv_song_catalog_delta import _catalog, _connect
from mv_song_pack import MAX_ASSET, PACK_PATH, _destination
from mv_studio_manage import _package_version
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows
from sifac_member_lighting import apply_performer_lighting, performer_tint
from sifac_member_light_source import read_member_light_profile
from sifasmv_member_costume import MAIN, WRAPPER, MemberCostume, MemberSlot, _shader_from_bytes, _stock_suit
from sifasmv_member_costume import prepare_directional_model
from webtools.core import mv_studio_game as game


_STOCK_SHADER_TEMPLATES = (("§M|", WRAPPER), ("§~+", MAIN))


def _read_stock_asset(stock, catalog, table, key, pack_roots):
    descriptor = game._resource(catalog, table, key, "performer lighting")
    game._link_bundle_packs(catalog, [descriptor])
    raw = game.load_asset(stock, descriptor, download=True, native_pack_roots=pack_roots)
    if raw is None:
        raise ValueError(f"Missing stock GL Android performer lighting asset: {table}/{key}")
    return raw


def _ambient_pack(fixture, timeline, profile, duration, positions, *, directional_as_ambient=False):
    name = timeline["pack_name"]
    relative = "static/" + name
    size = timeline["size"]
    if (not PACK_PATH.fullmatch(relative) or not 0 < size <= MAX_ASSET
            or (timeline["head"], timeline["key1"], timeline["key2"]) != (0, 0, 0)):
        raise ValueError("SIFAC performer ambient needs a whole-file managed Android Timeline.")
    path = _destination(fixture, relative)
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError("The prepared Android Timeline bytes differ from their catalog descriptor.")
    encrypted = path.read_bytes()
    if not name.startswith(f"mvstudio_{sha256(encrypted).hexdigest()[:16]}_"):
        raise ValueError("The prepared Android Timeline differs from its managed pack identity.")
    raw = encrypt_bytes(encrypted)
    revised, _ = apply_performer_lighting(raw, profile, duration, member_slots=positions,
                                         directional_as_ambient=directional_as_ambient)
    content = sha256(revised).hexdigest()
    if revised == raw:
        return name, encrypted, content
    encrypted = encrypt_bytes(revised)
    return _new_pack("sifac-performer-ambient", name, encrypted), encrypted, content


def _replace_ambient_pack(tables, asset_path, previous, replacement, size):
    if previous == replacement:
        return
    # Only replace a pack owned by this Timeline. Other managed assets may
    # have their own entries in the same download packages.
    if not any(row["pack_name"] == previous for row in _rows(tables, "m_asset_pack")):
        raise ValueError("The Android performer Timeline does not own its pack.")
    for table in ("live_timeline", "live_prop_skeleton", "stage", "member_model", "m_asset_sound"):
        for row in _rows(tables, table) if table in tables else ():
            if previous in (row.get("pack_name"), row.get("acb_pack_name"), row.get("awb_pack_name")):
                if table != "live_timeline" or row["asset_path"] != asset_path:
                    raise ValueError("The Android performer Timeline pack is shared with another asset.")
    _replace_rows(tables, "live_timeline", lambda row: row.update(pack_name=replacement, size=size)
                  if row["asset_path"] == asset_path else None)
    _replace_rows(tables, "m_asset_pack", lambda row: row.update(pack_name=replacement)
                  if row["pack_name"] == previous else None)
    if "m_asset_package_mapping" not in tables:
        return
    touched = set()

    def mapping(row):
        if row["pack_name"] == previous:
            row.update(pack_name=replacement, file_size=size)
            touched.add(row["package_key"])

    _replace_rows(tables, "m_asset_package_mapping", mapping)
    mappings = _rows(tables, "m_asset_package_mapping")
    if "m_asset_package" in tables:
        _replace_rows(tables, "m_asset_package", lambda row: row.update(version=_package_version(
            [item for item in mappings if item["package_key"] == row["package_key"]]))
            if row["package_key"] in touched else None)


def _apply_ambient(fixture, delta, profile, duration, slots, *, directional_as_ambient=False):
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    asset, = _rows(master, "m_live_3d_asset")
    asset_path = asset["timeline"]
    positions = [slot.position for slot in slots]
    if 0 in positions:
        positions = [position + 1 for position in positions]
    revisions, generated = {}, {}
    for filename, tables in catalogs.items():
        if filename.startswith("asset_a_"):
            timeline, = [row for row in _rows(tables, "live_timeline") if row["asset_path"] == asset_path]
            original = timeline["pack_name"]
            if original not in revisions:
                revisions[original] = _ambient_pack(fixture, timeline, profile, duration, positions,
                                                   directional_as_ambient=directional_as_ambient)
            new, encrypted, _ = revisions[original]
            _replace_ambient_pack(tables, asset_path, original, new, len(encrypted))
            if new != original:
                generated["static/" + new] = encrypted

    english = next(row for row in _rows(catalogs["asset_a_en.db"], "live_timeline") if row["asset_path"] == asset_path)
    _, _, android_content = next(revision for revision in revisions.values() if revision[0] == english["pack_name"])
    still_owned = {row["pack_name"] for tables in catalogs.values()
                   if "m_asset_pack" in tables for row in _rows(tables, "m_asset_pack")}

    def own_timeline(row):
        owned = json.loads(row["owned"])
        for original, (name, data, _) in revisions.items():
            if original not in still_owned:
                owned["packs"].pop(original, None)
            owned["packs"][name] = len(data)
        owned.setdefault("content", {})["android"] = android_content
        row["owned"] = _json(owned).decode()
        fingerprints = json.loads(row["fingerprints"] or "{}")
        fingerprints.pop("android", None)
        row["fingerprints"] = _json(fingerprints).decode()

    if generated:
        _replace_rows(master, "_elichika_mv_studio_song", own_timeline)
    return generated


class SifacSongLighting:
    """Read one authoritative stage and reuse prepared costumes across pack targets."""

    def __init__(self, stock, stage_pac, *, duration=None, pack_roots=(), directional_as_ambient=False,
                 balanced_directional=False):
        if directional_as_ambient and balanced_directional:
            raise ValueError("Choose one way to apply SIFAC performer directional lighting.")
        self.stock = stock
        self.profile = read_member_light_profile(stage_pac)
        self.duration = duration
        self.pack_roots = pack_roots
        self.directional_as_ambient = directional_as_ambient
        self.balanced_directional = balanced_directional
        self.tint = performer_tint(self.profile, directional_as_ambient=directional_as_ambient)
        self.ambient = self.tint is not None
        self.directional = bool(not directional_as_ambient and self.profile and directional_lights(self.profile))
        self.templates = None
        self.costumes = {}

    def _prepare_costumes(self, slots):
        with closing(_connect(_catalog(self.stock, "asset_a_en.db"), "ro")) as catalog, game.shared_downloads():
            if self.templates is None:
                self.templates = tuple(_shader_from_bytes(
                    _read_stock_asset(self.stock, catalog, "shader", key, self.pack_roots), pin)
                    for key, pin in _STOCK_SHADER_TEMPLATES)
            for slot in slots:
                if slot not in self.costumes:
                    model_key, _ = _stock_suit(self.stock, slot)
                    stock_model = _read_stock_asset(self.stock, catalog, "member_model", model_key, self.pack_roots)
                    model, _ = prepare_directional_model(stock_model, *self.templates, self.profile, slot,
                                                         balanced=self.balanced_directional)
                    self.costumes[slot] = MemberCostume.from_stock(self.stock, slot, model)

    def apply(self, fixture, delta, live_id):
        if not (self.ambient or self.directional):
            return {}
        master = delta["catalogs"]["masterdata.db"]
        if "m_live_member_mapping" not in master:
            raise ValueError("SIFAC performer lighting needs the registered Original MV lineup.")
        mappings = _rows(master, "m_live_member_mapping")
        slots = tuple(MemberSlot(live_id, row["position"], row["member_master_id"], row["suit_master_id"])
                      for row in mappings)
        if not slots or len({slot.position for slot in slots}) != len(slots):
            raise ValueError("SIFAC performer lighting needs a unique Original outfit for each member slot.")
        generated = _apply_ambient(fixture, delta, self.profile, self.duration, slots,
                                   directional_as_ambient=self.directional_as_ambient) if self.ambient else {}
        if self.directional:
            self._prepare_costumes(slots)
            for slot in slots:
                costume = self.costumes[slot]
                costume.apply(delta)
                generated["static/" + costume.pack_name] = costume.encrypted
        return generated

    def report(self):
        report = {"stageSha256": self.profile["stageSha256"] if self.profile else None,
                  "lightSha256": self.profile["lightSha256"] if self.profile else None,
                  "ambient": self.ambient, "directional": self.directional,
                  "directionalCostumes": len(self.costumes)}
        if self.directional_as_ambient:
            report.update(directionalAsAmbient=True, ambientTint=self.tint)
        if self.balanced_directional:
            report["balancedDirectional"] = self.directional
        return report
