"""Register a SIFAC base port into a disposable GL fixture root (generic form of sifac_0540_fixture registration).

register_song() runs mv_studio_manage.register_mv_song on a template live, then links the song's own parts:
  - one body live_timeline row per template body dependency, each a copy of the template's stock row with the song's
    retargeted body pack (the Timeline keeps its native dependency order: position k -> dependency k);
  - the song's stage bundle as a new m_live_stage row (a copy of the picker stage whose scene the stage shell keeps),
    under the per-song id 1900000000 + live id, and the live:<stage id> package; its stage model key is per song too
    (STAGE_KEY_RULE), so two ports on the same stage never add the same asset row with different packs;
  - the MV deck (DECK_RULE): m_live_mv gets the template's stock deck length (three rows on GL), the picker stage at
    position 1 and the template's other deck stages after it, every row on the song's 3D asset. A one-row deck
    installs but the stock client's MV screen loads forever (bulk 0690 B1, 2026-12-12);
  - m_live.display_order (UNIQUE in m_live) per song (DISPLAY_RULE), not registration's "the template group's
    highest + 1", which gave every port on a stock fixture of one template group the same value (13009002 for the
    mu's template 10015), so a second such port could not be installed beside the first;
  - m_live profile and m_live_member_mapping:
      * the profile columns follow sifac_port_profile (PROFILE_RULE): member_group, member_unit and
        original_deck_name from the song's own cast and source group (a unit, the whole group, a solo, else 99), never
        the template's; a SIFAS 2D live of the same song (inventory sifas.matches, matched by title) supplies
        copyright, source, jacket_asset_path and background_asset_path (the 0540 rule: NICO_LIVE 10076; its stock
        jacket is reused as is, gap G8a); without one the copyright is the pack's own title key, source is NULL and
        a per-song title card is registered (G8b), all ledgered at P12;
      * slot k: the template's mapping row at position k (rows keyed by the template's live_member_mapping_id, e.g.
        9999 -> 10001) with the SIFAC slot member and that member's default suit; given the slot list and the source
        X of each slot, card_position = k and is_center / x_2d / y_2d / z_2d come from the template row the slot's
        place matches (sifac_port_formation: the middle slot is the centre);
  - the stage effect (stage_effect: both platforms' neutral shell, sifac_port_effects.SHELL_RULE): the song's asset
    stops naming the template song's effect prefab and names the shell under its own key, with a stage_effect row in
    every GL asset catalog, the shell packs in live:<asset> and the key in the MV ownership record (link_stage_effect).
Nothing per song is hard-coded here; every value comes from the arguments.
"""

from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory

import database_maintenance
import mv_studio_manage as manage
import mv_studio_native_assets as native
from original_before_mod_fixture import copied_catalogs, digest
from stage_scene_fixture import scene_identity

PROFILE_COLUMNS = ("member_group", "member_unit", "original_deck_name", "copyright", "source", "jacket_asset_path",
                   "background_asset_path")
STAGE_ID_BASE = 1900000000
# Every stock GL MV live has a three-row m_live_mv deck (positions 1-3; GL's MV deck scene has three serialized stage
# settings). A one-row deck installs, but the stock client's MV screen loads forever (the bulk 0690 B1 report,
# 2026-12-12). The device-proven layout (0540 R29 revise_sifac_0540_pack.STANDALONE_STAGE_SLOTS, Daring R18c, 0550 R6,
# Susume R19): the song's picker stage first, then the template's stock deck stages, all on the song's one 3D asset.
# Every port_song pack publishes its own encrypted stage pack. The stock st011 stage bytes are the same for every mu's
# song, so a key from the stage bytes alone (the first form) made two songs add one asset_a_*.db 'stage' row with
# different pack names, and the second install was refused (bulk 1212: 0690 B1, then 0200 or 0510).
STAGE_KEY_RULE = ("sifac-port-stage-key/2: m_live_stage.stage_model_asset_path = 'mvstage_' + "
                  "sha256(stage bundle + '/live/<live id>')[:16], one key per song")
