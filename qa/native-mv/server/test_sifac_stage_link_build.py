"""sifac_stage_link_build: links from small fake port_song builds of one song on its own stage and on
two library stages (st004, st019), and refusal of pair builds without a gate pass.

tests/fixtures/sifac_stage_link_swap.json is what this module builds; clientdb/upgrades swaps those
rows in a real SQLite install (TestSIFACStageLinksProducerFixture). SIFAC_LINK_WRITE_FIXTURE=1 rewrites it.
"""

from hashlib import sha256
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile, ZipInfo

import sifac_stage_link_build as build
import sifac_stage_library as library
import sifac_stage_links as links

FIXED_TIME = (2026, 1, 1, 0, 0, 0)

LIVE, ASSET, SCENE, PICKER = 93580, 9358001, 1900093580, 1000601
TIMELINE, BODY = "12bffe66", "ac04dffe"
TITLE = "Koi no Signal Rin Rin Rin! (SIFAC 0580)"
ANDROID = ("asset_a_en.db", "asset_a_ko.db", "asset_a_zh.db")
FIXTURE = Path(__file__).resolve().parents[3] / "tests/fixtures/sifac_stage_link_swap.json"
STOCK_STAGE_DEPENDENCIES = ["§?D#", "§_3", "§gn"]
# The library a pair is linked into (no file of it is read).
SESSION = "0123456789abcdef0123456789abcdef"


