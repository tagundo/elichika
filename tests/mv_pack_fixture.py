"""A small GL runtime with the real catalog keys, and .sifasmv packs that install into it for real.

The schemas copy the primary keys and the columns the installer and Remove MV read from the
2026-12 GL catalogs; the stock rows mimic original game data (3-character asset keys, a ``main``
package whose header version is not its listing hash). Packs are built as row deltas against
that stock state, like the MV pack builder exports them, so install_package runs unmocked.
"""

from contextlib import closing
from hashlib import sha1, sha256
import json
from pathlib import Path
import sqlite3
import struct
import zlib
from zipfile import ZipFile

from live_install_core import encrypt_bytes
import mv_song_catalog_delta as catalog_delta
import mv_song_pack


GL = Path("assets/db/gl")
LANGUAGES = ("en", "ko", "zh")
ASSET_CATALOGS = tuple(f"asset_{platform}_{language}.db" for language in LANGUAGES for platform in "ai")
DICTIONARIES = tuple(f"dictionary_{language}_k.db" for language in LANGUAGES)
STOCK_MAIN_VERSION = "59334a33d2739ac43f1d891cb54812a2e0156d2d"
STOCK_MAIN = [("aaa111", 100, 6), ("bbb222", 200, 6), ("ccc333", 300, 8)]
STOCK_PACKS = ("aaa111", "bbb222", "ccc333", "ddd444", "eee555")
HOME_SUITS = {1: 100011001, 6: 100061001, 9: 100091001}
STAGE_SUIT = 400063008  # a stock costume of member 6, used by stock song 1001
SONG_COLUMNS = ["live_id", "source_live_id", "asset_3d_id", "title", "schema_version", "template_asset_id",
                "credit", "revision", "updated_at", "owned", "fingerprints"]