# m_live.display_order is UNIQUE. Ports are registered on stock fixtures, so "the template group's highest + 1" is the
# same value for every port of one template group (bulk 1212: 0690 and 0200 both 13009002; the neighbour G-INSTALL
# refused the second). A band per member group above every stock value of that group (stock highest: mu's 13009001,
# Aqours 23109002; nothing stock in 19M-20M / 29M-30M), 100 apart per live id: SIFAC ids step by 10, so consecutive
# ports are 1000 apart and an MV Studio song registered later (its group's highest + 1) stays clear of the next port.
DISPLAY_RULE = ("sifac-port-display/1: m_live.display_order = member_group * 10000000 + 9000000 + "
                "(live id - 93000) * 100, one value per song inside its group's band (mu's 19M, Aqours / Saint Snow "
                "29M), after every stock live of the group")
DISPLAY_LIVES = range(93000, 96000)  # the GL MV-only range the formula keeps inside one band
DECK_RULE = ("sifac-port-deck/1: m_live_mv has as many rows as the template live's stock deck; position 1 is the "
             "picker stage, positions 2.. the template's other deck stages in their stock order; every row names the "
             "song's 3D asset")


class RegisterError(ValueError):
    pass


def check(condition, message):
    if not condition:
        raise RegisterError(message)


def deck_stages(template_deck, picker_stage):
    """The song's m_live_mv stage list (DECK_RULE): [picker, template deck stages other than the picker...], as long as
    the template's stock deck. 12035 [1000702, 1000801, 1000601] and 10015 [1000702, 1000801, 1000401] with picker
    1000601 both give [1000601, 1000702, 1000801], the delivered 0540 / Daring layout."""
    check(template_deck, "The template live has no stock MV deck (m_live_mv) rows.")
    check(len(set(template_deck)) == len(template_deck), "The template's MV deck names one stage twice.")
    stages = [picker_stage, *(stage for stage in template_deck if stage != picker_stage)]
    return stages[:len(template_deck)]


class _SeededTokens:
    """secrets.token_hex stand-in: sha256(seed, counter) tokens, so one build seed names keys and packs identically."""

    def __init__(self, seed):
        self.seed, self.count = seed, 0

    def token_hex(self, nbytes):
        self.count += 1
        return sha256(f"{self.seed}:{self.count}".encode()).hexdigest()[:2 * nbytes]


@contextmanager
def deterministic_tokens(seed):
    """Within the block, new asset keys and pack-name suffixes (mv_studio_native_assets) come from `seed`.

    Off by default (seed None). The registration's own collision checks still apply (unique_key retries a used key;
    a pack file is created with O_EXCL), so a seeded name can never overwrite anything."""
    if seed is None:
        yield
        return
    previous = native.secrets
    native.secrets = _SeededTokens(seed)
    try:
        yield
    finally:
        native.secrets = previous


def stage_master_id(live_id):
    return STAGE_ID_BASE + live_id


def display_order(member_group, live_id):
    """DISPLAY_RULE: the song's own m_live.display_order."""
    check(member_group in (1, 2), f"member_group {member_group!r} has no port display band (mu's 1, Aqours 2).")
    check(live_id in DISPLAY_LIVES, f"live {live_id} is outside the port display range {DISPLAY_LIVES}.")
    return member_group * 10_000_000 + 9_000_000 + (live_id - DISPLAY_LIVES.start) * 100


def stage_model_key(stage, live_id):
    """The song's own stage model key (STAGE_KEY_RULE): from the stage bytes and the live id, so two ports on one
    stage never share it."""
    check(isinstance(live_id, int) and live_id > 0, "Choose the song's live id.")
    return "mvstage_" + sha256(bytes(stage) + f"/live/{live_id}".encode()).hexdigest()[:16]


