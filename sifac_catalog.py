"""The pinned SIFAC catalogs of Elichika 17.39, 17.45 and 17.46 and the corrections its songs and stages need.

Neither is part of the repository. `sifac_bank_index.json` and the kit made by ci/build_sifac_kit.py
are inputs, named here by size and SHA-256, and anything else is refused before a row of it is used.
"""
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re
import zipfile

CATALOG = ("sifac_bank_index.json", 819927, "359a97fc4d6499dae01c559463a1d42b7c6cc74d9630c97090510c3784e666e3")
KIT = ("kit.json", 1060578, "23f1cd096d27a51ca6f0fe0cdca8e6aaf24da3d9a4cef0d37d38e9ac90b3d866")
# Keep each manifest paired with its own catalog. Never mix revisions.
CATALOG_1745 = (CATALOG[0], 1039903, "07e5706943a38461a4491aea083209ae278beb6386a4294797d5c51bddc003e7")
KIT_1745 = (KIT[0], 1060573, "f563fd20b26d32ed02e00e8f368167facd64b58ac787e217b6ef2ae93d1a0f0e")
CATALOG_1746 = (CATALOG[0], 1039903, "121490340c503617b2675e5a55411bce3656e1068088763d22265c6de0959010")
KIT_1746 = (KIT[0], 1048378, "1c50e8a18dc583b6d9812fa5c3e176915792e46995eb4df64d675ca6bcd16dee")
CATALOG_TRIAL = (CATALOG[0], 1039903, "5424c90a7c8131d9cd846c80949fbbedbc9e465fe508d9b7a154b282104fcfd0")
KIT_TRIAL = (KIT[0], 1048378, "12a69a9dc7963bfe02cddb673459446b5cfa2e953746cf91ad207afa234aa399")
KIT_CATALOGS = {KIT_TRIAL[1:]: CATALOG_TRIAL, KIT[1:]: CATALOG, KIT_1745[1:]: CATALOG_1745, KIT_1746[1:]: CATALOG_1746}
KIT_NAME = "sifac-kit"
EFFECT = "stage-effect.bin"

LANGUAGES = ("en", "ko", "zh")
SONGS, STAGES = 93000, 1900000000
OWN = "mvstudio_"

NOT_THE_CATALOG = "This is not the SIFAC catalog this Elichika version was made for."
NOT_THE_KIT = "This is not the SIFAC kit this Elichika version was made for."
DAMAGED_KIT = "The SIFAC kit is damaged. Choose it again."


def need(ok, reason, detail=""):
    """The first line of a refusal is a fixed sentence the panel can translate."""
    if not ok:
        raise ValueError(f"{reason}\n{detail}" if detail else reason)


def matches(data, size, sha256):
    return len(data) == size and hashlib.sha256(data).hexdigest() == sha256


def live_id(code):
    """The live of a song unit ("0220"), or the stage of a stage unit ("st003")."""
    return STAGES + int(code[2:]) if code.startswith("st") else SONGS + int(code)


def code_of(number):
    """The unit a masterdata id belongs to: a stage, or the song its live, 3D asset or chart id begins with."""
    if number > STAGES:
        return f"st{number - STAGES:03d}"
    while number > 99999:
        number //= 10
    return f"{number - SONGS:04d}"


def read_catalog(data):
    need((len(data), hashlib.sha256(data).hexdigest()) in (CATALOG[1:], CATALOG_1745[1:], CATALOG_1746[1:], CATALOG_TRIAL[1:]), NOT_THE_CATALOG)
    return Bank(json.loads(data))


