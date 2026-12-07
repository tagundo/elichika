"""Include the selected SIFAC stage's performer lights in a new GL Android MV."""

from contextlib import closing
import gc
from hashlib import sha256
import json

from live_install_core import encrypt_bytes
from member_shader_directional import directional_lights
from mv_song_catalog_delta import _catalog, _connect
from mv_song_pack import MAX_ASSET, MAX_MOTION, PACK_PATH, _destination
from mv_studio_manage import _package_version
from revise_sifac_0540_pack import _json, _new_pack, _replace_rows, _rows
from sifac_member_lighting import performer_tint, prepare_performer_lighting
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


def _managed_file(fixture, row, label):
    name = row["pack_name"]
    relative = "static/" + name
    size = row["size"]
    if (not PACK_PATH.fullmatch(relative) or not 0 < size <= MAX_ASSET
            or (row["head"], row["key1"], row["key2"]) != (0, 0, 0)):
        raise ValueError(f"SIFAC performer lighting needs a whole-file managed Android {label}.")
    path = _destination(fixture, relative)
    if not path.is_file() or path.stat().st_size != size:
        raise ValueError(f"The prepared Android {label} bytes differ from their catalog descriptor.")
    encrypted = path.read_bytes()
    if len(encrypted) != size or not name.startswith(f"mvstudio_{sha256(encrypted).hexdigest()[:16]}_"):
        raise ValueError(f"The prepared Android {label} differs from its managed pack identity.")
    return name, encrypted


def _ambient_pack(fixture, timeline, profile, duration, positions, *, directional_as_ambient=False, ambient_in_shader=False):
    name, encrypted = _managed_file(fixture, timeline, "Timeline")
    raw = encrypt_bytes(encrypted)
    revised, _ = prepare_performer_lighting(raw, profile, duration, member_slots=positions,
                                           directional_as_ambient=directional_as_ambient,
                                           ambient_in_shader=ambient_in_shader)
    content = sha256(revised).hexdigest()
    if revised == raw:
        return name, encrypted, content
    encrypted = encrypt_bytes(revised)
    return _new_pack("sifac-performer-ambient", name, encrypted), encrypted, content


