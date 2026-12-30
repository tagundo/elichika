"""Two songs and three stages in the layout of the SIFAC catalog, with their hosted files (no game data).

The Japanese databases differ from the Global ones like the game's do: the packs of the game itself have
other names. One costume also has another number there.
"""
import hashlib
import io
from pathlib import Path
import zipfile

from sifac_catalog import EFFECT, LANGUAGES, Bank
from tests.test_mv_studio_manage import build_root, closing_db

STOCK = "tl2201"  # A pack of the game itself: the iOS catalog of the fixture has tl2201i for the same asset.
JAPANESE_PACKS = {STOCK: "jp" + STOCK}
SUITS = {"gl": {101: 5001, 201: 5002}, "jp": {101: 5001, 201: 5102}}  # member: costume
ASSET_COLUMNS = ["asset_path", "pack_name", "head", "size", "key1", "key2"]


def sha(data):
    return hashlib.sha256(data).hexdigest()


def pack_name(data):
    return f"mvstudio_{sha(data)[:16]}_{sha(data)[16:28]}"


def corrected(original, literal, ops):
    result, used = b"", 0
    for start, length in ops:
        if start < 0:
            result += literal[used:used + length]
            used += length
        else:
            result += original[start:start + length]
    return result


class FakeConverter:
    """Bundles start with "A"; on iOS the same bundle starts with "I" and is a little longer."""

    def __init__(self):
        self.made = []

    def pack(self, source, target):
        data = Path(source).read_bytes()
        return self._write(b"I" + data[1:] + b"ios" if data[:1] == b"A" else data, target)

    def body(self, row, source, difference, target, *, ios):
        data = corrected(Path(source).read_bytes(), difference, row["ops"])
        if (sha(data), len(data)) != (row["sha256"], row["size"]):
            raise ValueError("Corrected pack differs from the catalog")
        return self._write(b"I" + data[1:] + b"ios" if ios else data, target)

    def repair(self, source, target):
        data = Path(source).read_bytes()
        return self._write(b"M" + data[1:], target) if data[:1] == b"I" else None

    def _write(self, data, target):
        self.made.append(Path(target).name)
        Path(target).write_bytes(data)
        return sha(data), len(data)


