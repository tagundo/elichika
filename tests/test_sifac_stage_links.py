"""SIFAC song x stage links: the shared cases (assetdata/sifac_stage_links_test.go reads the same file),
link files, folder checks and the Install/Remove MV guard."""
import contextlib
import hashlib
import io
import json
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import sifac_stage_library as library  # noqa: E402
import sifac_stage_links as links  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/sifac_stage_link_cases.json"
SESSION = "0123456789abcdef0123456789abcdef"


def manifest_with(*stages):
    manifest = {"schema": 1, "archive_item": "elichika-sifac-stages", "archive_session": SESSION,
                "github_release_tag": "sifac-stages", "stages": list(stages)}
    return library.parse_manifest(json.dumps(manifest).encode())


def stage_entry(stage_id="st004", source="004_testhall", data=b"stage"):
    sha = hashlib.sha256(data).hexdigest()
    name = library.pack_name(stage_id, 1, sha)
    return {"id": stage_id, "source": source, "version": 1, "platform": "android", "pack_name": name,
            "file": library.file_name(name), "size": len(data), "sha256": sha}


def link_for(stage, files, live_id=93580):
    """A link on stage whose assets are the stage row and one Timeline row, built from files (bytes)."""
    rows = []
    for (table, key, source), data in zip((("live_timeline", "12bffe66", "mvstudio_a6cd98219c25264e_33d61e34a347"),
                                           ("stage", "mvstage_c3846dfc4003c049", "mvstudio_6d4e4505ec0d48f1_2b5576671960")),
                                          files):
        rows.append([table, key, source, 1000, hashlib.sha256(data).hexdigest(), len(data), ["§?D#"]])
    return {"format": links.FORMAT, "stage_sha256": stage["sha256"],
            "songs": [{"live_id": live_id, "base": "b" * 64, "gates": "c" * 64, "assets": rows}]}


class SharedCasesTest(unittest.TestCase):
    def test_cases_match_the_go_rules(self):
        cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 60)
        for case in cases:
            with self.subTest(case["name"]):
                manifest = manifest_with(case["stage"])
                stage = manifest["stages"][0]
                try:
                    songs, ours, stale = links.parse_link(stage)
                except ValueError:
                    self.assertFalse(case["valid"])
                    offered, problems = links.song_links(manifest)
                    self.assertEqual((offered, len(problems)), ({}, 1))
                    self.assertEqual(links.link_files(manifest), [])
                    continue
                self.assertTrue(case["valid"])
                self.assertEqual((ours, stale), (case["ours"], case["stale"]))
                files = [[asset["pack_name"], asset["size"], asset["sha256"]] for song in songs or () for asset in song["assets"]]
                self.assertEqual(files, case.get("files", []))
                for song in songs or ():
                    for asset in song["assets"]:
                        self.assertEqual(asset["file"], asset["pack_name"] + ".bin")
                        self.assertTrue(asset["pack_name"].startswith(f"sifacstage_{stage['id']}_{song['live_id']}_"))
                        # Never a stage file name: a digit follows the stage id, not a "v".
                        self.assertNotRegex(asset["pack_name"], r"^sifacstage_st[0-9]+_v")
                self.assertEqual([[item["pack_name"], item["size"], item["sha256"]] for item in links.link_files(manifest)],
                                 files if ours and not stale else [])


class CheckTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.files = [b"timeline of the pair", b"stage bundle of the pair"]
        stage = stage_entry()
        stage["link"] = link_for(stage, self.files)
        self.manifest = self.root / "sifac_stage_library.json"
        self.manifest.write_bytes(library.dump_manifest(manifest_with(stage)))
        self.folder = self.root / "files"
        self.folder.mkdir()
        self.listed = links.link_files(library.parse_manifest(self.manifest.read_bytes()))

    def test_link_files_and_folder_check(self):
        self.assertEqual(len(self.listed), 2)
        self.assertEqual({item["live_id"] for item in self.listed}, {93580})
        self.assertEqual(links.check(self.manifest), [])
        problems = links.check(self.manifest, self.folder)
        self.assertEqual(len(problems), 2)
        self.assertTrue(all("is missing" in problem for problem in problems))
        self.assertEqual(links.check(self.manifest, self.folder, only_present=True),
                         [f"{self.folder}: holds no link file that the manifest lists"])
        for item, data in zip(self.listed, self.files):
            (self.folder / item["file"]).write_bytes(data)
        self.assertEqual(links.check(self.manifest, self.folder), [])
        (self.folder / self.listed[0]["file"]).write_bytes(b"x" + self.files[0][1:])
        problem, = links.check(self.manifest, self.folder)
        self.assertIn("does not match the pinned SHA-256", problem)

    def test_cli(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(links.main(["check", "--manifest", str(self.manifest)]), 0)
        self.assertIn("song links OK", output.getvalue())
        broken = json.loads(self.manifest.read_text())
        broken["stages"][0]["link"]["songs"][0]["assets"].reverse()
        self.manifest.write_text(json.dumps(broken))
        with contextlib.redirect_stdout(io.StringIO()) as output:
            self.assertEqual(links.main(["check", "--manifest", str(self.manifest)]), 1)
        self.assertIn("rows must be sorted", output.getvalue())

    def test_cli_runs_isolated(self):
        import subprocess

        done = subprocess.run([sys.executable, "-I", str(ROOT / "sifac_stage_links.py"), "check", "--manifest",
                               str(self.manifest)], cwd=self.manifest.parent, capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("song links OK", done.stdout)

    def test_stale_link_offers_nothing(self):
        stage = stage_entry(data=b"stage v2")
        stage["link"] = link_for(stage_entry(), self.files)
        manifest = manifest_with(stage)
        self.assertEqual(links.parse_link(manifest["stages"][0]), (None, True, True))
        offered, (problem,) = links.song_links(manifest)
        self.assertEqual(offered, {})
        self.assertIn("build the pairs again", problem)
        self.assertEqual(links.link_files(manifest), [])

    def test_a_link_of_another_kind_is_left_alone(self):
        stage = stage_entry()
        stage["link"] = {"stage_master_id": 1000601}
        self.assertEqual(links.parse_link(manifest_with(stage)["stages"][0]), (None, False, False))


class OwnStageGuardTest(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.master = self.root / "assets/db/gl/masterdata.db"
        self.master.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(self.master)) as connection:
            connection.execute("CREATE TABLE m_live (live_id INTEGER PRIMARY KEY)")
            connection.commit()

    def apply(self, live_id, stage_id):
        with contextlib.closing(sqlite3.connect(self.master)) as connection:
            connection.execute(f'CREATE TABLE IF NOT EXISTS "{links.APPLIED_TABLE}" (live_id INTEGER PRIMARY KEY, '
                               "stage_id TEXT NOT NULL, link TEXT NOT NULL, state TEXT NOT NULL)")
            connection.execute(f'INSERT INTO "{links.APPLIED_TABLE}" VALUES (?, ?, ?, ?)', (live_id, stage_id, "{}", "{}"))
            connection.commit()

    def test_guard(self):
        before = self.master.read_bytes()
        links.require_own_stage(self.root, 93580)  # no swap recorded yet: the table does not exist
        links.require_own_stage(self.root / "missing", 93580)
        self.assertEqual(self.master.read_bytes(), before)  # read only
        self.apply(93580, "st004")
        with self.assertRaisesRegex(ValueError, "SIFAC stages"):
            links.require_own_stage(self.root, 93580)
        links.require_own_stage(self.root, 93220)
        with contextlib.closing(sqlite3.connect(self.master)) as connection:
            self.assertEqual(links.applied_stage(connection, 93580), "st004")
            self.assertIsNone(links.applied_stage(connection, 93220))
            with self.assertRaises(ValueError):
                links.applied_stage(connection, 93580, schema="main; DROP")


if __name__ == "__main__":
    unittest.main()