MASTER_SQL = """
CREATE TABLE m_live(live_id INTEGER NOT NULL, is_2d_live INTEGER NOT NULL, music_id INTEGER NOT NULL,
  bgm_path TEXT NOT NULL, chorus_bgm_path TEXT NOT NULL, live_member_mapping_id INTEGER NOT NULL, name TEXT NOT NULL,
  pronunciation TEXT, member_group INTEGER NOT NULL, member_unit INTEGER, original_deck_name TEXT,
  copyright TEXT NOT NULL, source TEXT, jacket_asset_path TEXT NOT NULL, background_asset_path TEXT NOT NULL,
  display_order INTEGER NOT NULL, PRIMARY KEY (live_id), UNIQUE (display_order));
CREATE TABLE m_live_3d_asset(id INTEGER NOT NULL, timeline TEXT NOT NULL, live_stage_master_id INTEGER NOT NULL,
  stage_effect_asset_path TEXT NOT NULL, live_prop_skeleton_asset_path TEXT, quality_setitng_set_id INTEGER NOT NULL,
  shader_variant_asset_path TEXT, PRIMARY KEY (id));
CREATE TABLE m_live_mv(live_id INTEGER NOT NULL, live_stage_master_id INTEGER NOT NULL, position INTEGER NOT NULL,
  live_3d_asset_master_id INTEGER NOT NULL, PRIMARY KEY (live_id, live_stage_master_id), UNIQUE (live_id, position));
CREATE TABLE m_live_stage(id INTEGER NOT NULL, stage_model_asset_path TEXT NOT NULL, stage_name TEXT NOT NULL,
  scene_name TEXT NOT NULL, stage_thumbnail_asset_path TEXT NOT NULL, stage_background_asset_path TEXT NOT NULL,
  PRIMARY KEY (id));
CREATE TABLE m_live_member_mapping(mapping_id INTEGER NOT NULL, position INTEGER NOT NULL,
  member_master_id INTEGER NOT NULL, is_center INTEGER NOT NULL, card_position INTEGER NOT NULL,
  suit_master_id INTEGER, x_2d INTEGER NOT NULL, y_2d INTEGER NOT NULL, z_2d INTEGER NOT NULL,
  PRIMARY KEY (mapping_id, member_master_id), UNIQUE (mapping_id, position), UNIQUE (mapping_id, card_position));
CREATE TABLE m_suit(id INTEGER NOT NULL, member_m_id INTEGER NOT NULL, name TEXT NOT NULL,
  thumbnail_image_asset_path TEXT NOT NULL, suit_release_route INTEGER NOT NULL, suit_release_value INTEGER NOT NULL,
  model_asset_path TEXT NOT NULL, display_order INTEGER NOT NULL, PRIMARY KEY (id));
CREATE TABLE m_member_init(member_m_id INTEGER NOT NULL, suit_m_id INTEGER NOT NULL, PRIMARY KEY (member_m_id));
CREATE TABLE m_card(id INTEGER NOT NULL, member_m_id INTEGER NOT NULL, PRIMARY KEY (id));
CREATE TABLE m_live_difficulty(live_difficulty_id INTEGER NOT NULL, live_id INTEGER NOT NULL,
  live_3d_asset_master_id INTEGER, live_difficulty_type INTEGER NOT NULL, unlock_pattern INTEGER NOT NULL,
  difficulty_const_master_id INTEGER NOT NULL, autoplay_requirement_id INTEGER, skip_master_id INTEGER,
  is_count_target INTEGER NOT NULL, PRIMARY KEY (live_difficulty_id));
CREATE TABLE m_live_difficulty_const(id INTEGER NOT NULL, sp_gauge_length INTEGER NOT NULL, PRIMARY KEY (id));
CREATE TABLE m_live_difficulty_mission(live_difficulty_master_id INTEGER NOT NULL, position INTEGER NOT NULL,
  target_type INTEGER NOT NULL, PRIMARY KEY (live_difficulty_master_id, position));
CREATE TABLE m_live_evaluation_drop(live_difficulty_master_id INTEGER NOT NULL, evaluation_type INTEGER NOT NULL,
  PRIMARY KEY (live_difficulty_master_id, evaluation_type));
CREATE TABLE m_live_visible_definition(live_m_id INTEGER NOT NULL, safe_swing_bone INTEGER,
  live_mixer_base_mode INTEGER, live_enable_skin_merge INTEGER, PRIMARY KEY (live_m_id));
CREATE TABLE m_jacket(music_id INTEGER NOT NULL, jacket_asset_path TEXT NOT NULL, PRIMARY KEY (music_id));
CREATE TABLE m_suit_view(suit_master_id INTEGER NOT NULL, view_status INTEGER NOT NULL,
  model_asset_path TEXT NOT NULL, PRIMARY KEY (suit_master_id, view_status));
CREATE TABLE m_suit_attach(suit_master_id INTEGER NOT NULL, original_suit_master_id INTEGER NOT NULL,
  attach_key TEXT NOT NULL, PRIMARY KEY (suit_master_id));
CREATE TABLE m_live_override_member_mapping(mapping_id INTEGER NOT NULL, position INTEGER NOT NULL,
  suit_master_id INTEGER, PRIMARY KEY (mapping_id, position));
CREATE TABLE m_live_difficulty_override_member_mapping(difficulty_id INTEGER NOT NULL, position INTEGER NOT NULL,
  suit_master_id INTEGER, PRIMARY KEY (difficulty_id, position));
"""