def link_stage_effect(db, publish, live_id, asset_id, shells):
    """Bind the neutral stage-effect shell (sifac_port_effects.SHELL_RULE) to the song's asset, in the registration
    transaction: m_live_3d_asset.stage_effect_asset_path, a stage_effect row per GL asset catalog (the template
    effect's row with the shell pack, head / key1 / key2 0), the shell pack in each catalog's live:<asset> package and
    m_asset_pack. The ownership record is set after the bookkeeping (own_stage_effect)."""
    import sifac_port_effects as effects

    key = effects.stage_effect_key(shells, live_id)
    template, = db.execute("SELECT stage_effect_asset_path FROM m_live_3d_asset WHERE id=?", (asset_id,)).fetchone()
    check(template and not template.startswith("mvstagefx_"),
          f"The registered asset names the stage effect {template!r}, not the template's stock effect.")
    check(db.execute("SELECT 1 FROM m_live_3d_asset WHERE stage_effect_asset_path=?", (key,)).fetchone() is None,
          f"The stage effect key {key} is already bound.")
    packs = {platform: publish(native.encrypt_bytes(shell)) for platform, shell in shells.items()}
    db.execute("UPDATE m_live_3d_asset SET stage_effect_asset_path=? WHERE id=?", (key, asset_id))
    live_package = f"live:{asset_id}"
    for schema in manage._asset_schemas("gl"):
        platform = manage._platform(schema)
        name, size = packs[platform]
        check(db.execute(f"SELECT 1 FROM {schema}.stage_effect WHERE asset_path=?", (key,)).fetchone() is None,
              f"{schema}.stage_effect already holds {key}.")
        stock = db.execute(f"SELECT * FROM {schema}.stage_effect WHERE asset_path=?", (template,)).fetchone()
        check(stock is not None, f"{schema}.stage_effect has no template effect {template!r}.")
        manage._insert(db, f"{schema}.stage_effect", stock, asset_path=key, pack_name=name, size=size, head=0, key1=0,
                       key2=0)
        category = manage._category(db, schema, live_package, stock["pack_name"], 0)
        manage._rebuild_package(db, schema, live_package, live_package, set(), [(name, size, category)])
        manage._sync_pack_rows(db, "gl", {name}, schemas=(schema,))
    return {"rule": effects.SHELL_RULE, "key": key, "template": template,
            "packs": {platform: pack[0] for platform, pack in packs.items()},
            "shells": {platform: {"sha256": sha256(shell).hexdigest(), "bytes": len(shell)}
                       for platform, shell in shells.items()}}


def own_stage_effect(db, live_id, key):
    """Record the linked stage effect in the song's ownership (mv_studio_manage._owned keeps a stageEffects key only
    when the song's record already lists it and every catalog's row is in a pack the song owns)."""
    song = manage._load_song(db, live_id)
    song["owned"] = {**song["owned"], "stageEffects": [key]}
    owned = manage._owned(db, "gl", live_id, song, song["content"], song["flags"])
    check(owned.get("stageEffects") == [key], f"The song does not own its stage effect {key}.")
    db.execute(f"UPDATE {manage.SONGS} SET owned=? WHERE live_id=?", (manage._canonical(owned), live_id))