class FakeKit:
    def __init__(self, folder, revision=1):
        self.folder = Path(folder)
        self.folder.mkdir(parents=True, exist_ok=True)
        self.data, self.patches = {EFFECT: b"A neutral effect"}, {}
        self.info = {"schema": 1, "controls": {}, "units": [], "files": {}, "tables": self._tables()}
        self.packs = {language: set() for language in LANGUAGES}
        for code, title, stage in (("0001", "First", "st001"), ("0101", "Second", "st101")):
            self._song(code, title, stage, revision)
        for code in ("st001", "st002", "st101"):
            self._stage(code)
        self._finish()
        self.catalog = Bank(self.info)

    # the interface of sifac_catalog.Kit
    def read(self, name):
        return self.data[name]

    def effect(self):
        data = self.data[EFFECT]
        return pack_name(data), sha(data), len(data)

    def patch(self, code):
        return self.patches[code]

    def difference(self, code):
        return self.data[code]

    # making the catalog
    def _tables(self):
        master = {
            "_elichika_mv_studio_song": ["live_id", "source_live_id", "asset_3d_id", "title"],
            "_elichika_sifac_song": ["live_id", "build", "source_digest", "program_digest"],
            "m_live": ["live_id", "is_2d_live", "music_id", "bgm_path", "chorus_bgm_path", "live_member_mapping_id",
                       "name", "pronunciation", "member_group", "member_unit", "original_deck_name", "copyright",
                       "source", "jacket_asset_path", "background_asset_path", "display_order"],
            "m_live_3d_asset": ["id", "timeline", "live_stage_master_id", "stage_effect_asset_path",
                                "live_prop_skeleton_asset_path", "quality_setitng_set_id", "shader_variant_asset_path"],
            "m_live_mv": ["live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"],
            "m_live_difficulty": ["live_difficulty_id", "live_id", "live_3d_asset_master_id", "live_difficulty_type",
                                  "unlock_pattern", "target_voltage", "consumed_lp", "difficulty_const_master_id",
                                  "updated_at", "skip_master_id", "autoplay_requirement_id", "is_count_target"],
            "m_live_difficulty_const": ["id", "sp_gauge_length", "note_stamina_reduce"],
            "m_live_stage": ["id", "stage_model_asset_path", "scene_name"],
            "m_live_member_mapping": ["mapping_id", "position", "member_master_id", "suit_master_id"],
        }
        assets = {
            "live_timeline": ASSET_COLUMNS, "live_timeline_dependency": ["asset_path", "dependency"],
            "stage": ASSET_COLUMNS, "stage_dependency": ["asset_path", "dependency"], "stage_effect": ASSET_COLUMNS,
            "texture": ASSET_COLUMNS, "m_asset_sound": ["sheet_name", "acb_pack_name", "awb_pack_name"],
            "m_asset_pack": ["pack_name", "auto_delete"], "m_asset_package": ["package_key", "version", "pack_num"],
            "m_asset_package_mapping": ["package_key", "pack_name", "file_size", "metapack_name", "metapack_offset",
                                        "category"],
        }
        tables = {"masterdata.db": {table: [columns, []] for table, columns in master.items()}}
        for language in LANGUAGES:
            tables[f"asset_a_{language}.db"] = {table: [columns, []] for table, columns in assets.items()}
            tables[f"dictionary_{language}_k.db"] = {"m_dictionary": [["id", "message"], []]}
        return tables

    def _master(self, table, *row):
        self.info["tables"]["masterdata.db"][table][1].append(list(row))

    def _asset(self, table, *row):
        for language in LANGUAGES:
            rows = self.info["tables"][f"asset_a_{language}.db"][table][1]
            if list(row) not in rows:
                rows.append(list(row))

    def _bundle(self, table, key, data):
        self._asset(table, key, pack_name(data), 0, len(data), 0, 0)
        self._asset("m_asset_pack", pack_name(data), 0)

    def _package(self, key, packs, category=0):
        for name, size in packs.items():
            self._asset("m_asset_package_mapping", key, name, size, None, 0, category)

    def _patch(self, code, original):
        self.data[code] = b"fixed-" + code.encode()
        ops = [[0, 6], [-1, len(self.data[code])], [10, len(original) - 10]]
        result = corrected(original, self.data[code], ops)
        self.patches[code] = {"asset": code, "source": pack_name(original), "pack": pack_name(result), "ops": ops,
                              "sha256": sha(result), "size": len(result)}
        return result

    def _song(self, code, title, stage, revision):
        live = 93000 + int(code)
        asset, chart = live * 100 + 1, live * 1000 + 301
        packs = {name: f"{kind} {name} of {code}".encode() for name, kind in (
            ("timeline", "A"), ("dance", "A"), ("acb", "@"), ("awb", "@"), ("chorus", "@"), ("jacket", "P"))}
        packs["dance"] += b"." * revision
        name = f"k.elichika_mv_studio_{live}"
        self._master("_elichika_mv_studio_song", live, 21, asset, f"{title} (SIFAC {code})")
        self._master("_elichika_sifac_song", live, revision, "s", "p")
        self._master("m_live", live, 0, live, f"music_{live}", f"music_{live}_SABI", 11, name, name, 1, None, None, name,
                     None, f"jk{code}", "bg", live)
        self._master("m_live_3d_asset", asset, f"T{code}", 1900000000 + int(stage[2:]), "neutral", None, 3, None)
        for position, picker in enumerate((1000601, 1000702, 1000801), 1):  # special, hall, outdoor, as in the catalog
            self._master("m_live_mv", live, picker, position, asset)
        self._master("m_live_difficulty", chart, live, asset, 30, 1, 1000 * revision, 15, chart, 0, 16001, None, 1)
        self._master("m_live_difficulty_const", chart, 4000, 10)
        member = 101 if code < "0100" else 201
        self._master("m_live_member_mapping", live, 1, member, SUITS["gl"][member])
        for language in LANGUAGES:
            self.info["tables"][f"dictionary_{language}_k.db"]["m_dictionary"][1].append([name[2:], title])
        effect, body = self.data[EFFECT], self._patch(code, packs["timeline"])
        self._bundle("live_timeline", f"T{code}", body)
        self._bundle("live_timeline", f"D{code}", packs["dance"])
        self._bundle("stage_effect", "neutral", effect)
        self._bundle("texture", f"jk{code}", packs["jacket"])
        for key in (f"D{code}", "stock-dance"):
            self._asset("live_timeline_dependency", f"T{code}", key)
        self._asset("m_asset_sound", f"music_{live}", pack_name(packs["acb"]), pack_name(packs["awb"]))
        self._asset("m_asset_sound", f"music_{live}_SABI", pack_name(packs["chorus"]), None)
        for data in (packs["acb"], packs["awb"], packs["chorus"]):
            self._asset("m_asset_pack", pack_name(data), 0)
        self._package(f"live:{asset}", {**{pack_name(data): len(data) for data in (body, packs["dance"], effect)}, STOCK: 300})
        self._package(f"music:{live}", {pack_name(data): len(data) for data in (packs["acb"], packs["awb"])})
        self._package("main", {pack_name(packs["chorus"]): len(packs["chorus"])}, 6)
        self._package("main", {pack_name(packs["jacket"]): len(packs["jacket"])}, 8)
        members = {f"assets/stages/{chart}.json": f'{{"revision":{revision}}}'.encode(),
                   **{"static/" + pack_name(data): data for data in packs.values()}}
        content = io.BytesIO()
        with zipfile.ZipFile(content, "w") as archive:
            for member in sorted(members):
                archive.writestr(zipfile.ZipInfo(member), members[member])
        self._unit(code, "songs", f"song_{code}.zip", content.getvalue(), members)

    def _stage(self, code):
        stage, original = 1900000000 + int(code[2:]), f"A stage {code} as it is hosted".encode()
        body = self._patch(code, original)
        self._master("m_live_stage", stage, f"sfbody_{code}", f"scene_{code}")
        self._bundle("stage", f"sfbody_{code}", body)
        self._asset("stage_dependency", f"sfbody_{code}", "stock-shader")
        self._package(f"live:{stage}", {pack_name(body): len(body)})
        self._unit(code, "stages", f"stage_{code}.bin", original, {"static/" + pack_name(original): original})

    def _unit(self, code, kind, file, content, members):
        (self.folder / file).write_bytes(content)
        self.info["units"].append({"code": code, "kind": kind, "file": file, "sha256": sha(content), "size": len(content),
                                   "members": sorted(members)})
        for name, data in members.items():
            self.info["files"][name] = [kind, Path(name).name, sha(data), len(data)]

    def _finish(self):
        import mv_studio_manage as manage
        for language in LANGUAGES:
            tables = self.info["tables"][f"asset_a_{language}.db"]
            columns, rows = tables["m_asset_package_mapping"]
            packages = {}
            for row in rows:
                if row[0] != "main":
                    packages.setdefault(row[0], []).append(dict(zip(columns, row)))
            tables["m_asset_package"][1] = [[key, manage._package_version(entries), len(entries)]
                                            for key, entries in packages.items()]