ASSET_SQL = """
CREATE TABLE m_asset_pack(pack_name TEXT NOT NULL, auto_delete INTEGER NOT NULL, PRIMARY KEY (pack_name));
CREATE TABLE m_asset_package(package_key TEXT NOT NULL, version TEXT NOT NULL, pack_num INTEGER NOT NULL,
  PRIMARY KEY (package_key));
CREATE TABLE m_asset_package_mapping(package_key TEXT NOT NULL, pack_name TEXT NOT NULL, file_size INTEGER NOT NULL,
  metapack_name TEXT NULL, metapack_offset INTEGER NOT NULL, category INTEGER NOT NULL,
  PRIMARY KEY (package_key, pack_name));
CREATE TABLE m_asset_sound(sheet_name TEXT NOT NULL, acb_pack_name TEXT, awb_pack_name TEXT, PRIMARY KEY (sheet_name));
CREATE TABLE pack_category(pack_name TEXT NOT NULL, category INTEGER NOT NULL, file_size INTEGER NOT NULL,
  PRIMARY KEY (pack_name, category));
""" + "".join(f"""
CREATE TABLE {table}(asset_path TEXT NOT NULL, pack_name TEXT NOT NULL, head INTEGER NOT NULL, size INTEGER NOT NULL,
  key1 INTEGER NOT NULL, key2 INTEGER NOT NULL, PRIMARY KEY (asset_path));
""" for table in ("live_timeline", "stage", "stage_effect", "texture", "member_model", "live_prop_skeleton",
                  "shader")) + "".join(f"""
CREATE TABLE {table}_dependency(asset_path TEXT NOT NULL, dependency TEXT NOT NULL,
  PRIMARY KEY (asset_path, dependency));
""" for table in ("live_timeline", "stage", "member_model", "live_prop_skeleton"))


def _connect(path):
    return closing(sqlite3.connect(path))


def listing(rows):
    text = "".join(f"{name}\0{size}\n" for name, size in sorted(rows))
    return sha1(text.encode()).hexdigest()


def make_stock(root):
    """A stopped GL runtime holding one stock 3D song (1001) and nothing modded."""
    folder = Path(root) / GL
    folder.mkdir(parents=True, exist_ok=True)
    with _connect(folder / "masterdata.db") as db, db:
        db.executescript(MASTER_SQL)
        db.execute("INSERT INTO m_live VALUES (1001,0,1001,'music_1001','music_1001_SABI',1001,'k.song_name_1001',"
                   "NULL,1,NULL,NULL,'k.c',NULL,'`/','SI',1001)")
        db.executemany("INSERT INTO m_live_stage VALUES (?,?,'k.stage','bg0001','LSj','z@')",
                       [(1000601, "s61"), (1000702, "s72"), (1000801, "s81")])
        db.execute("INSERT INTO m_live_3d_asset VALUES (100101,'t11',1000601,'e1',NULL,3,NULL)")
        db.execute("INSERT INTO m_live_mv VALUES (1001,1000601,1,100101)")
        db.execute("INSERT INTO m_live_difficulty VALUES (1001101,1001,100101,10,1,1001101,NULL,NULL,1)")
        db.execute("INSERT INTO m_live_difficulty_const VALUES (1001101,100)")
        db.execute("INSERT INTO m_live_member_mapping VALUES (1001,1,6,1,1,?,0,0,0)", (STAGE_SUIT,))
        db.executemany("INSERT INTO m_suit VALUES (?,?,'k.suit','thumb',1,0,?,1)",
                       [(100011001, 1, "m11"), (100061001, 6, "m61"), (STAGE_SUIT, 6, "m68"), (100091001, 9, "m91")])
        db.executemany("INSERT INTO m_member_init VALUES (?,?)", sorted(HOME_SUITS.items()))
        db.executemany("INSERT INTO m_card VALUES (?,?)", [(200061001, 6), (200011001, 1), (200091001, 9)])
        db.execute("INSERT INTO m_jacket VALUES (1001,'`/')")
    for name in DICTIONARIES:
        with _connect(folder / name) as db, db:
            db.execute("CREATE TABLE m_dictionary(id TEXT NOT NULL, message TEXT NOT NULL, PRIMARY KEY (id))")
            db.execute("INSERT INTO m_dictionary VALUES ('song_name_1001','Stock song')")
    for name in ASSET_CATALOGS:
        with _connect(folder / name) as db, db:
            db.executescript(ASSET_SQL)
            db.executemany("INSERT INTO m_asset_pack VALUES (?,0)", [(pack,) for pack in STOCK_PACKS])
            db.execute("INSERT INTO m_asset_package VALUES ('main',?,?)", (STOCK_MAIN_VERSION, len(STOCK_MAIN)))
            db.executemany("INSERT INTO m_asset_package_mapping VALUES ('main',?,?,NULL,0,?)", STOCK_MAIN)
            db.execute("INSERT INTO m_asset_package VALUES ('live:100101',?,1)", (listing([("ddd444", 400)]),))
            db.execute("INSERT INTO m_asset_package_mapping VALUES ('live:100101','ddd444',400,NULL,0,0)")
            db.execute("INSERT INTO m_asset_package VALUES ('music:1001',?,1)", (listing([("eee555", 500)]),))
            db.execute("INSERT INTO m_asset_package_mapping VALUES ('music:1001','eee555',500,NULL,0,6)")
            db.execute("INSERT INTO m_asset_sound VALUES ('music_1001','eee555','eee555'),"
                       "('music_1001_SABI','aaa111','bbb222')")
            db.execute("INSERT INTO live_timeline VALUES ('t11','ddd444',0,10,1,2)")
            db.executemany("INSERT INTO stage VALUES (?,'ddd444',10,10,1,2)", [("s61",), ("s72",), ("s81",)])
            db.execute("INSERT INTO stage_effect VALUES ('e1','ddd444',20,10,1,2)")
            db.execute("INSERT INTO texture VALUES ('`/','ccc333',0,300,1,2)")
            db.execute("INSERT INTO shader VALUES ('sh1','eee555',0,10,1,2)")
            db.executemany("INSERT INTO member_model VALUES (?,'eee555',10,10,1,2)",
                           [("m11",), ("m61",), ("m68",), ("m91",)])
    return folder