def link_parts(root, live_id, *, template, roster, bodies, body_keys, stage, stage_stock, picker_stage,
               profile_live=None, updated_at=None, slots=None, source_x=None, source_group=None, source_unit=None,
               stage_effect=None):
    """Link bodies, stage, roster and profile into the registered song (one transaction). slots (SIFAC chara ids in
    s_music_datas order) and source_x (median X per slot) turn on the source formation rule; slots, source_group and
    source_unit (s_music_datas +0x10 / +0x14) feed the profile rule (sifac_port_profile). stage_effect ({"android":
    shell, "ios": shell}) binds the neutral stage-effect shell (link_stage_effect); None keeps the template's."""
    import sifac_port_formation as formation_rule
    import sifac_port_profile as profile_rule

    part = scene_identity(stage)
    baseline = scene_identity(stage_stock)
    check(part[:3] == baseline[:3] and part[3] <= baseline[3] and part[4] <= baseline[4],
          "The song stage does not preserve the stock scene shell and its dependencies.")
    check(len(bodies) == len(body_keys) == len(roster), "One body per template dependency and slot is required.")
    stage_id = stage_master_id(live_id)
    with native.pack_publication(root) as publish, manage._write_master(root, "gl", catalogs=True) as db:
        song = manage._load_song(db, live_id)
        asset_id = song["asset_id"]
        timeline_key, = db.execute("SELECT timeline FROM m_live_3d_asset WHERE id=?", (asset_id,)).fetchone()
        original = db.execute("SELECT * FROM m_live_stage WHERE id=?", (picker_stage,)).fetchone()
        check(original is not None and original["scene_name"] == part[0],
              "The picker stage is not the scene the song stage keeps.")
        check(db.execute("SELECT 1 FROM m_live_stage WHERE id=?", (stage_id,)).fetchone() is None,
              f"m_live_stage {stage_id} is already in use.")
        stage_key = stage_model_key(stage, live_id)
        stage_pack = publish(native.encrypt_bytes(stage))
        body_packs = [publish(native.encrypt_bytes(body)) for body in bodies]
        new_keys = [native.unique_key(db, manage._asset_schemas("gl")) for _ in bodies]
        manage._insert(db, "m_live_stage", original, id=stage_id, stage_model_asset_path=stage_key)
        db.execute("UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=?", (stage_id, asset_id))
        # The MV menu row: registration copied the template asset's own m_live_mv picker key (12035: 1000601, the
        # st011 shell scene; 12085: 1002512, another scene). The menu row must name the picker stage whose scene the
        # song stage keeps, as a solo port's does, else the native deck finds no MV for that stage.
        menu = db.execute("SELECT * FROM m_live_mv WHERE live_id=?", (live_id,)).fetchall()
        check(len(menu) == 1, f"The registered song has {len(menu)} MV menu rows, not one.")
        menu_from = menu[0]["live_stage_master_id"]
        # The full MV deck (DECK_RULE): position 1 the picker stage, then the template's other stock deck stages.
        template_deck = [row[0] for row in db.execute(
            "SELECT live_stage_master_id FROM m_live_mv WHERE live_id=? ORDER BY position", (template["liveId"],))]
        deck = deck_stages(template_deck, picker_stage)
        for stage in deck:
            check(db.execute("SELECT 1 FROM m_live_stage WHERE id=?", (stage,)).fetchone() is not None,
                  f"The MV deck stage {stage} has no m_live_stage row.")
        db.execute("DELETE FROM m_live_mv WHERE live_id=?", (live_id,))
        for position, stage in enumerate(deck, 1):
            manage._insert(db, "m_live_mv", menu[0], live_id=live_id, live_stage_master_id=stage, position=position,
                           live_3d_asset_master_id=asset_id)
        mapping_id, template_rows = formation_rule.template_mapping(db, template["liveId"])
        by_position = {row["position"]: row for row in template_rows}
        formation = None
        if slots is not None:
            check(len(slots) == len(roster) and [position for position, _, _ in roster] ==
                  list(range(1, len(roster) + 1)), "The roster is not the slot list in order.")
            if "projection" in template:
                formation = formation_rule.projected_formation(db, template, slots, source_x, template_rows)
            else:
                formation = formation_rule.formation_rows(slots, template_rows, source_x)
        mapping = []
        for position, member, suit in roster:
            row = by_position.get(position)
            check(row is not None, f"The template mapping {mapping_id} has no member position {position}.")
            owner, = db.execute("SELECT member_m_id FROM m_suit WHERE id=?", (suit,)).fetchone()
            check(owner == member, f"Suit {suit} does not belong to member {member}.")
            placed = {} if formation is None else {key: formation["rows"][position - 1][key] for key in
                                                    ("card_position", *formation_rule.FORMATION)}
            mapping.append((row, member, suit, placed))
        db.execute("DELETE FROM m_live_member_mapping WHERE mapping_id=?", (live_id,))
        for row, member, suit, placed in mapping:
            manage._insert(db, "m_live_member_mapping", row, mapping_id=live_id, member_master_id=member,
                           suit_master_id=suit, **placed)
        mapped = [dict(item) for item in db.execute(
            "SELECT * FROM m_live_member_mapping WHERE mapping_id=? ORDER BY position", (live_id,)).fetchall()]
        name, *registered = db.execute(f"SELECT name,{','.join(PROFILE_COLUMNS)} FROM m_live WHERE live_id=?",
                                       (live_id,)).fetchone()
        match = None
        if profile_live is not None:
            row = db.execute(f"SELECT {','.join(PROFILE_COLUMNS)} FROM m_live WHERE live_id=?",
                             (profile_live,)).fetchone()
            check(row is not None, f"The SIFAS profile live {profile_live} is missing.")
            match = dict(zip(PROFILE_COLUMNS, row))
        try:
            profile = profile_rule.cast_profile(
                db, live_id=live_id, cast=[member for _, member, _ in roster], base=dict(zip(PROFILE_COLUMNS, registered)),
                title_key=name, slots=slots, source_group=source_group, source_unit=source_unit, match=match,
                title_card=bool(song["content"].get("jacket")))
        except profile_rule.ProfileError as error:
            raise RegisterError(str(error)) from error
        display = display_order(profile["columns"]["member_group"], live_id)
        taken = db.execute("SELECT live_id FROM m_live WHERE display_order=? AND live_id<>?",
                           (display, live_id)).fetchone()
        check(taken is None, f"m_live.display_order {display} (DISPLAY_RULE) is already live {taken and taken[0]}'s.")
        db.execute(f"UPDATE m_live SET live_member_mapping_id=?,display_order=?,"
                   f"{','.join(c + '=?' for c in PROFILE_COLUMNS)} WHERE live_id=?",
                   (live_id, display, *(profile["columns"][column] for column in PROFILE_COLUMNS), live_id))
        live_package = f"live:{asset_id}"
        picker_package = f"live:{picker_stage}"
        for schema in manage._asset_schemas("gl"):
            row = db.execute(f"SELECT * FROM {schema}.stage WHERE asset_path=?",
                             (original["stage_model_asset_path"],)).fetchone()
            android = manage._platform(schema) == "android"
            changed = dict(pack_name=stage_pack[0], size=stage_pack[1], head=0, key1=0, key2=0) if android else {}
            manage._insert(db, f"{schema}.stage", row, asset_path=stage_key, **changed)
            db.execute(f"INSERT INTO {schema}.stage_dependency (asset_path,dependency) "
                       f"SELECT ?,dependency FROM {schema}.stage_dependency WHERE asset_path=?",
                       (stage_key, row["asset_path"]))
            if not android:
                manage._rebuild_package(db, schema, picker_package, f"live:{stage_id}", set(), [])
                continue
            replaced, extras = {row["pack_name"]}, []
            for stock_key, key, pack in zip(body_keys, new_keys, body_packs):
                stock_body = db.execute(f"SELECT * FROM {schema}.live_timeline WHERE asset_path=?",
                                        (stock_key,)).fetchone()
                check(stock_body is not None, f"The template body {stock_key!r} is missing in {schema}.")
                manage._insert(db, f"{schema}.live_timeline", stock_body, asset_path=key,
                               pack_name=pack[0], size=pack[1], head=0, key1=0, key2=0)
                update = db.execute(f"UPDATE {schema}.live_timeline_dependency SET dependency=? "
                                    "WHERE asset_path=? AND dependency=?", (key, timeline_key, stock_key))
                check(update.rowcount == 1, "The song timeline does not bind each template body exactly once.")
                category = manage._category(db, schema, live_package, stock_body["pack_name"])
                check(category is not None, "A template body is missing from the copied live package.")
                extras.append((*pack, category))
                replaced.add(stock_body["pack_name"])
            # Several body sections can share one physical pack. Stock preloads still point
            # to the unused sections, so the live package must retain their stock pack.
            for spare in template.get("preloadOnly", ()):
                preload = db.execute(f"SELECT pack_name FROM {schema}.live_timeline WHERE asset_path=?",
                                     (spare,)).fetchone()
                check(preload is not None and manage._category(db, schema, live_package, preload[0]) is not None,
                      f"Missing stock body preload {spare!r} in {schema}.")
                replaced.discard(preload[0])
            stage_category = manage._category(db, schema, picker_package, row["pack_name"], 0)
            extras.append((*stage_pack, stage_category))
            manage._rebuild_package(db, schema, live_package, live_package, replaced, extras)
            manage._rebuild_package(db, schema, picker_package, f"live:{stage_id}", {row["pack_name"]},
                                    [(*stage_pack, stage_category)])
            manage._sync_pack_rows(db, "gl", {stage_pack[0], *(pack[0] for pack in body_packs)}, schemas=(schema,))
        effect = None if stage_effect is None else link_stage_effect(db, publish, live_id, asset_id, stage_effect)
        # The registration bookkeeping was written before these parts existed: recompute what the song owns (the
        # stage and body packs now in live:<asset>), so later steps (performer carrier, removal) see them as owned.
        song = manage._load_song(db, live_id)
        manage._write_bookkeeping(db, "gl", live_id, title=song["title"], template_live_id=song["template_live_id"],
                                  template_asset_id=song["template_asset_id"], asset_id=song["asset_id"],
                                  credit=song["credit"], revision=song["revision"], content=song["content"],
                                  flags=song["flags"], fingerprints=song["fingerprints"])
        if effect is not None:
            own_stage_effect(db, live_id, effect["key"])
        if updated_at is not None:
            # A pinned build time keeps a rebuild from the same inputs byte-identical (G-REPRO).
            db.execute(f"UPDATE {manage.SONGS} SET updated_at=? WHERE live_id=?", (updated_at, live_id))
        return {"assetId": asset_id, "pickerStageId": picker_stage, "sceneStageId": stage_id, "scene": part[0],
                "timelineKey": timeline_key, "bodyKeys": new_keys, "bodyPacks": [pack[0] for pack in body_packs],
                "stagePack": stage_pack[0], "stageModelKey": stage_key, "stageKeyRule": STAGE_KEY_RULE,
                "roster": [[position, member, suit] for position, member, suit in roster],
                "templateMappingId": mapping_id, "formation": formation, "memberMapping": mapped,
                "menuStage": {"template": menu_from, "song": picker_stage},
                "deck": {"rule": DECK_RULE, "templateDeck": template_deck, "stages": deck},
                "profileLive": profile_live, "profile": profile,
                "displayOrder": {"rule": DISPLAY_RULE, "value": display},
                **({} if effect is None else {"stageEffect": effect})}