def blob(label, size):
    seed = sha256(label.encode()).digest()
    return (seed * (size // len(seed) + 1))[:size]


def managed(data, label):
    return f"mvstudio_{sha256(data).hexdigest()[:16]}_{sha256(label.encode()).hexdigest()[:12]}"


def version(rows):
    return build.package_version([{"pack_name": name, "file_size": size} for name, size in rows])


def table(columns, rows):
    return {"columns": columns, "primaryKey": columns[:1], "rows": [[None, row] for row in rows]}


def song_build(stage_label, *, body_label="own", line_label=None, stage_dependencies=None, member=100051001,
               deck=((PICKER, ASSET),)):
    """(catalog, files {relative: bytes}) of the song built on a stage, after port_song's layout."""
    stage = blob("stage " + stage_label, 6000 + len(stage_label))
    line = blob("timeline " + (line_label or stage_label), 3000 + len(stage_label))
    body = blob("body " + body_label, 2500)
    acb, awb, chart = blob("acb", 900), blob("awb", 1100), blob("chart", 300)
    packs = {name: data for name, data in ((managed(stage, "s" + stage_label), stage),
                                            (managed(line, "l" + stage_label), line),
                                            (managed(body, "b" + body_label), body),
                                            (managed(acb, "acb"), acb), (managed(awb, "awb"), awb))}
    stage_pack, line_pack, body_pack, acb_pack, awb_pack = packs
    key = "mvstage_" + sha256(stage).hexdigest()[:16]
    dependencies = sorted(stage_dependencies or STOCK_STAGE_DEPENDENCIES)
    scene_packages = [("20xv34", 468999), ("2l3f4e", 9192924), (stage_pack, len(stage))]
    asset_packages = [("delkx5", 1401125), (stage_pack, len(stage)), (body_pack, len(body)), (line_pack, len(line))]
    music_packages = [("erjj4r", 2352256), (acb_pack, len(acb)), (awb_pack, len(awb))]
    android = {
        "stage": table(["asset_path", "pack_name", "head", "size", "key1", "key2"], [[key, stage_pack, 0, len(stage), 0, 0]]),
        "stage_dependency": table(["asset_path", "dependency"], [[key, item] for item in dependencies]),
        "live_timeline": table(["asset_path", "pack_name", "head", "size", "key1", "key2"],
                               [[TIMELINE, line_pack, 0, len(line), 0, 0], [BODY, body_pack, 0, len(body), 0, 0]]),
        "live_timeline_dependency": table(["asset_path", "dependency"], [[TIMELINE, BODY], [TIMELINE, "§Vr"]]),
        "m_asset_pack": table(["pack_name", "auto_delete"], [[name, 0] for name in packs]),
        "m_asset_package": table(["package_key", "version", "pack_num"], [
            [f"live:{SCENE}", version(scene_packages), len(scene_packages)],
            [f"live:{ASSET}", version(asset_packages), len(asset_packages)],
            [f"music:{LIVE}", version(music_packages), len(music_packages)]]),
        "m_asset_package_mapping": table(
            ["package_key", "pack_name", "file_size", "metapack_name", "metapack_offset", "category"],
            [[package, name, size, None, 0, 0] for package, rows in ((f"live:{SCENE}", scene_packages),
                                                                    (f"live:{ASSET}", asset_packages),
                                                                    (f"music:{LIVE}", music_packages))
             for name, size in rows]),
        "m_asset_sound": table(["sheet_name", "acb_pack_name", "awb_pack_name"], [["music_90580", acb_pack, awb_pack]]),
    }
    ios = {
        "stage": table(["asset_path", "pack_name", "head", "size", "key1", "key2"],
                       [[key, "8r35o2", 0, 2057742, 1545036867, 1372633769]]),
        "stage_dependency": table(["asset_path", "dependency"], [[key, item] for item in STOCK_STAGE_DEPENDENCIES]),
        "live_timeline": table(["asset_path", "pack_name", "head", "size", "key1", "key2"],
                               [[TIMELINE, "4xjg4s", 1102071, 300601, -1835199623, -1640293824]]),
        "m_asset_sound": table(["sheet_name", "acb_pack_name", "awb_pack_name"], [["music_90580", acb_pack, awb_pack]]),
    }
    owned = {"assets": [ASSET], "content": {"android": sha256(stage + line + body).hexdigest(), "audio": "a" * 64},
             "packages": [f"music:{LIVE}", f"live:{ASSET}"], "packs": {name: len(data) for name, data in packs.items()},
             "stages": [f"{LIVE}301.json"], "timelines": [TIMELINE]}
    masterdata = {
        "m_live_3d_asset": table(["id", "timeline", "live_stage_master_id", "stage_effect_asset_path"],
                                 [[ASSET, TIMELINE, SCENE, "`fg"]]),
        "m_live_stage": table(["id", "stage_model_asset_path", "scene_name"], [[SCENE, key, "bg0006_01_s1"]]),
        "m_live_mv": table(["live_id", "live_stage_master_id", "position", "live_3d_asset_master_id"],
                           [[LIVE, stage, position, asset] for position, (stage, asset) in enumerate(deck, 1)]),
        "m_live_member_mapping": table(["mapping_id", "position", "member_master_id"], [[LIVE, 1, member]]),
        "_elichika_mv_studio_song": table(["live_id", "source_live_id", "asset_3d_id", "title", "owned", "fingerprints"],
                                          [[LIVE, 12035, ASSET, TITLE, json.dumps(owned, sort_keys=True),
                                            json.dumps({"android": "f" * 64} if stage_label != "own" else {})]]),
    }
    catalog = {"format": build.DELTA_FORMAT, "catalogs": {
        **{database: android for database in ANDROID}, "asset_i_en.db": ios, "masterdata.db": masterdata,
        "dictionary_en_k.db": {"m_dictionary": table(["id", "message"], [[f"elichika_mv_studio_{LIVE}", TITLE]])}}}
    files = {f"assets/stages/{LIVE}301.json": chart, **{f"static/{name}": data for name, data in packs.items()}}
    return catalog, files


def write_pack(path, catalog, files):
    raw = json.dumps(catalog, sort_keys=True).encode()
    manifest = {"schema": "elichika.mv-song-pack/1", "name": TITLE, "liveId": LIVE, "assetId": ASSET,
                "nativeAssetPlatform": "android", "region": "gl", "targets": {"standalone": {
                    "catalog": {"bytes": len(raw), "sha256": sha256(raw).hexdigest()},
                    "files": {relative: {"bytes": len(data), "sha256": sha256(data).hexdigest()}
                              for relative, data in files.items()}}}}
    path.parent.mkdir(parents=True, exist_ok=True)
    # Fixed member times: the pack bytes (and so the gates.json digest in the swap fixture) do not
    # depend on the clock.
    with ZipFile(path, "w") as archive:
        archive.writestr(ZipInfo("manifest.json", FIXED_TIME), json.dumps(manifest))
        archive.writestr(ZipInfo("catalog/standalone.json", FIXED_TIME), raw)
        for data in files.values():
            archive.writestr(ZipInfo(f"payload/{sha256(data).hexdigest()}", FIXED_TIME), data)
    return sha256(raw).hexdigest()


def write_pair(work, stage_id, catalog, files, *, gates=None, passed=True, picker=PICKER):
    work.mkdir(parents=True)
    name = f"pack/SIFAC-0580-KoiNoSignalRinRinRin-{stage_id}.sifasmv"
    write_pack(work / name, catalog, files)
    (work / "config.json").write_text(json.dumps({"schema": build.CONFIG_SCHEMA, "song": "0580",
                                                  "stage": {"id": stage_id, "pickerStage": picker}}))
    results = [{"gate": gate, "pass": True} for gate in build.REQUIRED_GATES] if gates is None else gates
    document = {"schema": build.GATES_SCHEMA, "song": "0580", "pack": name,
                "packSha256": sha256((work / name).read_bytes()).hexdigest(),
                "pass": passed and all(item["pass"] for item in results), "gates": results}
    (work / "gates.json").write_text(json.dumps(document, indent=1) + "\n")
    return work


def library_manifest(path):
    stages = []
    for stage_id, source in (("st001", "001_testroom"), ("st004", "004_testhall"), ("st019", "019_testpark")):
        sha = sha256(("stage file " + stage_id).encode()).hexdigest()
        name = library.pack_name(stage_id, 1, sha)
        stages.append({"id": stage_id, "source": source, "version": 1, "platform": "android", "pack_name": name,
                       "file": library.file_name(name), "size": 1000, "sha256": sha})
    manifest = {"schema": 1, "archive_item": "elichika-sifac-test", "archive_session": SESSION,
                "github_release_tag": "sifac-stages", "stages": stages}
    library.validate(manifest)
    path.write_bytes(library.dump_manifest(manifest))
    return path


ST004 = dict(stage_dependencies=["§?D#", "§_3", "§x4"])
ST019 = dict(body_label="st019", stage_dependencies=["§?D#", "§gn", "§q19", "§zz"])


class Builds:
    def __init__(self, root):
        self.root = Path(root)
        catalog, files = song_build("own")
        self.song = self.root / "song/SIFAC-0580-KoiNoSignalRinRinRin-B1.sifasmv"
        self.receipt = write_pack(self.song, catalog, files)
        self.catalog, self.files = catalog, files
        self.pairs = {}
        for stage_id, options in (("st004", ST004), ("st019", ST019)):
            pair_catalog, pair_files = song_build(stage_id, **options)
            self.pairs[stage_id] = (write_pair(self.root / f"pair-{stage_id}", stage_id, pair_catalog, pair_files),
                                    pair_catalog, pair_files)
        self.manifest = library_manifest(self.root / "sifac_stage_library.json")

    def run(self, stage_id, out=None, work=None):
        return build.build(self.manifest, stage_id, [(self.song, work or self.pairs[stage_id][0])],
                           out or self.root / f"out-{stage_id}")


def rows(catalog, database, name):
    spec = catalog["catalogs"][database][name]
    return [dict(zip(spec["columns"], after)) for _, after in spec["rows"]]


class LinkBuildTest(unittest.TestCase):
    def setUp(self):
        self.temporary = TemporaryDirectory()
        self.builds = Builds(self.temporary.name)

    def tearDown(self):
        self.temporary.cleanup()

    def stage_entry(self, stage_id):
        manifest = library.parse_manifest(self.builds.manifest.read_bytes())
        return next(stage for stage in manifest["stages"] if stage["id"] == stage_id)

    def test_links_the_song_on_two_stages(self):
        builds = self.builds
        for stage_id in ("st004", "st019"):
            report = builds.run(stage_id)
            self.assertEqual(report["linked"], {stage_id: [LIVE]})
            songs, ours, stale = links.parse_link(self.stage_entry(stage_id))
            self.assertTrue(ours)
            self.assertFalse(stale)
            song, = songs
            self.assertEqual((song["live_id"], song["base"]), (LIVE, builds.receipt))
            self.assertEqual(song["gates"], sha256((builds.pairs[stage_id][0] / "gates.json").read_bytes()).hexdigest())
            pair_catalog, pair_files = builds.pairs[stage_id][1:]
            own_stage, = rows(builds.catalog, "asset_a_en.db", "stage")
            pair_stage, = rows(pair_catalog, "asset_a_en.db", "stage")
            expected = {("stage", own_stage["asset_path"]): (own_stage["pack_name"], pair_stage["pack_name"])}
            own_lines = {row["asset_path"]: row["pack_name"] for row in rows(builds.catalog, "asset_a_en.db", "live_timeline")}
            pair_lines = {row["asset_path"]: row["pack_name"] for row in rows(pair_catalog, "asset_a_en.db", "live_timeline")}
            for key in own_lines:
                if own_lines[key] != pair_lines[key]:
                    expected[("live_timeline", key)] = (own_lines[key], pair_lines[key])
            # st004 keeps the song's body Timeline; st019 changes it too.
            self.assertEqual(len(expected), 2 if stage_id == "st004" else 3)
            got = {(asset["table"], asset["asset_path"]): asset for asset in song["assets"]}
            self.assertEqual(set(got), set(expected))
            for key, (own, pair) in expected.items():
                asset = got[key]
                data = pair_files[f"static/{pair}"]
                self.assertEqual((asset["from_pack"], asset["sha256"], asset["size"]),
                                 (own, sha256(data).hexdigest(), len(data)))
                # The link file is the pair build's pack, byte for byte.
                self.assertEqual((builds.root / f"out-{stage_id}/files" / asset["file"]).read_bytes(), data)
            stage_asset = got[("stage", own_stage["asset_path"])]
            self.assertEqual(stage_asset["dependencies"], sorted(dict(ST004, **{})["stage_dependencies"])
                             if stage_id == "st004" else sorted(ST019["stage_dependencies"]))
            self.assertEqual(links.check(builds.manifest, builds.root / f"out-{stage_id}/files", only_present=True), [])
            sums = (builds.root / f"out-{stage_id}/SHA256SUMS").read_text().splitlines()
            self.assertEqual(len(sums), len(expected))
        # Both stages are linked, st001 is not; a server offers exactly st004 and st019 for the song.
        manifest = library.parse_manifest(builds.manifest.read_bytes())
        offered, problems = links.song_links(manifest)
        self.assertEqual((sorted(offered), problems), (["st004", "st019"], []))
        self.assertEqual(links.check(builds.manifest), [])

    def test_rebuilding_a_pair_replaces_the_song_and_keeps_others(self):
        builds = self.builds
        builds.run("st004")
        first = self.stage_entry("st004")["link"]
        # The same pair again: same link, no new bytes in the manifest.
        before = builds.manifest.read_bytes()
        builds.run("st004", out=builds.root / "again")
        self.assertEqual(builds.manifest.read_bytes(), before)
        self.assertEqual(self.stage_entry("st004")["link"], first)

    def test_refuses_a_pair_without_gate_pass(self):
        builds = self.builds
        catalog, files = builds.pairs["st004"][1:]
        cases = {
            "failed": (dict(gates=[{"gate": gate, "pass": gate != "G-INSTALL"} for gate in build.REQUIRED_GATES]),
                       "no gate pass: G-INSTALL failed"),
            "missing": (dict(gates=[{"gate": gate, "pass": True} for gate in build.REQUIRED_GATES if gate != "G-INSTALL"]),
                        "no gate pass: G-INSTALL did not run"),
            "overall": (dict(passed=False), "no gate pass"),
            "twice": (dict(gates=[{"gate": gate, "pass": True} for gate in build.REQUIRED_GATES]
                           + [{"gate": "G-NS", "pass": False}]), "lists G-NS twice"),
        }
        original = builds.manifest.read_bytes()
        for name, (options, message) in cases.items():
            work = write_pair(builds.root / f"bad-{name}", "st004", catalog, files, **options)
            out = builds.root / f"out-bad-{name}"
            with self.subTest(name), self.assertRaisesRegex(build.LinkBuildError, message):
                builds.run("st004", out=out, work=work)
            self.assertEqual(builds.manifest.read_bytes(), original)
            self.assertFalse(out.exists())
        # No gates.json at all, or one for another pack.
        work = write_pair(builds.root / "bad-nogates", "st004", catalog, files)
        (work / "gates.json").unlink()
        with self.assertRaisesRegex(build.LinkBuildError, "no gates.json"):
            builds.run("st004", out=builds.root / "out-nogates", work=work)
        work = write_pair(builds.root / "bad-otherpack", "st004", catalog, files)
        document = json.loads((work / "gates.json").read_text())
        document["packSha256"] = "0" * 64
        (work / "gates.json").write_text(json.dumps(document))
        with self.assertRaisesRegex(build.LinkBuildError, "not the pack the gates passed"):
            builds.run("st004", out=builds.root / "out-otherpack", work=work)
        self.assertEqual(builds.manifest.read_bytes(), original)
        self.assertIsNone(self.stage_entry("st004")["link"])

    def test_refuses_pairs_that_change_more_than_the_stage(self):
        builds = self.builds
        original = builds.manifest.read_bytes()
        cases = {
            "another stage": (dict(stage_id="st019"), "built for stage 'st019'"),
            "another picker": (dict(picker=1002512), "picker stage"),
            "another cast": (dict(member=100051002), "m_live_member_mapping differs"),
            "same stage": (dict(stage_label="own"), "nothing to link"),
        }
        for name, (options, message) in cases.items():
            stage_id = options.pop("stage_id", "st004")
            picker = options.pop("picker", PICKER)
            catalog, files = song_build(options.pop("stage_label", "st004"), **dict(ST004, **options))
            work = write_pair(builds.root / f"pair-{name.replace(' ', '-')}", stage_id, catalog, files, picker=picker)
            with self.subTest(name), self.assertRaisesRegex(build.LinkBuildError, message):
                builds.run("st004", out=builds.root / f"out-{name.replace(' ', '-')}", work=work)
        self.assertEqual(builds.manifest.read_bytes(), original)
        with self.assertRaisesRegex(build.LinkBuildError, "st099 is not in"):
            builds.run("st099", work=builds.pairs["st004"][0])

    def test_links_a_song_with_the_full_mv_deck(self):
        # sifac_port_register.DECK_RULE: position 1 is the picker stage, two more stock stages follow on the asset.
        builds = self.builds
        deck = ((PICKER, ASSET), (1000702, ASSET), (1000801, ASSET))
        catalog, files = song_build("own", deck=deck)
        song = builds.root / "deck/SIFAC-0580-KoiNoSignalRinRinRin-B1.sifasmv"
        receipt = write_pack(song, catalog, files)
        pair_catalog, pair_files = song_build("st004", deck=deck, **ST004)
        work = write_pair(builds.root / "pair-deck", "st004", pair_catalog, pair_files)
        report = build.build(builds.manifest, "st004", [(song, work)], builds.root / "out-deck")
        self.assertEqual(report["linked"], {"st004": [LIVE]})
        (linked,), _, _ = links.parse_link(self.stage_entry("st004"))
        self.assertEqual(linked["base"], receipt)

    def test_refuses_an_mv_deck_that_is_not_one_deck_of_the_song(self):
        builds = self.builds
        cases = {"another asset": ((PICKER, ASSET), (1000702, ASSET + 1)),
                 "a gap": ((PICKER, ASSET), (1000702, ASSET), None)}
        for name, deck in cases.items():
            rows_ = [row for row in deck if row is not None]
            catalog, files = song_build("st004", deck=rows_, **ST004)
            if deck[-1] is None:  # positions 1 and 3
                spec = catalog["catalogs"]["masterdata.db"]["m_live_mv"]
                spec["rows"][-1][1][2] = 3
            work = write_pair(builds.root / f"pair-{name.replace(' ', '-')}", "st004", catalog, files)
            with self.subTest(name), self.assertRaisesRegex(build.LinkBuildError, "not one deck"):
                builds.run("st004", out=builds.root / f"out-{name.replace(' ', '-')}", work=work)

    def test_swap_fixture_is_current(self):
        fixture = swap_fixture(self.builds)
        text = json.dumps(fixture, ensure_ascii=False, separators=(",", ":"), sort_keys=True) + "\n"
        if os.environ.get("SIFAC_LINK_WRITE_FIXTURE") == "1":
            FIXTURE.write_text(text, encoding="utf-8")
        self.assertEqual(FIXTURE.read_text(encoding="utf-8"), text)


def swap_fixture(builds):
    """The song's install rows, the library with both stages linked, and the Android rows the server must
    produce for each choice (the producer's transform with link names)."""
    for stage_id in ("st004", "st019"):
        builds.run(stage_id)
    manifest = library.parse_manifest(builds.manifest.read_bytes())
    offered, _ = links.song_links(manifest)
    catalogs = {database: {name: {"columns": spec["columns"], "rows": [after for _, after in spec["rows"]]}
                           for name, spec in tables.items()}
                for database, tables in builds.catalog["catalogs"].items() if database.startswith("asset_")}
    masterdata = {name: {"columns": spec["columns"], "rows": [after for _, after in spec["rows"]]}
                  for name, spec in builds.catalog["catalogs"]["masterdata.db"].items()}
    tables = build._tables(builds.catalog, "song")
    expected = {}
    for stage_id in ("st004", "st019"):
        song, = offered[stage_id]
        expected[stage_id] = {}
        for database in ANDROID:
            result = build.expected_rows(build._android_rows(tables, database, "song"), song["assets"], stage_id, LIVE)
            expected[stage_id][database] = {name: sorted(([row[c] for c in builds.catalog["catalogs"][database][name]["columns"]]
                                                          for row in result[name]), key=json.dumps)
                                            for name in build.SWAP_TABLES}
    return {"live_id": LIVE, "receipt": builds.receipt, "library": manifest, "catalogs": catalogs,
            "masterdata": masterdata, "expected": expected}


if __name__ == "__main__":
    unittest.main()