class Bank:
    """Units (code -> file, members), files (member -> hash) and the complete rows of every table.

    The catalog is one. An installation keeps the part of it that it installed as another.
    """

    def __init__(self, info):
        need(info["schema"] == 1, NOT_THE_CATALOG)
        self.info, self.files, self.tables = info, info["files"], info["tables"]
        self.asset_catalogs = [name for name in self.tables if name.startswith("asset_a_")]
        self.region = "jp" if self.asset_catalogs == ["asset_a_ja.db"] else "gl"
        self.units = {unit["code"]: unit for unit in info["units"]}
        self.songs = sorted(code for code, unit in self.units.items() if unit["kind"] == "songs")
        self.stages = sorted(code for code, unit in self.units.items() if unit["kind"] == "stages")
        master = self.tables["masterdata.db"]
        self._lives = {code_of(row["live_id"]): row for row in records(master["m_live"])}
        self.assets_by_song = defaultdict(dict)
        for row in records(master["m_live_3d_asset"]):
            self.assets_by_song[code_of(row["id"])][row["id"]] = row
        self._models = {code_of(row["id"]): row for row in records(master["m_live_stage"])}
        self._titles = {code_of(row["live_id"]): row["title"] for row in records(master["_elichika_mv_studio_song"])}
        self.packs = defaultdict(set)
        self._owners = {name: self._own(name, tables) for name, tables in self.tables.items()}

    def title(self, song):
        return self._titles[song].removesuffix(f" (SIFAC {song})")

    def default_stage(self, song):
        assets = self.assets_by_song[song]
        # Outdoor keeps the original id, including in three-asset Android catalogs.
        outdoor = assets.get(live_id(song) * 100 + 1) or next(iter(assets.values()))
        return code_of(outdoor["live_stage_master_id"])

    def stage_packs(self):
        """The Android packs that hold the models and shaders of the stages."""
        return {row["pack_name"] for name in self.asset_catalogs for row in records(self.tables[name]["stage"])}

    def group(self, code):
        """The songs and stages of a group go together: μ's below 100, Aqours from there on."""
        stage = code if code.startswith("st") else self.default_stage(code)
        return "Aqours" if int(stage[2:]) >= 100 else "μ's"

    def with_stages(self, codes):
        """The units and the stage each song plays on, in the catalog's order."""
        codes = set(codes)
        need(codes <= self.units.keys(), "Unknown SIFAC song or stage.")
        codes |= {self.default_stage(code) for code in codes if code in self._lives}
        return [code for code in self.units if code in codes]

    def part(self, codes):
        """The bank of some units only. All of them give the catalog itself."""
        units = [unit for unit in self.info["units"] if unit["code"] in codes]
        return Bank({**self.info, "units": units, "tables": self.rows(codes),
                     "files": {name: self.files[name] for name in self.files
                               if any(name in unit["members"] for unit in units)}})

    def rows(self, codes):
        """The rows the given units own, laid out like the catalog's tables."""
        codes = set(codes)
        return {name: {table: [columns, [row for row, owners in zip(rows, self._owners[name][table]) if owners & codes]]
                       for table, (columns, rows) in tables.items()}
                for name, tables in self.tables.items()}

    def owners(self, name, table):
        """A unit that owns each row of a table."""
        return [min(owners, default="") for owners in self._owners[name][table]]

    def _own(self, name, tables):
        if name == "masterdata.db":
            return {table: [{code_of(row[0])} for row in rows] for table, (_, rows) in tables.items()}
        if name.startswith("dictionary_"):
            return {table: [{code_of(int(re.search(r"\d+", row[0])[0]))} for row in rows]
                    for table, (_, rows) in tables.items()}
        return self._own_assets(tables)

    def _own_assets(self, tables):
        """Follow a song from its live and 3D asset, and a stage from its model, to rows and packs."""
        needs = defaultdict(set)
        for row in records(tables["live_timeline_dependency"]):
            needs[row["asset_path"]].add(row["dependency"])
        keys = defaultdict(lambda: defaultdict(set))
        for code, live in self._lives.items():
            for asset in self.assets_by_song[code].values():
                todo = [asset["timeline"]]
                while todo:
                    key = todo.pop()
                    if code not in keys["live_timeline"][key]:
                        keys["live_timeline"][key].add(code)
                        todo += needs[key]
                keys["stage_effect"][asset["stage_effect_asset_path"]].add(code)
                keys["package"][f"live:{asset['id']}"].add(code)
            keys["texture"][live["jacket_asset_path"]].add(code)
            keys["m_asset_sound"][live["bgm_path"]].add(code)
            keys["m_asset_sound"][live["chorus_bgm_path"]].add(code)
            keys["package"][f"music:{live['live_id']}"].add(code)
        for code, stage in self._models.items():
            keys["stage"][stage["stage_model_asset_path"]].add(code)
            keys["package"][f"live:{stage['id']}"].add(code)
        packs, owners = defaultdict(set), {}
        for table in ("live_timeline", "stage", "stage_effect", "texture", "m_asset_sound"):
            columns, rows = tables[table]
            owners[table] = [keys[table][row[0]] for row in rows]
            for row, codes in zip(rows, owners[table]):
                for column, value in zip(columns, row):
                    if column.endswith("pack_name") and value:
                        packs[value] |= codes
        for table in ("live_timeline", "stage"):
            owners[table + "_dependency"] = [keys[table][row[0]] for row in tables[table + "_dependency"][1]]
        owners["m_asset_pack"] = [packs[row[0]] for row in tables["m_asset_pack"][1]]
        owners["m_asset_package"] = [keys["package"][row[0]] for row in tables["m_asset_package"][1]]
        owners["m_asset_package_mapping"] = [packs[row[1]] if row[0] == "main" else keys["package"][row[0]]
                                             for row in tables["m_asset_package_mapping"][1]]
        for pack, codes in packs.items():
            for code in codes:
                self.packs[code].add(pack)
        return owners