def preflight(root, live_id, receipt):
    """The native Original deck resolves the registered cast, and startup requests every registered pack."""
    from webtools.core import mv_native_cache, mv_studio_game

    gl = Path(root) / "assets/db/gl"
    selected = mv_studio_game.resolve(root, region="gl", platform="android", live_id=live_id,
                                      asset_id=receipt["assetId"], picker_stage_id=receipt["pickerStageId"],
                                      deck={"deckType": 1}, catalog_path=gl)
    performers = [[row["memberId"], row["costumeId"]] for row in selected["performers"]]
    expected = [[member, suit] for _, member, suit in receipt["roster"]]
    check(performers == expected and not selected["missing"],
          f"The native Original deck resolves {performers}, not the registered cast {expected}.")
    plan = mv_native_cache._catalogue_packs(root, live_id, receipt["assetId"], receipt["pickerStageId"],
                                           gl / "masterdata.db", gl / "asset_a_en.db", deck_type=1)
    wanted = {*receipt["bodyPacks"], receipt["stagePack"], selected["timeline"]["pack_name"],
              selected["audio"]["acb"]["pack_name"], selected["audio"]["awb"]["pack_name"],
              *([receipt["stageEffect"]["packs"]["android"]] if "stageEffect" in receipt else [])}
    check(wanted <= plan.keys(), "Native startup must request the registered timeline, bodies, stage and soundtrack.")
    return {"deckType": 1, "performers": performers, "packCount": len(plan),
            "nativeDifficultyId": manage._difficulty_id(live_id)}