def make_root(root):
    """The synthetic GL and JP server of the MV Studio tests with the columns and tables SIFAC uses beside."""
    root = build_root(root)
    for region in ("gl", "jp"):
        folder = root / "assets/db" / region
        with closing_db(folder / "masterdata.db") as db:
            db.executescript("""ALTER TABLE m_live_stage ADD COLUMN scene_name TEXT;
ALTER TABLE m_live_difficulty ADD COLUMN skip_master_id INTEGER;
ALTER TABLE m_live_difficulty ADD COLUMN autoplay_requirement_id INTEGER;
ALTER TABLE m_live_difficulty ADD COLUMN is_count_target INTEGER;
CREATE TABLE m_live_member_mapping (mapping_id INTEGER NOT NULL, position INTEGER NOT NULL, member_master_id INTEGER NOT NULL,
 suit_master_id INTEGER NOT NULL, PRIMARY KEY (mapping_id, member_master_id));
CREATE TABLE m_member (id INTEGER NOT NULL PRIMARY KEY);
INSERT INTO m_member VALUES (101),(201);
CREATE TABLE m_suit (id INTEGER NOT NULL PRIMARY KEY, member_m_id INTEGER NOT NULL, model_asset_path TEXT NOT NULL);
CREATE TABLE m_live_quality_setting (set_id INTEGER NOT NULL PRIMARY KEY);
INSERT INTO m_live_quality_setting VALUES (3);
CREATE TABLE m_live_skip_requirement (id INTEGER NOT NULL PRIMARY KEY);
INSERT INTO m_live_skip_requirement VALUES (16001);
INSERT INTO m_live SELECT 42030,is_2d_live,music_id,bgm_path,chorus_bgm_path,live_member_mapping_id,name,pronunciation,member_group,
 member_unit,original_deck_name,copyright,source,jacket_asset_path,background_asset_path,42030 FROM m_live WHERE live_id=25;
INSERT INTO m_live_stage VALUES (1000601,'s61','special'),(1000702,'s72','hall'),(1000801,'s81','outdoor');""")
            db.executemany("INSERT INTO m_suit VALUES (?,?,?)",
                           [(suit, member, f"model{member}") for member, suit in SUITS[region].items()])
        for path in folder.glob("asset_*.db"):
            with closing_db(path) as db:
                db.executescript("""CREATE TABLE stage (asset_path TEXT NOT NULL PRIMARY KEY, pack_name TEXT NOT NULL,
 head INTEGER NOT NULL, size INTEGER NOT NULL, key1 INTEGER NOT NULL, key2 INTEGER NOT NULL);
CREATE TABLE stage_dependency (asset_path TEXT NOT NULL, dependency TEXT NOT NULL, PRIMARY KEY (asset_path, dependency));
INSERT INTO stage VALUES ('stock-shader','misc',0,10,1,1);
INSERT INTO live_timeline VALUES ('stock-dance','misc',10,10,1,1);
INSERT INTO texture VALUES ('bg','misc',20,10,1,1);""")
                if region == "jp":
                    for table in ("live_timeline", "m_asset_package_mapping", "m_asset_pack"):
                        db.execute(f"UPDATE {table} SET pack_name='jp'||pack_name WHERE pack_name GLOB 'tl*'")
    return root