def _name(*parts):
    digest = sha256("/".join(map(str, parts)).encode()).hexdigest()
    return f"mvstudio_{digest[:16]}_{digest[16:28]}"


def _hex(length, *parts):
    return sha256("/".join(map(str, parts)).encode()).hexdigest()[:length]


def bundle(text, *, shader=False):
    """A small encrypted Android bundle. With a shader (it has no type tree) no converter can read it."""
    from test_sifac_ios_pack import serialized, unityfs

    files = {f"CAB-{index}": serialized([(1, 48 if shader else 142, text.encode() * 3)]) for index in range(2)}
    return bytes(encrypt_bytes(unityfs(files)))


def jacket_png():
    header = struct.pack(">II", 400, 400) + bytes((8, 6, 0, 0, 0))
    chunk = b"IHDR" + header
    return b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + chunk + struct.pack(">I", zlib.crc32(chunk))


def _entry(columns, key, rows, *, old=None):
    pairs = [[None, list(row)] for row in rows]
    if old is not None:
        pairs = [[list(before), list(after)] for before, after in old] + pairs
    return {"columns": columns, "primaryKey": key, "rows": pairs}


class Song:
    """One version of a pack song: its catalog delta and the files the pack carries.

    ``unity``: its timeline, stage, effect and costume are Unity bundles ("shader": the timeline is one that
    cannot be converted for iOS) instead of text."""

    def __init__(self, live, *, revision=1, title="Test MV", stage=True, effect=True, suit=False, jacket=False,
                 variants=None, music=None, stage_of=None, unity=False):
        self.live, self.asset, self.difficulty = live, live * 100 + 1, live * 1000 + 301
        self.revision, self.title = revision, title
        variants = variants or {}
        roles = ["timeline", "acb", "awb", "sabi_acb", "sabi_awb"]
        roles += ["stage"] * stage + ["effect"] * effect + ["jacket"] * jacket + ["suit"] * suit
        self.packs = {role: _name(live, role, variants.get(role, "a")) for role in roles}
        stage_owner = stage_of or live  # another song's stage: the same rows and stage pack
        if stage:
            self.packs["stage"] = _name(stage_owner, "stage", variants.get("stage", "a"))
        self.payload = {}
        for role, pack in self.packs.items():
            self.payload[pack] = (encrypt_bytes(jacket_png()) if role == "jacket"
                                  else bundle(pack, shader=(unity, role) == ("shader", "timeline"))
                                  if unity and role in ("timeline", "stage", "effect", "suit")
                                  else (pack + ":" + role).encode() * (3 + len(role)))
        size = {role: len(self.payload[pack]) for role, pack in self.packs.items()}
        self.music = music or live - 2000
        sheets = (f"music_{self.music}", f"music_{self.music}_SABI")
        self.timeline = _hex(8, live, "timeline", variants.get("timeline", "a"))
        self.timeline_dep = _hex(8, live, "timeline-dep", variants.get("timeline", "a"))
        self.stage_id = 1_900_000_000 + stage_owner % 100_000 if stage else 1000601
        self.stage_model = "mvstage_" + _hex(16, stage_owner, "stage", variants.get("stage", "a")) if stage else None
        self.effect = "mvstagefx_" + _hex(16, live, "effect", variants.get("effect", "a")) if effect else "e1"
        self.jacket = _hex(8, live, "jacket") if jacket else "`/"
        self.suit = 1_000_000_000 + live * 10 + 1 if suit else None
        self.model = f"elichika_mv_suit_{live}_1" if suit else None
        dictionary = f"elichika_mv_studio_{live}"
        owned = {"assets": [self.asset], "dictionary": [dictionary]}
        if effect:
            owned["stageEffects"] = [self.effect]
        if jacket:
            owned["textures"] = [self.jacket]
        if suit:
            owned.update(suits=[self.suit], memberModels=[self.model])
        master = {
            "_elichika_mv_studio_song": _entry(SONG_COLUMNS, ["live_id"], [(
                live, 1001, self.asset, title, 2, 100101, None, revision, 1796632391,
                json.dumps(owned, sort_keys=True, separators=(",", ":")), "{}")]),
            "m_live": _entry(["live_id", "is_2d_live", "music_id", "bgm_path", "chorus_bgm_path",
                              "live_member_mapping_id", "name", "pronunciation", "member_group", "member_unit",
                              "original_deck_name", "copyright", "source", "jacket_asset_path",
                              "background_asset_path", "display_order"], ["live_id"], [(
                live, 0, self.music, *sheets, live, "k." + dictionary, "k." + dictionary, 1, None,
                "k.m_dic_member_name_6", "k.c", None, self.jacket, "SI", live * 10)]),
            "m_live_3d_asset": _entry(["id", "timeline", "live_stage_master_id", "stage_effect_asset_path",
                                       "live_prop_skeleton_asset_path", "quality_setitng_set_id",
                                       "shader_variant_asset_path"], ["id"],
                                      [(self.asset, self.timeline, self.stage_id, self.effect, None, 3, None)]),
            "m_live_difficulty": _entry(["live_difficulty_id", "live_id", "live_3d_asset_master_id",
                                         "live_difficulty_type", "unlock_pattern", "difficulty_const_master_id",
                                         "autoplay_requirement_id", "skip_master_id", "is_count_target"],
                                        ["live_difficulty_id"],
                                        [(self.difficulty, live, self.asset, 30, 1, self.difficulty, None, None, 1)]),
            "m_live_difficulty_const": _entry(["id", "sp_gauge_length"], ["id"], [(self.difficulty, 100)]),
            "m_live_difficulty_mission": _entry(["live_difficulty_master_id", "position", "target_type"],
                                                ["live_difficulty_master_id", "position"],
                                                [(self.difficulty, 1, 1), (self.difficulty, 2, 1)]),
            "m_live_mv": _entry(["live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"],
                                ["live_id", "live_stage_master_id"],
                                [(live, 1000601, 1, self.asset), (live, 1000702, 2, self.asset)]),
            "m_live_member_mapping": _entry(["mapping_id", "position", "member_master_id", "is_center",
                                             "card_position", "suit_master_id", "x_2d", "y_2d", "z_2d"],
                                            ["mapping_id", "member_master_id"],
                                            [(live, 1, 6, 1, 1, self.suit or STAGE_SUIT, 0, -5000, -5000)]),
            "m_live_visible_definition": _entry(["live_m_id", "safe_swing_bone", "live_mixer_base_mode",
                                                 "live_enable_skin_merge"], ["live_m_id"], [(live, 1, 2, 1)]),
        }
        if stage:
            master["m_live_stage"] = _entry(["id", "stage_model_asset_path", "stage_name", "scene_name",
                                             "stage_thumbnail_asset_path", "stage_background_asset_path"], ["id"],
                                            [(self.stage_id, self.stage_model, "k.stage", "bg0006", "LSj", "z@")])
        if suit:
            master["m_suit"] = _entry(["id", "member_m_id", "name", "thumbnail_image_asset_path", "suit_release_route",
                                       "suit_release_value", "model_asset_path", "display_order"], ["id"],
                                      [(self.suit, 6, "k.suit", "thumb", 2, 0, self.model, 1)])
        catalogs = {"masterdata.db": master}
        for name in DICTIONARIES:
            catalogs[name] = {"m_dictionary": _entry(["id", "message"], ["id"], [(dictionary, title)])}
        mapping = {f"live:{self.asset}": [(self.packs["timeline"], size["timeline"], 0), ("ddd444", 400, 0)],
                   f"music:{live}": [(self.packs["acb"], size["acb"], 6), (self.packs["awb"], size["awb"], 6)]}
        if effect:
            mapping[f"live:{self.asset}"].append((self.packs["effect"], size["effect"], 0))
        if stage:
            mapping[f"live:{self.stage_id}"] = [(self.packs["stage"], size["stage"], 0), ("ddd444", 400, 0)]
        if suit:
            mapping[f"suit:{self.suit}"] = [(self.packs["suit"], size["suit"], 3)]
        main = [(self.packs["sabi_acb"], size["sabi_acb"], 6), (self.packs["sabi_awb"], size["sabi_awb"], 6)]
        if jacket:
            main.append((self.packs["jacket"], size["jacket"], 8))
        mapping_rows = [(key, pack, file_size, None, 0, category) for key, rows in mapping.items()
                        for pack, file_size, category in rows]
        mapping_rows += [("main", pack, file_size, None, 0, category) for pack, file_size, category in main]
        headers = [(key, listing([(pack, file_size) for pack, file_size, _ in rows]), len(rows))
                   for key, rows in mapping.items()]
        new_main = listing(STOCK_MAIN_ROWS + [(pack, file_size) for pack, file_size, _ in main])
        asset = {
            "m_asset_pack": _entry(["pack_name", "auto_delete"], ["pack_name"],
                                   [(pack, 0) for pack in sorted(self.packs.values())]),
            "m_asset_package": _entry(["package_key", "version", "pack_num"], ["package_key"], headers, old=[(
                ("main", STOCK_MAIN_VERSION, len(STOCK_MAIN)), ("main", new_main, len(STOCK_MAIN) + len(main)))]),
            "m_asset_package_mapping": _entry(["package_key", "pack_name", "file_size", "metapack_name",
                                               "metapack_offset", "category"], ["package_key", "pack_name"],
                                              mapping_rows),
            "m_asset_sound": _entry(["sheet_name", "acb_pack_name", "awb_pack_name"], ["sheet_name"], [
                (sheets[0], self.packs["acb"], self.packs["awb"]),
                (sheets[1], self.packs["sabi_acb"], self.packs["sabi_awb"])]),
            "live_timeline": _entry(ASSET_COLUMNS, ["asset_path"], [
                (self.timeline, self.packs["timeline"], 0, size["timeline"] if unity else 10, 0, 0),
                (self.timeline_dep, self.packs["timeline"], *((0, size["timeline"]) if unity else (10, 10)), 0, 0)]),
            "live_timeline_dependency": _entry(["asset_path", "dependency"], ["asset_path", "dependency"],
                                               [(self.timeline, self.timeline_dep)]),
        }
        if stage:
            asset["stage"] = _entry(ASSET_COLUMNS, ["asset_path"], [
                (self.stage_model, self.packs["stage"], 0, size["stage"] if unity else 10, 0, 0)])
            asset["stage_dependency"] = _entry(["asset_path", "dependency"], ["asset_path", "dependency"],
                                               [(self.stage_model, "s61")])
        if effect:
            asset["stage_effect"] = _entry(ASSET_COLUMNS, ["asset_path"],
                                           [(self.effect, self.packs["effect"], 0, size["effect"], 0, 0)])
        if jacket:
            asset["texture"] = _entry(ASSET_COLUMNS, ["asset_path"],
                                      [(self.jacket, self.packs["jacket"], 0, size["jacket"], 0, 0)])
        if suit:
            asset["member_model"] = _entry(ASSET_COLUMNS, ["asset_path"],
                                           [(self.model, self.packs["suit"], 0, size["suit"], 0, 0)])
            asset["member_model_dependency"] = _entry(["asset_path", "dependency"], ["asset_path", "dependency"],
                                                      [(self.model, "sh1")])
        for name in ASSET_CATALOGS:
            catalogs[name] = json.loads(json.dumps(asset))
        self.delta = {"format": catalog_delta.SCHEMA, "catalogs": catalogs}
        catalog_delta.validate_delta(self.delta, live_id=live, asset_id=self.asset,
                                     pack_names=set(self.packs.values()))
        self.catalog = json.dumps(self.delta, sort_keys=True).encode()
        self.digest = sha256(self.catalog).hexdigest()
        self.chart = json.dumps({"live_difficulty_id": self.difficulty, "notes": []}).encode()
        self.files = {f"assets/stages/{self.difficulty}.json": self.chart,
                      **{f"static/{pack}": data for pack, data in self.payload.items()}}

    def review(self):
        return {"schema": 1, "stage": "st013", "stagePack": self.packs["stage"], "timelinePack": self.packs["timeline"],
                "effects": [{"id": "front", "name": "Front", "kind": "monitor", "start": 1.0, "end": 2.0,
                             "state": "parsed"}]}