def song_live_id(sifac_music_id):
    """GL MV-only live id of a SIFAC base port: 93000 + the SIFAC music id (0580 -> 93580).

    Deterministic and unique per SIFAC song inside the GL MV-only range 93000-95999 (SIFAC ids run 0010..1920), and
    disjoint from the hand-allocated packs already delivered (0540 93000, 0550 93001, Daring 93004)."""
    check(isinstance(sifac_music_id, int) and 10 <= sifac_music_id <= 2999, "Choose a SIFAC music id.")
    return 93000 + sifac_music_id


def build_fixture(stock, chart_dir, output, *, live_id, title, template, timeline, stock_timeline, audio, roster,
                  bodies, body_keys, stage, stage_stock, picker_stage, profile_live=None, updated_at=None,
                  seed=None, slots=None, source_x=None, source_group=None, source_unit=None, stage_effect=None, stage_slot=None):
    """A fresh disposable GL fixture root holding exactly one newly registered song (the 0540 fixture procedure).

    stock: an unchanged data root (assets/db/gl). chart_dir: the server chart folder that holds the template's
    <template live>301.json. audio: {"music": (acb, awb), "preview": (acb, awb) or None}."""
    stock, output = Path(stock).resolve(strict=True), Path(output).resolve()
    check(not output.exists() and not output.is_relative_to(stock), "Choose a fresh fixture output outside the stock.")
    if stage_slot is not None:
        from sifac_port_donor import strip
        timeline, cleanup = strip(timeline, stage_slot)
    import sifac_port_jacket as jackets

    number = f"{live_id - 93000:04d}"
    label = title.removesuffix(f" (SIFAC {number})")
    if profile_live is None:
        jacket = jackets.title_card(number, label)
    else:
        jackets.verify_match(stock / "assets/db/gl", profile_live, label)
        jacket = None
    sources = copied_catalogs(stock / "assets/db/gl")
    hashes = {path.name: digest(path) for path in sources}
    chart = Path(chart_dir) / f"{template['liveId']}301.json"
    with TemporaryDirectory(prefix=".sifac-port-fixture-", dir=output.parent) as temporary:
        root = Path(temporary) / "fixture"
        gl = root / "assets/db/gl"
        gl.mkdir(parents=True, mode=0o700)
        for path in sources:
            shutil.copyfile(path, gl / path.name)
        check({path.name: digest(gl / path.name) for path in sources} == hashes,
              "The stock catalogs changed while copying them.")
        (root / "assets/stages").mkdir()
        shutil.copyfile(chart, root / "assets/stages" / chart.name)
        with database_maintenance.guard(root), deterministic_tokens(seed):
            registered = manage.register_mv_song(
                root, region="gl", live_id=live_id, template_live_id=template["liveId"],
                template_asset_id=template["assetId"], title=title, timelines={"android": timeline},
                originals={"android": stock_timeline}, audio=audio, jacket=jacket)
            check(registered["liveId"] == live_id, "The song was not registered under its allocated live id.")
            receipt = link_parts(root, live_id, template=template, roster=roster, bodies=bodies, body_keys=body_keys,
                                 stage=stage, stage_stock=stage_stock, picker_stage=picker_stage,
                                 profile_live=profile_live, updated_at=updated_at, slots=slots,
                                 source_x=source_x, source_group=source_group, source_unit=source_unit,
                                 stage_effect=stage_effect)
        expected = "title card" if jacket is not None else "SIFAS match"
        check(receipt["profile"]["decided"]["jacket_asset_path"] == expected,
              "The registered song lost its jacket.")
        check({path.name: digest(path) for path in sources} == hashes, "A stock catalog changed during registration.")
        if stage_slot is not None:
            receipt["donorCleanup"] = cleanup
        receipt.update(liveId=live_id, title=title, templateLive=template["liveId"],
                       templateAsset=template["assetId"], chartSha256=digest(chart),
                       packs={path.name: digest(path) for path in sorted((root / "static").iterdir())},
                       sourceCatalogSha256=hashes, preflight=preflight(root, live_id, receipt))
        (root / "registration.json").write_text(json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
        root.rename(output)
    return receipt