def _replace_owned_pack(tables, asset_table, asset_path, previous, replacement, size):
    if previous == replacement:
        return
    if not any(row["pack_name"] == previous for row in _rows(tables, "m_asset_pack")):
        raise ValueError(f"The Android {asset_table} asset does not own its pack.")
    for table in ("live_timeline", "live_prop_skeleton", "stage", "member_model", "m_asset_sound"):
        for row in _rows(tables, table) if table in tables else ():
            if previous in (row.get("pack_name"), row.get("acb_pack_name"), row.get("awb_pack_name")):
                if table != asset_table or row["asset_path"] != asset_path:
                    raise ValueError(f"The Android {asset_table} pack is shared with another asset.")
    _replace_rows(tables, asset_table, lambda row: row.update(pack_name=replacement, size=size)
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


def _owned_pack_names(catalogs):
    return {row["pack_name"] for tables in catalogs.values()
            if "m_asset_pack" in tables for row in _rows(tables, "m_asset_pack")}


def _apply_ambient(fixture, delta, profile, duration, positions, *, directional_as_ambient=False, ambient_in_shader=False):
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    asset, = _rows(master, "m_live_3d_asset")
    asset_path = asset["timeline"]
    if 0 in positions:
        positions = [position + 1 for position in positions]
    revisions, generated = {}, {}
    for filename, tables in catalogs.items():
        if filename.startswith("asset_a_"):
            timeline, = [row for row in _rows(tables, "live_timeline") if row["asset_path"] == asset_path]
            original = timeline["pack_name"]
            if original not in revisions:
                revisions[original] = _ambient_pack(fixture, timeline, profile, duration, positions,
                                                   directional_as_ambient=directional_as_ambient,
                                                   ambient_in_shader=ambient_in_shader)
            new, encrypted, _ = revisions[original]
            _replace_owned_pack(tables, "live_timeline", asset_path, original, new, len(encrypted))
            if new != original:
                generated["static/" + new] = encrypted

    english = next(row for row in _rows(catalogs["asset_a_en.db"], "live_timeline") if row["asset_path"] == asset_path)
    _, _, android_content = next(revision for revision in revisions.values() if revision[0] == english["pack_name"])
    still_owned = _owned_pack_names(catalogs)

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


def _shared_stage_motion(fixture, asset_id, scene, model_key, duration):
    from stage_scene_motion import enable_member_lighting, encode_motion

    relative = f"native-stage-motion/{asset_id}.bin"
    path = _destination(fixture, relative)
    if not path.exists() and duration is not None:
        motion = {"duration": duration, "curves": [], "memberLighting": True}
        return relative, encode_motion(motion, asset_id, scene, model_key)
    if not path.is_file() or not 0 < path.stat().st_size <= MAX_MOTION:
        raise ValueError("Provide a complete editor stage-motion file or a measured duration for a static stage.")
    with path.open("rb") as stream:
        packet = stream.read(MAX_MOTION + 1)
    return relative, enable_member_lighting(packet, asset_id=asset_id, scene=scene, model_key=model_key)


def _shared_stage_pack(fixture, row, scene, profile, asset_id, templates):
    from stage_performer_lighting import embed_performer_lighting
    from stage_scene_fixture import scene_identity

    old, encrypted = _managed_file(fixture, row, "stage")
    raw = encrypt_bytes(encrypted)
    del encrypted
    if scene_identity(raw)[0] != scene:
        raise ValueError("The prepared Unity stage scene name differs from the registered stage.")
    gc.collect()
    revised, receipt = embed_performer_lighting(raw, profile, asset_id, *templates, stock_color=True)
    del raw
    gc.collect()
    encrypted = encrypt_bytes(revised)
    return _new_pack("sifac-shared-performer-lighting", old, encrypted), encrypted, receipt


def _apply_shared_stage(fixture, delta, profile, templates, duration):
    catalogs = delta["catalogs"]
    master = catalogs["masterdata.db"]
    asset, = _rows(master, "m_live_3d_asset")
    stages = _rows(master, "m_live_stage") if "m_live_stage" in master else ()
    stage_rows = [row for row in stages if row["id"] == asset["live_stage_master_id"]]
    if len(stage_rows) != 1:
        raise ValueError("Shared performer lighting requires the song's own prepared stage scene.")
    stage, = stage_rows
    asset_id, scene, model_key = asset["id"], stage["scene_name"], stage["stage_model_asset_path"]
    relative, motion = _shared_stage_motion(fixture, asset_id, scene, model_key, duration)
    allowed_packages = {f"live:{asset_id}", f"live:{stage['id']}"}
    revisions, payloads, receipts = {}, {relative: motion}, {}
    for filename, tables in catalogs.items():
        if not filename.startswith("asset_a_") or "stage" not in tables:
            continue
        rows = [row for row in _rows(tables, "stage") if row["asset_path"] == model_key]
        if len(rows) != 1:
            raise ValueError(f"The prepared Android stage does not resolve in {filename}.")
        row, = rows
        original, size = row["pack_name"], row["size"]
        package_mappings = _rows(tables, "m_asset_package_mapping") if "m_asset_package_mapping" in tables else ()
        mappings = [item for item in package_mappings if item["pack_name"] == original]
        if (not mappings or any(item["package_key"] not in allowed_packages or item["file_size"] != size
                                or item.get("metapack_name") is not None or item.get("metapack_offset", 0)
                                for item in mappings)):
            raise ValueError(f"The prepared Android stage pack has invalid native package mappings in {filename}.")
        if original not in revisions:
            revised, content, receipt = _shared_stage_pack(fixture, row, scene, profile, asset_id, templates)
            revisions[original] = (size, revised, len(content), receipt)
            payloads["static/" + revised] = content
        source_size, revised, content_size, receipt = revisions[original]
        if source_size != size or (row["head"], row["key1"], row["key2"]) != (0, 0, 0):
            raise ValueError(f"The prepared Android stage pack has an inconsistent catalog descriptor in {filename}.")
        _replace_owned_pack(tables, "stage", model_key, original, revised, content_size)
        receipts[filename] = receipt

    if "asset_a_en.db" not in receipts:
        raise ValueError("Shared performer lighting needs a managed GL English Android stage bundle.")
    still_owned = _owned_pack_names(catalogs)

    def own_stage(row):
        owned = json.loads(row["owned"])
        for original, (size, replacement, content_size, _) in revisions.items():
            if owned["packs"].get(original) != size:
                raise ValueError("The registered MV does not own its prepared stage pack.")
            if original not in still_owned:
                owned["packs"].pop(original)
            owned["packs"][replacement] = content_size
        row["owned"] = _json(owned).decode()

    _replace_rows(master, "_elichika_mv_studio_song", own_stage)
    return payloads, {**receipts["asset_a_en.db"], "stageScene": scene, "stageModelKey": model_key,
                      "motionSha256": sha256(motion).hexdigest()}


def _original_lineup(delta):
    master = delta["catalogs"]["masterdata.db"]
    if "m_live_member_mapping" not in master:
        raise ValueError("SIFAC performer lighting needs the registered Original MV lineup.")
    mappings = _rows(master, "m_live_member_mapping")
    positions = [row["position"] for row in mappings]
    if not positions or len(set(positions)) != len(positions):
        raise ValueError("SIFAC performer lighting needs a unique Original outfit for each member slot.")
    return mappings, positions


class SifacSongLighting:
    """Read one authoritative stage and apply the selected lighting mode to each target."""

    def __init__(self, stock, stage_pac, *, duration=None, pack_roots=(), directional_as_ambient=False,
                 balanced_directional=False, shared_directional=False):
        if sum((directional_as_ambient, balanced_directional, shared_directional)) > 1:
            raise ValueError("Choose one way to apply SIFAC performer directional lighting.")
        self.stock = stock
        self.profile = read_member_light_profile(stage_pac)
        self.duration = duration
        self.pack_roots = pack_roots
        self.directional_as_ambient = directional_as_ambient
        self.balanced_directional = balanced_directional
        self.shared_directional = shared_directional
        self.tint = performer_tint(self.profile, directional_as_ambient=directional_as_ambient)
        self.ambient = self.tint is not None
        self.directional = bool(not (directional_as_ambient or shared_directional)
                                and self.profile and directional_lights(self.profile))
        self.stock_color = self.directional and not balanced_directional
        self.templates = None
        self.costumes = {}
        self.target_lighting = {}

    def _shader_templates(self, catalog, templates):
        return tuple(_shader_from_bytes(
            _read_stock_asset(self.stock, catalog, "shader", key, self.pack_roots), pin)
            for key, pin in templates)

    def _prepare_costumes(self, slots):
        with closing(_connect(_catalog(self.stock, "asset_a_en.db"), "ro")) as catalog, game.shared_downloads():
            if self.templates is None:
                self.templates = self._shader_templates(catalog, _STOCK_SHADER_TEMPLATES)
            for slot in slots:
                if slot not in self.costumes:
                    model_key, _ = _stock_suit(self.stock, slot)
                    stock_model = _read_stock_asset(self.stock, catalog, "member_model", model_key, self.pack_roots)
                    model, _ = prepare_directional_model(stock_model, *self.templates, self.profile, slot,
                                                         balanced=True, stock_color=self.stock_color)
                    self.costumes[slot] = MemberCostume.from_stock(self.stock, slot, model)

    def _apply_shared(self, fixture, delta, target):
        fold = target == "standalone"
        tint = performer_tint(self.profile, directional_as_ambient=True) if fold else self.tint
        directional = not fold and self.profile and directional_lights(self.profile)
        result = {"mode": "directional-as-ambient" if fold else "native-ambient", "ambientTint": tint}
        self.target_lighting[target] = result
        if tint is None and not directional:
            return {}
        generated = {}
        if tint is not None or directional:
            _, positions = _original_lineup(delta)
            generated = _apply_ambient(fixture, delta, self.profile, self.duration, positions,
                                       directional_as_ambient=fold, ambient_in_shader=bool(directional))
        if directional:
            from stage_performer_lighting import DEPTH, OUTLINE

            with closing(_connect(_catalog(self.stock, "asset_a_en.db"), "ro")) as catalog, game.shared_downloads():
                templates = self._shader_templates(catalog, (*_STOCK_SHADER_TEMPLATES, ("§y7", OUTLINE), ("§n8#", DEPTH)))
            stage_files, receipt = _apply_shared_stage(fixture, delta, self.profile, templates, self.duration)
            generated.update(stage_files)
            result.update(mode="shared-directional", requiredStageMotionVersion=5, stageCarrier=receipt)
        return generated

    def apply(self, fixture, delta, live_id, *, target="editor"):
        if self.shared_directional:
            return self._apply_shared(fixture, delta, target)
        if not (self.ambient or self.directional):
            return {}
        mappings, positions = _original_lineup(delta)
        slots = tuple(MemberSlot(live_id, row["position"], row["member_master_id"], row["suit_master_id"])
                      for row in mappings)
        generated = _apply_ambient(fixture, delta, self.profile, self.duration, positions,
                                   directional_as_ambient=self.directional_as_ambient,
                                   ambient_in_shader=self.stock_color) if self.ambient or self.stock_color else {}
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
        if self.stock_color:
            report["stockColorDirectional"] = self.directional
        if self.directional_as_ambient:
            report.update(directionalAsAmbient=True, ambientTint=self.tint)
        if self.balanced_directional:
            report["balancedDirectional"] = self.directional
        if self.shared_directional:
            targets = self.target_lighting
            report.update(sharedDirectional=True, targets=targets,
                          ambient=any(item["ambientTint"] is not None for item in targets.values()),
                          directional=any(item["mode"] == "shared-directional" for item in targets.values()))
        return report