def records(table):
    columns, rows = table
    return [dict(zip(columns, row)) for row in rows]


class Kit:
    """The catalog, the neutral stage effect and the corrections of the timelines and stages."""

    def __init__(self, path, *, verified_archive=None):
        self.path = Path(path)
        index = self._raw(KIT[0])
        self.manifest_sha256 = hashlib.sha256(index).hexdigest()
        pin = KIT_CATALOGS.get((len(index), self.manifest_sha256))
        if verified_archive:
            with self.path.open("rb") as stream:
                need(hashlib.file_digest(stream,"sha256").hexdigest()==verified_archive,NOT_THE_KIT)
            self.index=json.loads(index)
            self.catalog=Bank(json.loads(self.read(CATALOG[0])))
            return
        need(pin, NOT_THE_KIT)
        self.index = json.loads(index)
        need(self.index["files"][pin[0]] == list(pin[1:]), NOT_THE_CATALOG)
        self.catalog = read_catalog(self.read(pin[0]))

    def _raw(self, name):
        try:
            if self.path.is_dir():
                return (self.path / name).read_bytes()
            with zipfile.ZipFile(self.path) as archive:
                need(archive.getinfo(name).file_size <= 1 << 28, NOT_THE_KIT)
                return archive.read(name)
        except (OSError, KeyError, zipfile.BadZipFile) as error:
            raise ValueError(NOT_THE_KIT) from error

    def read(self, name):
        data = self._raw(name)
        need(matches(data, *self.index["files"][name]), DAMAGED_KIT, name)
        return data

    def effect(self):
        """(pack name, SHA-256, size) of the neutral stage effect all songs share."""
        size, sha256 = self.index["files"][EFFECT]
        return f"{OWN}{sha256[:16]}_{sha256[16:28]}", sha256, size

    def patch(self, code):
        """The correction of a unit: asset, source and result pack, SHA-256, size and steps."""
        return self.index["stages" if code.startswith("st") else "timelines"][code]

    def difference(self, code):
        """The bytes its steps [-1, length] take in turn; [offset, length] are pieces of the original."""
        return self.read(f"{'stages' if code.startswith('st') else 'timelines'}/{code}.diff")


def find_kit(folders):
    """Prefer the matching trial kit, otherwise use the first supported kit: an unpacked sifac-kit folder or a sifac-kit.zip, also "sifac-kit (1).zip"."""
    fallback = wrong = None
    for folder in folders:
        for path in (Path(folder) / KIT_NAME, *sorted(Path(folder).glob(KIT_NAME + "*.zip"))):
            if path.exists():
                try:
                    kit = Kit(path)
                    if kit.manifest_sha256 == KIT_TRIAL[2]:
                        return kit
                    if fallback is None:
                        fallback = kit
                except ValueError as error:
                    wrong = error
    if fallback is not None:
        return fallback
    if wrong:
        raise wrong
    return None