ASSET_COLUMNS = ["asset_path", "pack_name", "head", "size", "key1", "key2"]
STOCK_MAIN_ROWS = [(pack, size) for pack, size, _ in STOCK_MAIN]


def _descriptor(data):
    return {"bytes": len(data), "sha256": sha256(data).hexdigest()}


def write_pack(path, song, *, predecessors=(), review=False, name=None):
    """A .sifasmv with the standalone target, optionally updating from ``predecessors`` (Song objects)."""
    profile = {"catalog": _descriptor(song.catalog),
               "files": {relative: _descriptor(data) for relative, data in song.files.items()}}
    members = {"catalog/standalone.json": song.catalog}
    members.update({"payload/" + sha256(data).hexdigest(): data for data in song.files.values()})
    if len(predecessors) == 1:
        profile["replaces"] = _descriptor(predecessors[0].catalog)
        members["catalog/standalone.previous.json"] = predecessors[0].catalog
    elif predecessors:
        profile["replaces"] = [_descriptor(old.catalog) for old in predecessors]
        members.update({f"catalog/standalone.previous.{old.digest}.json": old.catalog for old in predecessors})
    manifest = {"schema": mv_song_pack.SCHEMA, "name": name or song.title, "liveId": song.live,
                "assetId": song.asset, "region": "gl", "nativeAssetPlatform": "android",
                "targets": {"standalone": profile}}
    if review:
        manifest["stageReview"] = {"standalone": song.review()}
    members["manifest.json"] = json.dumps(manifest).encode()
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as archive:
        for member, data in members.items():
            archive.writestr(member, data)
    return Path(path)


def make_userdata(root, rows=()):
    """The player tables Remove MV reads and repairs, with JSON-text costume slots like the Go server writes."""
    path = Path(root) / "userdata.db"
    with _connect(path) as db, db:
        db.executescript("""
            CREATE TABLE u_suit(user_id INTEGER, suit_master_id INTEGER, is_new INTEGER,
              PRIMARY KEY(user_id, suit_master_id));
            CREATE TABLE u_member(user_id INTEGER, member_master_id INTEGER, suit_master_id INTEGER,
              PRIMARY KEY(user_id, member_master_id));
            CREATE TABLE u_live_deck(user_id INTEGER, user_live_deck_id INTEGER, """
            + ",".join(f"card_master_id_{slot} TEXT, suit_master_id_{slot} TEXT" for slot in range(1, 10)) + """,
              PRIMARY KEY(user_id, user_live_deck_id));
            CREATE TABLE u_live_mv_deck(user_id INTEGER, live_master_id INTEGER, """
            + ",".join(f"member_master_id_{slot} TEXT, suit_master_id_{slot} TEXT" for slot in range(1, 13)) + """,
              PRIMARY KEY(user_id, live_master_id));
            CREATE TABLE u_live_mv_deck_custom(user_id INTEGER, live_master_id INTEGER, """
            + ",".join(f"member_master_id_{slot} TEXT, suit_master_id_{slot} TEXT" for slot in range(1, 13)) + """,
              PRIMARY KEY(user_id, live_master_id));
            CREATE TABLE u_live_difficulty(user_id INTEGER, live_difficulty_id INTEGER, max_score INTEGER,
              PRIMARY KEY(user_id, live_difficulty_id));
            CREATE TABLE u_play_list(user_id INTEGER, user_play_list_id INTEGER, live_id INTEGER,
              PRIMARY KEY(user_id, user_play_list_id));
            CREATE TABLE u_last_play_live_difficulty_deck(user_id INTEGER, live_difficulty_id INTEGER,
              PRIMARY KEY(user_id, live_difficulty_id));
            CREATE TABLE u_status(user_id INTEGER PRIMARY KEY, last_live_difficulty_id INTEGER,
              max_score_live_difficulty_master_id TEXT, max_combo_live_difficulty_master_id TEXT);
            CREATE TABLE u_start_live_request(user_id INTEGER PRIMARY KEY, live_difficulty_id INTEGER);
            CREATE TABLE u_set_profile(user_id INTEGER PRIMARY KEY, voltage_live_difficulty_id INTEGER,
              commbo_live_difficulty_id INTEGER);
        """)
        db.execute("INSERT INTO u_status VALUES (1, 1001101, 'null', 'null')")
        for suit in (*HOME_SUITS.values(), STAGE_SUIT):
            db.execute("INSERT INTO u_suit VALUES (1, ?, 0)", (suit,))
        for member, suit in HOME_SUITS.items():
            db.execute("INSERT INTO u_member VALUES (1, ?, ?)", (member, suit))
        for sql, values in rows:
            db.execute(sql, values)
    return path


def install(root, pack):
    return mv_song_pack.install_package(root, pack)


def rows(root, catalog, table, where="1", values=()):
    with closing(sqlite3.connect(Path(root, GL, catalog).as_uri() + "?mode=ro", uri=True)) as db:
        return db.execute(f"SELECT * FROM {table} WHERE {where} ORDER BY 1,2", values).fetchall()


def dump(root, *, userdata=True):
    """Every row of every GL catalog (and userdata), for exact before/after comparisons."""
    result = {}
    paths = sorted((Path(root) / GL).glob("*.db"))
    if userdata and (Path(root) / "userdata.db").exists():
        paths.append(Path(root) / "userdata.db")
    for path in paths:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            for (table,) in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name"):
                result[(path.name, table)] = sorted(db.execute(f'SELECT * FROM "{table}"').fetchall(), key=repr)
    return result
