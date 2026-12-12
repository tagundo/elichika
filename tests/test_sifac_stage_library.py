"""SIFAC stage library helper: shared validation cases, canonical manifest and upload layout."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import sifac_stage_library as library  # noqa: E402

FIXTURE = ROOT / "tests/fixtures/sifac_stage_library_cases.json"
SHIPPED = ROOT / "assetdata/sifac_stage_library.json"
EMPTY = b'{\n  "schema": 1,\n  "archive_item": "",\n  "archive_session": "",\n  "github_release_tag": "",\n  "stages": []\n}\n'
SESSION = "0123456789abcdef0123456789abcdef"


class SIFACStageLibraryTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.manifest = self.root / "sifac_stage_library.json"
        self.manifest.write_bytes(EMPTY)
        self.out = self.root / "upload"

    def pack(self, name, data):
        path = self.root / "inputs" / name
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(data)
        return path

    def add(self, *stages, out=None, **options):
        return library.add(self.manifest, out or self.out, list(stages), **options)

    def test_validation_cases_match_go(self):
        cases = json.loads(FIXTURE.read_text(encoding="utf-8"))
        self.assertGreaterEqual(len(cases), 40)
        for case in cases:
            with self.subTest(case["name"]):
                if "text" in case:
                    text = case["text"]
                    for mark, unit, count in case.get("repeat", []):  # keeps 64 KiB boundary cases small
                        text = text.replace(mark, unit * count)
                    data = text.encode("utf-8", "surrogatepass")
                else:
                    data = json.dumps(case["manifest"]).encode("utf-8")
                try:
                    library.parse_manifest(data)
                    valid = True
                except ValueError:
                    valid = False
                self.assertEqual(valid, case["valid"])
                if "manifest" in case:
                    try:
                        library.validate(case["manifest"])
                        self.assertTrue(case["valid"])
                    except ValueError:
                        self.assertFalse(case["valid"])

    def test_limits_match_go(self):
        sha = "ab" * 32
        stages = []
        for index in range(library.MAX_STAGES + 1):
            name = library.pack_name(f"st{index:04d}", 1, sha)
            stages.append({"id": f"st{index:04d}", "source": f"src_st{index:04d}", "version": 1, "platform": "android",
                           "pack_name": name, "file": name + ".bin", "size": 1, "sha256": sha, "link": None})
        manifest = {"schema": 1, "archive_item": "elichika-sifac-stages", "archive_session": SESSION, "github_release_tag": "",
                    "stages": stages[:-1]}
        library.validate(manifest)
        manifest["stages"] = stages
        with self.assertRaises(ValueError):
            library.validate(manifest)
        manifest["stages"] = [dict(stages[0], link={"pad": "x" * (library.MAX_LINK_BYTES - 10)})]
        library.validate(manifest)
        manifest["stages"] = [dict(stages[0], link={"pad": "x" * (library.MAX_LINK_BYTES - 9)})]
        with self.assertRaises(ValueError):
            library.validate(manifest)
        manifest["stages"] = [dict(stages[0], link={"x": 10 ** 400})]
        with self.assertRaises(ValueError):
            library.validate(manifest)

    def test_shipped_manifest_is_valid_and_canonical(self):
        data = SHIPPED.read_bytes()
        self.assertEqual(library.dump_manifest(library.parse_manifest(data)), data)
        self.assertEqual(library.check(SHIPPED), [])

    def test_add_new_stages_writes_manifest_and_upload_layout(self):
        first, second = os.urandom(4096), os.urandom(5000)
        entries = self.add(("st101", "101_aqours", str(self.pack("b", second))),
                           ("st011", "011_grandcastle", str(self.pack("a", first))),
                           archive_item="elichika-sifac-stages", github_tag="sifac-stages")
        manifest = library.load_manifest(self.manifest)
        self.assertEqual([stage["id"] for stage in manifest["stages"]], ["st011", "st101"])
        self.assertEqual(self.manifest.read_bytes(), library.dump_manifest(manifest))
        for stage, data in zip(manifest["stages"], (first, second)):
            sha = hashlib.sha256(data).hexdigest()
            self.assertEqual(stage["version"], 1)
            self.assertEqual(stage["sha256"], sha)
            self.assertEqual(stage["size"], len(data))
            self.assertEqual(stage["pack_name"], f"sifacstage_{stage['id']}_v1_{sha[:16]}")
            self.assertEqual(stage["file"], stage["pack_name"] + ".bin")
            self.assertIsNone(stage["link"])
            self.assertEqual((self.out / "files" / stage["file"]).read_bytes(), data)
        sums = (self.out / "SHA256SUMS").read_text().splitlines()
        self.assertEqual(sums, [f"{s['sha256']}  files/{s['file']}" for s in sorted(manifest["stages"], key=lambda s: s["file"])])
        self.assertEqual(entries["added"], ["st101", "st011"])
        upload = {entry["file"]: entry for entry in entries["upload"]}
        stage = manifest["stages"][0]
        self.assertEqual(upload[stage["file"]], {
            "file": stage["file"], "folder": "files", "size": stage["size"], "sha256": stage["sha256"],
            "archive_url": f"https://archive.org/download/elichika-sifac-stages/{stage['file']}",
            "github_url": f"https://github.com/tagundo/elichika/releases/download/sifac-stages/{stage['file']}"})
        self.assertEqual(json.loads((self.out / "entries.json").read_text()), entries)
        self.assertEqual(library.check(self.manifest, self.out / "files"), [])
        files = sorted("files/" + s["file"] for s in manifest["stages"])
        self.assertEqual((entries["archive_upload"], entries["github_upload"]), (files, files))
        self.assertFalse((self.out / "relocate").exists())

    def test_add_unchanged_is_noop(self):
        data = os.urandom(3000)
        self.add(("st011", "011_grandcastle", str(self.pack("a", data))), archive_item="elichika-sifac-stages")
        before = self.manifest.read_bytes()
        second = self.root / "second"
        entries = self.add(("st011", "011_grandcastle", str(self.pack("copy", data))), out=second)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(list((second / "files").iterdir()), [])
        self.assertEqual((second / "SHA256SUMS").read_bytes(), b"")
        self.assertEqual((entries["unchanged"], entries["upload"]), (["st011"], []))

    def test_changed_bytes_bump_version_and_keep_link(self):
        self.add(("st011", "011_grandcastle", str(self.pack("a", b"version one"))), github_tag="sifac-stages")
        manifest = library.load_manifest(self.manifest)
        link = {"stage_master_id": 1900010011, "names": {"ja": "城", "en": "Castle"}, "op299_groups": [3, 4]}
        manifest["stages"][0]["link"] = link
        self.manifest.write_bytes(library.dump_manifest(manifest))
        old = manifest["stages"][0]
        second = self.root / "second"
        entries = self.add(("st011", "011_grandcastle", str(self.pack("b", b"version two"))), out=second)
        stage = library.load_manifest(self.manifest)["stages"][0]
        self.assertEqual(entries["updated"], ["st011"])
        self.assertEqual(stage["version"], 2)
        self.assertEqual(stage["link"], link)
        self.assertNotEqual(stage["pack_name"], old["pack_name"])
        self.assertTrue(stage["pack_name"].startswith("sifacstage_st011_v2_"))
        # The new run's folder holds only the new version, so `files/*` uploads only it.
        self.assertEqual([path.name for path in (second / "files").iterdir()], [stage["file"]])
        self.assertEqual((second / "SHA256SUMS").read_text(), f"{stage['sha256']}  files/{stage['file']}\n")
        self.assertEqual((self.out / "files" / old["file"]).read_bytes(), b"version one")

    def png(self, name, payload=b""):
        return self.pack(name, library.PNG_SIGNATURE + b"picture " + payload)

    def test_thumbnails_are_pinned_like_stage_files(self):
        stage = self.pack("a", os.urandom(3000))
        picture = self.png("st011.png")
        entries = self.add(("st011", "011_grandcastle", str(stage)), archive_item="elichika-sifac-stages",
                           github_tag="sifac-stages", thumbnails=[("st011", str(picture))])
        manifest = library.load_manifest(self.manifest)
        sha = hashlib.sha256(picture.read_bytes()).hexdigest()
        thumbnail = manifest["stages"][0]["thumbnail"]
        self.assertEqual(thumbnail, {"file": f"sifacstage_st011_thumb_{sha[:16]}.png", "size": picture.stat().st_size,
                                     "sha256": sha})
        self.assertEqual(self.manifest.read_bytes(), library.dump_manifest(manifest))
        self.assertEqual((entries["added"], entries["thumbnails"]), (["st011"], ["st011"]))
        self.assertEqual((self.out / "files" / thumbnail["file"]).read_bytes(), picture.read_bytes())
        self.assertIn(f"{sha}  files/{thumbnail['file']}", (self.out / "SHA256SUMS").read_text().splitlines())
        self.assertIn("files/" + thumbnail["file"], entries["archive_upload"])
        self.assertIn("files/" + thumbnail["file"], entries["github_upload"])
        self.assertEqual(library.check(self.manifest, self.out / "files"), [])
        self.assertEqual(library.thumbnail_files(manifest), [{
            "id": "st011", "source": "011_grandcastle", "version": 1, "platform": "android",
            "pack_name": f"sifacstage_st011_thumb_{sha[:16]}", "file": thumbnail["file"], "size": thumbnail["size"],
            "sha256": sha}])
        # The same picture again changes nothing; a new stage version keeps the thumbnail.
        before = self.manifest.read_bytes()
        entries = self.add(thumbnails=[("st011", str(self.png("copy.png")))], out=self.root / "again")
        self.assertEqual((entries["thumbnails_unchanged"], entries["upload"]), (["st011"], []))
        self.assertEqual(self.manifest.read_bytes(), before)
        self.add(("st011", "011_grandcastle", str(self.pack("b", os.urandom(3000)))), out=self.root / "v2")
        stage = library.load_manifest(self.manifest)["stages"][0]
        self.assertEqual((stage["version"], stage["thumbnail"]), (2, thumbnail))
        # Only a new picture is uploaded; a missing thumbnail file is a check problem.
        entries = self.add(thumbnails=[("st011", str(self.png("new.png", b"2")))], out=self.root / "new")
        newer = library.load_manifest(self.manifest)["stages"][0]["thumbnail"]
        self.assertEqual([entry["file"] for entry in entries["upload"]], [newer["file"]])
        self.assertTrue(any("is missing" in problem for problem in library.check(self.manifest, self.out / "files")))

    def test_thumbnail_inputs_are_checked(self):
        self.add(("st011", "011_grandcastle", str(self.pack("a", os.urandom(1000)))), archive_item="elichika-sifac-stages")
        before = self.manifest.read_bytes()
        cases = [([("st101", str(self.png("a.png")))], "not in the manifest"),
                 ([("st011", str(self.pack("jpeg", b"\xff\xd8\xff")))], "not a PNG"),
                 ([("st011", str(self.pack("big.png", library.PNG_SIGNATURE + bytes(library.MAX_THUMBNAIL_SIZE))))],
                  "thumbnail limit"),
                 ([("st011", str(self.png("b.png"))), ("st011", str(self.png("c.png")))], "twice"),
                 ([("x11", str(self.png("d.png")))], "invalid stage id")]
        for index, (thumbnails, message) in enumerate(cases):
            with self.subTest(message), self.assertRaisesRegex(ValueError, message):
                self.add(thumbnails=thumbnails, out=self.root / f"bad{index}")
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse((self.root / f"bad{index}").exists())

    def test_new_host_needs_every_thumbnail(self):
        stage = self.pack("a", os.urandom(2000))
        self.add(("st011", "011_grandcastle", str(stage)), archive_item="elichika-sifac-stages",
                 thumbnails=[("st011", str(self.png("st011.png")))])
        with self.assertRaisesRegex(ValueError, "thumbnail"):
            library.add(self.manifest, self.root / "unused", [("st011", "011_grandcastle", str(stage))],
                        github_tag="sifac-stages")
        entries = library.add(self.manifest, self.root / "moved", [], github_tag="sifac-stages",
                              relocate_files=self.out / "files")
        self.assertEqual(len(entries["github_upload"]), 2)
        self.assertEqual(entries["archive_upload"], [])

    def test_rejects_bad_inputs(self):
        data = os.urandom(1000)
        self.add(("st011", "011_grandcastle", str(self.pack("a", data))), archive_item="elichika-sifac-stages")
        before = self.manifest.read_bytes()
        sparse = self.root / "inputs" / "sparse"
        with open(sparse, "wb") as output:
            output.truncate(library.MAX_SIZE + 1)
        bad = {
            "bad id": [("st11", "x", self.pack("b", b"1"))],
            "source mismatch": [("st011", "other_source", self.pack("c", b"2"))],
            "source in use": [("st013", "011_grandcastle", self.pack("d", b"3"))],
            "duplicate id": [("st013", "s13", self.pack("e", b"4")), ("st013", "s13b", self.pack("f", b"5"))],
            "empty file": [("st013", "s13", self.pack("g", b""))],
            "too large": [("st013", "s13", sparse)],
            "missing file": [("st013", "s13", self.root / "missing")],
            "bad source": [("st013", "a/b", self.pack("h", b"6"))],
        }
        fresh = self.root / "fresh"
        for label, stages in bad.items():
            with self.subTest(label), self.assertRaises(ValueError):
                self.add(*[(i, s, str(p)) for i, s, p in stages], out=fresh)
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse(fresh.exists())
        for options in ({"archive_item": "Bad"}, {"archive_item": "ab"}, {"github_tag": "a/b"}, {"github_tag": "-x"},
                        {"github_tag": "v2026.12.10.1"}, {"github_tag": "V1"}, {"archive_item": "", "github_tag": ""}):
            with self.subTest(options), self.assertRaises(ValueError):
                self.add(out=fresh, **options)
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse(fresh.exists())
        # A used upload folder (or a file) as --out: refused, nothing written anywhere.
        not_a_folder = self.pack("not-a-folder", b"x")
        for out in (self.out, not_a_folder):
            with self.subTest(out=out), self.assertRaisesRegex(ValueError, "new folder"):
                self.add(("st013", "s13", str(self.pack("i", b"new stage"))), out=out)
            self.assertEqual(self.manifest.read_bytes(), before)
        self.assertEqual(not_a_folder.read_bytes(), b"x")
        with self.assertRaises(ValueError):
            library.add(self.manifest, ROOT / "sifac-upload", [])
        self.assertFalse((ROOT / "sifac-upload").exists())
        empty = self.root / "empty.json"
        empty.write_bytes(EMPTY)
        with self.assertRaises(ValueError):  # stages with no source configured
            library.add(empty, self.out, [("st013", "s13", str(self.pack("j", b"7")))])
        self.assertEqual(empty.read_bytes(), EMPTY)

    def test_new_host_needs_every_current_file(self):
        first, second = os.urandom(2000), os.urandom(2100)
        self.add(("st011", "011_grandcastle", str(self.pack("a", first))),
                 ("st013", "013_cyber", str(self.pack("b", second))), archive_item="elichika-sifac-stages")
        before = self.manifest.read_bytes()
        with self.assertRaisesRegex(ValueError, "relocate-files"):
            self.add(github_tag="sifac-stages", out=self.root / "unused")
        self.assertEqual(self.manifest.read_bytes(), before)
        relocated_out = self.root / "relocated"
        entries = library.add(self.manifest, relocated_out, [], github_tag="sifac-stages", relocate_files=self.out / "files")
        self.assertEqual(entries["relocated"], ["st011", "st013"])
        self.assertEqual(len(entries["upload"]), 2)
        # The archive.org item already has both files: they go to the new GitHub release only.
        self.assertTrue(all("github_url" in entry and "archive_url" not in entry for entry in entries["upload"]))
        self.assertEqual(entries["archive_upload"], [])
        self.assertEqual(entries["github_upload"], sorted("relocate/" + e["file"] for e in entries["upload"]))
        self.assertEqual(list((relocated_out / "files").iterdir()), [])
        self.assertEqual(library.load_manifest(self.manifest)["github_release_tag"], "sifac-stages")
        # Supplying the unchanged inputs again also relocates them, to the new item only.
        entries = library.add(self.manifest, self.root / "third", [("st011", "011_grandcastle", str(self.pack("c", first))),
                                                                    ("st013", "013_cyber", str(self.pack("d", second)))],
                              archive_item="elichika-sifac-stages-2")
        self.assertEqual((entries["unchanged"], entries["relocated"], len(entries["upload"])), (["st011", "st013"], ["st011", "st013"], 2))
        self.assertEqual((len(entries["archive_upload"]), entries["github_upload"]), (2, []))

    def run_main(self, *args):
        output = io.StringIO()
        with contextlib.redirect_stdout(output), contextlib.redirect_stderr(output):
            code = library.main([str(arg) for arg in args])
        return code, output.getvalue()

    def published_library(self):
        """st011 v3, st013 v1 and st101 v1, already on item elichika-sifac-stages and tag sifac-stages."""
        stages = [("st011", "011_grandcastle", self.pack("st011", b"castle")), ("st013", "013_cyber", self.pack("st013", b"cyber")),
                  ("st101", "101_aqours", self.pack("st101", b"aqours"))]
        current = self.root / "current"
        self.add(*[(i, s, str(p)) for i, s, p in stages], out=current, archive_item="elichika-sifac-stages", github_tag="sifac-stages")
        for version in (b"castle v2", b"castle v3"):
            self.add(("st011", "011_grandcastle", str(self.pack("st011", version))), out=self.root / os.urandom(4).hex())
        shutil.copy(self.root / "inputs" / "st011", current / "files" / library.load_manifest(self.manifest)["stages"][0]["file"])
        return current / "files"

    def test_relocation_goes_only_to_the_host_that_changed(self):
        current = self.published_library()
        published = self.manifest.read_bytes()
        files = sorted(stage["file"] for stage in library.load_manifest(self.manifest)["stages"])
        # (A) A new GitHub tag: the existing files go to the new release only, never back to archive.org.
        out = self.root / "r5"
        code, output = self.run_main("add", "--out", out, "--manifest", self.manifest, "--github-tag", "sifac-stages-2",
                                     "--relocate-files", current)
        self.assertEqual(code, 0, output)
        self.assertEqual(list((out / "files").iterdir()), [])
        self.assertEqual(sorted(path.name for path in (out / "relocate").iterdir()), files)
        entries = json.loads((out / "entries.json").read_text())
        self.assertEqual((entries["archive_upload"], entries["github_upload"]), ([], ["relocate/" + name for name in files]))
        self.assertNotIn("ia upload", output)
        self.assertIn(f"gh release create sifac-stages-2 --repo tagundo/elichika --latest=false", output)
        self.assertIn(f"{out.resolve()}/relocate/*", output)
        self.assertNotIn(f"{out.resolve()}/files/*", output)
        self.assertEqual(subprocess.run(["sha256sum", "-c", "SHA256SUMS"], cwd=out, capture_output=True).returncode, 0)
        # (B) A new archive item plus a new stage: the new stage goes everywhere, relocated files to the item only.
        self.manifest.write_bytes(published)
        out = self.root / "r6"
        code, output = self.run_main("add", "--out", out, "--manifest", self.manifest, "--archive-item", "elichika-sifac-stages-2",
                                     "--relocate-files", current, "--stage", "st102", "102_y", self.pack("st102", b"new stage"))
        self.assertEqual(code, 0, output)
        new = [path.name for path in (out / "files").iterdir()]
        self.assertEqual(len(new), 1)
        self.assertTrue(new[0].startswith("sifacstage_st102_v1_"))
        entries = json.loads((out / "entries.json").read_text())
        self.assertEqual(entries["archive_upload"], ["files/" + new[0]] + ["relocate/" + name for name in files])
        self.assertEqual(entries["github_upload"], ["files/" + new[0]])
        self.assertIn(f"gh release upload sifac-stages --repo tagundo/elichika {out.resolve()}/files/*\n", output)
        self.assertIn(f"ia upload elichika-sifac-stages-2 {out.resolve()}/files/* {out.resolve()}/relocate/*", output)
        # (C) Neither the item nor the tag changed: --relocate-files has nothing to do and is refused.
        self.manifest.write_bytes(published)
        out = self.root / "r7"
        code, output = self.run_main("add", "--out", out, "--manifest", self.manifest, "--relocate-files", current)
        self.assertEqual(code, 1)
        self.assertIn("neither the archive item nor the GitHub tag changed", output)
        self.assertFalse(out.exists())
        self.assertEqual(self.manifest.read_bytes(), published)

    def upload_command(self, output, item="elichika-sifac-stages"):
        return next(line for line in output.splitlines() if f"ia upload {item} " in line)

    def assert_marked(self, command, session):
        for flag in ("--checksum", "--no-derive", '--metadata="mediatype:data"', '--metadata="collection:opensource_media"',
                     f'--metadata="title:{library.ARCHIVE_TITLE}"', f'--metadata="description:{library.ARCHIVE_DESCRIPTION}"',
                     '--metadata="elichikaaccount:tagundo"', f'--metadata="elichikasession:{session}"'):
            self.assertIn(flag, command)

    def test_next_steps_create_the_release_once_and_mark_every_item_upload(self):
        first = self.root / "r1"
        code, output = self.run_main("add", "--out", first, "--manifest", self.manifest, "--archive-item", "elichika-sifac-stages",
                                     "--github-tag", "sifac-stages", "--stage", "st011", "011_grandcastle", self.pack("a", b"castle"))
        self.assertEqual(code, 0, output)
        session = library.load_manifest(self.manifest)["archive_session"]
        self.assertRegex(session, r"\A[0-9a-f]{32}\Z")
        self.assertEqual(json.loads((first / "entries.json").read_text())["archive_metadata"]["elichikasession"], session)
        self.assertIn(f"gh release create sifac-stages --repo tagundo/elichika --latest=false --title ", output)
        self.assertNotIn("gh release upload", output)
        self.assertIn("create item elichika-sifac-stages", output)
        self.assert_marked(self.upload_command(output), session)
        self.assertIn("No new license is asserted", self.upload_command(output))
        # The second run, possibly uploaded first, carries the same markers: whichever upload
        # creates the item marks it, and archive.org ignores them on an existing item.
        second = self.root / "r2"
        code, output = self.run_main("add", "--out", second, "--manifest", self.manifest,
                                     "--stage", "st013", "013_cyber", self.pack("b", b"cyber"))
        self.assertEqual(code, 0, output)
        self.assertIn(f"gh release upload sifac-stages --repo tagundo/elichika {second.resolve()}/files/*", output)
        self.assertNotIn("gh release create", output)
        self.assertNotIn("create item", output)
        self.assert_marked(self.upload_command(output), session)
        self.assertEqual(json.loads((second / "entries.json").read_text())["archive_metadata"]["elichikasession"], session)
        self.assertEqual(library.load_manifest(self.manifest)["archive_session"], session)
        # The markers are printed inside double quotes, so they must hold nothing the shell expands.
        for value in json.loads((second / "entries.json").read_text())["archive_metadata"].values():
            self.assertFalse(set(value) & set('"$`\\!'), value)

    def test_archive_session_is_made_once_and_pinned(self):
        # GitHub only: no archive.org item, no session.
        self.add(("st011", "011_grandcastle", str(self.pack("a", b"castle"))), github_tag="sifac-stages")
        manifest = library.load_manifest(self.manifest)
        self.assertEqual(manifest["archive_session"], "")
        # Naming an item makes the session once; later runs and a new item keep it.
        entries = self.add(out=self.root / "r2", archive_item="elichika-sifac-stages", relocate_files=self.out / "files")
        session = library.load_manifest(self.manifest)["archive_session"]
        self.assertRegex(session, r"\A[0-9a-f]{32}\Z")
        self.assertEqual(entries["archive_metadata"]["elichikasession"], session)
        entries = self.add(("st013", "013_cyber", str(self.pack("b", b"cyber"))), out=self.root / "r3")
        self.assertEqual(entries["archive_metadata"]["elichikasession"], session)
        entries = self.add(("st011", "011_grandcastle", str(self.root / "inputs" / "a")), ("st013", "013_cyber", str(self.root / "inputs" / "b")),
                           out=self.root / "r4", archive_item="elichika-sifac-stages-2")
        self.assertTrue(entries["archive_item_new"])
        self.assertEqual((entries["archive_metadata"]["elichikasession"], library.load_manifest(self.manifest)["archive_session"]),
                         (session, session))
        self.assertIn(f'"archive_session": "{session}",\n  "github_release_tag"', self.manifest.read_text())
        # Dropping the item keeps the session for a later item; the GitHub-only run prints no markers.
        entries = self.add(("st101", "101_aqours", str(self.pack("c", b"aqours"))), out=self.root / "r5", archive_item="")
        self.assertIsNone(entries["archive_metadata"])
        self.assertEqual(library.load_manifest(self.manifest)["archive_session"], session)
        # A hand-edited manifest that names an item without a session is refused.
        manifest = library.load_manifest(self.manifest)
        manifest.update(archive_item="elichika-sifac-stages", archive_session="")
        with self.assertRaisesRegex(ValueError, "archive_session is empty"):
            library.validate(manifest)

    def test_v_tags_are_refused(self):
        before = self.manifest.read_bytes()
        for tag in ("v2026.12.10.1", "V1", "v"):
            code, output = self.run_main("add", "--out", self.out, "--manifest", self.manifest, "--github-tag", tag,
                                         "--stage", "st011", "011_grandcastle", self.pack("a", b"castle"))
            self.assertEqual(code, 1, output)
            self.assertIn("starts with v", output)
            self.assertEqual(self.manifest.read_bytes(), before)
            self.assertFalse(self.out.exists())
        self.add(("st011", "011_grandcastle", str(self.pack("a", b"castle"))), github_tag="sifac-stages-v2")
        self.assertEqual(library.load_manifest(self.manifest)["github_release_tag"], "sifac-stages-v2")

    def test_printed_commands_work_with_a_spaced_relative_out(self):
        """--out "my uploads/rN", relative to the folder add runs in: every printed command still
        works when pasted as printed, from another folder, with each path as one argument."""
        stub = self.root / "stub-bin"
        stub.mkdir()
        for tool in ("ia", "gh"):
            (stub / tool).write_text(f'#!/bin/sh\nprintf "%s\\n" {tool} "$@"\n')
            (stub / tool).chmod(0o755)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        command = [sys.executable, "-I", str(ROOT / "sifac_stage_library.py"), "add", "--manifest", str(self.manifest)]

        def add(out, *args):
            added = subprocess.run(command + ["--out", out, *args], cwd=self.root, capture_output=True, text=True, timeout=60)
            self.assertEqual(added.returncode, 0, added.stderr)
            return added.stdout

        def printed(output, start):
            line = next(line for line in output.splitlines() if start in line)
            return line[line.index(start):]

        def run(shell_command):
            done = subprocess.run(["bash", "-c", shell_command], cwd=elsewhere, capture_output=True, text=True, timeout=60,
                                  env=dict(os.environ, PATH=f"{stub}{os.pathsep}{os.environ['PATH']}"))
            self.assertEqual(done.returncode, 0, shell_command + "\n" + done.stdout + done.stderr)
            return done.stdout.splitlines()

        def files(out, folder):
            return sorted(str(path) for path in (self.root / out / folder).iterdir())

        first = "my uploads/r1"
        output = add(first, "--archive-item", "elichika-sifac-stages", "--github-tag", "sifac-stages",
                     "--stage", "st011", "011_grandcastle", str(self.pack("a", b"castle")),
                     "--stage", "st013", "013_cyber", str(self.pack("b", b"cyber")))
        self.assertIn(f"in '{self.root.resolve()}/my uploads/r1'", output)
        self.assertEqual(run(printed(output, "(cd ")), [f"files/{Path(name).name}: OK" for name in files(first, "files")])
        session = library.load_manifest(self.manifest)["archive_session"]
        arguments = run(printed(output, "ia upload "))
        self.assertEqual([a for a in arguments if a.startswith(str(self.root))], files(first, "files"))
        for argument in ("--metadata=elichikasession:" + session, "--metadata=description:" + library.ARCHIVE_DESCRIPTION,
                         "--metadata=title:" + library.ARCHIVE_TITLE):
            self.assertIn(argument, arguments)
        arguments = run(printed(output, "gh release create "))
        self.assertEqual([a for a in arguments if a.startswith(str(self.root))], files(first, "files"))
        self.assertIn(library.RELEASE_TITLE, arguments)

        # A new tag with relocated files and a new stage: gh release create gets both folders,
        # the unchanged archive.org item only the new stage.
        second = "my uploads/r2"
        output = add(second, "--github-tag", "sifac-stages-2", "--relocate-files", f"{first}/files",
                     "--stage", "st101", "101_aqours", str(self.pack("c", b"aqours")))
        checked = run(printed(output, "(cd "))
        self.assertEqual((len(checked), all(line.endswith(": OK") for line in checked)), (3, True))
        arguments = run(printed(output, "ia upload "))
        self.assertEqual([a for a in arguments if a.startswith(str(self.root))], files(second, "files"))
        self.assertIn("--metadata=elichikasession:" + session, arguments)
        arguments = run(printed(output, "gh release create "))
        self.assertEqual([a for a in arguments if a.startswith(str(self.root))], files(second, "files") + files(second, "relocate"))

        # No host changed: gh release upload.
        third = "my uploads/r3"
        output = add(third, "--stage", "st102", "102_y", str(self.pack("d", b"y")))
        arguments = run(printed(output, "gh release upload "))
        self.assertEqual([a for a in arguments if a.startswith(str(self.root))], files(third, "files"))

    def test_printed_steps_run_in_order_in_one_shell(self):
        """A maintainer pastes every printed command, in the order printed, into one interactive shell
        that started in another folder. Interactive comments are off, as in zsh (the macOS default
        shell). Every command succeeds, step 1 leaves the folder unchanged, and the last step checks
        the manifest from the repository folder, where it is committed."""
        stub = self.root / "stub-bin"
        stub.mkdir()
        for tool in ("ia", "gh"):
            (stub / tool).write_text(f'#!/bin/sh\nprintf "%s\\n" {tool} "$@"\n')
            (stub / tool).chmod(0o755)
        elsewhere = self.root / "elsewhere"
        elsewhere.mkdir()
        added = subprocess.run([sys.executable, "-I", str(ROOT / "sifac_stage_library.py"), "add", "--manifest", str(self.manifest),
                                "--out", "my uploads/r1", "--archive-item", "elichika-sifac-stages", "--github-tag", "sifac-stages",
                                "--stage", "st011", "011_grandcastle", str(self.pack("a", b"castle")),
                                "--stage", "st013", "013_cyber", str(self.pack("b", b"cyber"))],
                               cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(added.returncode, 0, added.stderr)
        # A command is an indented line that is not a label; a label ends with ":" or ".".
        commands = [line.strip() for line in added.stdout.splitlines()
                    if line.startswith("     ") and not line.rstrip().endswith((":", "."))]
        self.assertEqual([command.split()[0] for command in commands], ["(cd", "(cd", "ia", "gh", "cd"], added.stdout)
        for command in commands:
            self.assertNotIn("#", command)
        if shutil.which("shasum") is None:
            commands = [command for command in commands if "shasum" not in command]
        script = ["set +o history", "shopt -u interactive_comments"]
        for command in commands:
            script += [command, 'status=$?; [ "$status" -eq 0 ] || exit "$status"', 'printf "PWD=%s\\n" "$(pwd -P)"']
        done = subprocess.run(["bash", "--noprofile", "--norc", "-i"], input="\n".join(script) + "\nexit 0\n",
                              cwd=elsewhere, capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, PATH=f"{stub}{os.pathsep}{os.environ['PATH']}",
                                       HISTFILE=str(self.root / "history")))
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        lines = done.stdout.splitlines()
        folders = [line[len("PWD="):] for line in lines if line.startswith("PWD=")]
        self.assertEqual(folders, [str(elsewhere.resolve())] * (len(commands) - 1) + [str(ROOT)], done.stdout)
        out = (self.root / "my uploads/r1").resolve()
        stage_files = sorted(str(path) for path in (out / "files").iterdir())
        checks = sum("SHA256SUMS" in command for command in commands)
        self.assertEqual([line for line in lines if line.startswith("files/")],
                         [f"files/{Path(name).name}: OK" for name in stage_files] * checks, done.stdout)
        # ia upload and gh release create each got every file of this run as one argument.
        self.assertEqual([line for line in lines if line.startswith(str(out))], stage_files * 2, done.stdout)
        self.assertIn(f"{self.manifest.resolve()}: OK", lines)

    def test_check_only_present_files(self):
        self.published_library()
        out = self.root / "r8"
        self.add(("st011", "011_grandcastle", str(self.pack("st011", b"castle v4"))), out=out)
        # A folder downloaded back after one run holds only that run's files.
        self.assertEqual(len(library.check(self.manifest, out / "files")), 2)
        self.assertEqual(library.check(self.manifest, out / "files", only_present=True), [])
        code, output = self.run_main("check", "--manifest", self.manifest, "--files", out / "files", "--only-present")
        self.assertEqual(code, 0, output)
        stage = library.load_manifest(self.manifest)["stages"][0]
        (out / "files" / stage["file"]).write_bytes(b"castle v5")
        self.assertIn("SHA-256", " ".join(library.check(self.manifest, out / "files", only_present=True)))
        empty = self.root / "empty"
        empty.mkdir()
        self.assertEqual(len(library.check(self.manifest, empty, only_present=True)), 1)

    def test_readme_matches_the_helper(self):
        readme = (ROOT / "docs/sifac_stage_library.ko.md").read_text(encoding="utf-8")
        for text in ('--metadata="collection:opensource_media"', '--metadata="elichikaaccount:tagundo"', "elichikasession",
                     "--checksum --no-derive", "https://archive.org/upload/?identifier=", "https://archive.org/details/",
                     "gh release create", "--latest=false", "relocate/", "--only-present", "(cd \"$OUT\" && sha256sum -c SHA256SUMS)",
                     "(cd \"$OUT\" && shasum -a 256 -c SHA256SUMS)", "Clear Pack Cache", "archive_session", "pipx install internetarchive",
                     "ELICHIKA_ARCHIVE_ACCESS_KEY", "ELICHIKA_ARCHIVE_SECRET_KEY", "gh auth login", "ia configure --check",
                     "(cd ~/sifac-current && ia download elichika-sifac-stages --no-directories --glob 'sifacstage_*')", "`v`",
                     "**저장소 폴더**(`sifac_stage_library.py`가 있는 폴더)에서 실행합니다", "아래 명령은 모두 **저장소 폴더**에서 실행합니다",
                     "https://archive.org/metadata/<아이템>", "SHA-256 확인값(해시)"):
            self.assertIn(text, readme)
        self.assertNotIn("../SHA256SUMS", readme)
        # Step 1 runs in a subshell, so the folder does not change; no unexplained jargon.
        for text in ('- 확인: `cd "$OUT"', 'macOS에는 `sha256sum`이 없을 수 있으니 `cd', "&& cd ~/sifac-current", "CLI로", "history에"):
            self.assertNotIn(text, readme)
        # The existing repository upload tool does not adopt the stage item as it is.
        self.assertNotIn("저장소 업로드 도구가 확인하는", readme)

    def test_upload_files_are_copies_checked_against_the_pin(self):
        source = self.pack("a", os.urandom(6000))
        pinned = source.read_bytes()
        self.add(("st011", "011_grandcastle", str(source)), archive_item="elichika-sifac-stages")
        stage = library.load_manifest(self.manifest)["stages"][0]
        upload = self.out / "files" / stage["file"]
        self.assertNotEqual(os.stat(source).st_ino, os.stat(upload).st_ino)
        # Re-converting the source in place must not change the already-pinned upload file.
        with open(source, "r+b") as output:
            output.write(b"\0" * 100)
        self.assertEqual(upload.read_bytes(), pinned)
        self.assertEqual((self.out / "SHA256SUMS").read_text(), f"{stage['sha256']}  files/{stage['file']}\n")
        self.assertEqual(library.check(self.manifest, self.out / "files"), [])

    def test_copy_that_differs_from_the_pin_writes_nothing(self):
        source = self.pack("a", os.urandom(6000))
        self.add(("st011", "011_grandcastle", str(self.pack("first", os.urandom(100)))), archive_item="elichika-sifac-stages")
        before = self.manifest.read_bytes()
        original = library._durable_copy

        def changed_while_copying(path, destination):
            original(path, destination)
            with open(destination, "r+b") as output:
                output.write(b"changed")

        library._durable_copy = changed_while_copying
        self.addCleanup(setattr, library, "_durable_copy", original)
        out = self.root / "second"
        with self.assertRaisesRegex(ValueError, "changed while it was copied"):
            self.add(("st013", "013_cyber", str(source)), out=out)
        self.assertEqual(self.manifest.read_bytes(), before)
        self.assertFalse(out.exists())
        self.assertEqual([path.name for path in self.root.iterdir() if path.name.startswith(".second")], [])

    def test_empty_existing_out_folder_is_used(self):
        self.out.mkdir()
        entries = self.add(("st011", "011_grandcastle", str(self.pack("a", b"stage"))), archive_item="elichika-sifac-stages")
        self.assertEqual([path.name for path in (self.out / "files").iterdir()], [entries["upload"][0]["file"]])

    def test_check_files(self):
        data = os.urandom(1500)
        self.add(("st011", "011_grandcastle", str(self.pack("a", data))), archive_item="elichika-sifac-stages")
        stage = library.load_manifest(self.manifest)["stages"][0]
        folder = self.root / "downloaded"
        folder.mkdir()
        self.assertEqual(len(library.check(self.manifest, folder)), 1)
        (folder / stage["file"]).write_bytes(data[:-1])
        self.assertIn("bytes", library.check(self.manifest, folder)[0])
        (folder / stage["file"]).write_bytes(bytes(len(data)))
        self.assertIn("SHA-256", library.check(self.manifest, folder)[0])
        (folder / stage["file"]).write_bytes(data)
        self.assertEqual(library.check(self.manifest, folder), [])
        self.manifest.write_bytes(self.manifest.read_bytes().replace(b'  "schema"', b'"schema"'))
        self.assertIn("canonical", library.check(self.manifest)[0])
        self.assertEqual(library.main(["format", "--manifest", str(self.manifest)]), 0)
        self.assertEqual(library.check(self.manifest), [])

    def test_cli_runs_isolated(self):
        data = os.urandom(2048)
        source = self.pack("a", data)
        command = [sys.executable, "-I", str(ROOT / "sifac_stage_library.py")]
        added = subprocess.run(command + ["add", "--out", str(self.out), "--manifest", str(self.manifest),
                                          "--archive-item", "elichika-sifac-stages", "--github-tag", "sifac-stages",
                                          "--stage", "st011", "011_grandcastle", str(source)],
                               cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertIn("added: st011", added.stdout)
        self.assertIn(f"\n       (cd {self.out.resolve()} && sha256sum -c SHA256SUMS)\n", added.stdout)
        self.assertIn(f"\n       (cd {self.out.resolve()} && shasum -a 256 -c SHA256SUMS)\n", added.stdout)
        self.assertIn("new --out folder", added.stdout)
        checked = subprocess.run(command + ["check", "--manifest", str(self.manifest), "--files", str(self.out / "files")],
                                 cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(checked.returncode, 0, checked.stdout)
        (self.out / "files" / library.load_manifest(self.manifest)["stages"][0]["file"]).unlink()
        failed = subprocess.run(command + ["check", "--manifest", str(self.manifest), "--files", str(self.out / "files")],
                                cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(failed.returncode, 1)
        self.assertIn("missing", failed.stdout)
        refused = subprocess.run(command + ["add", "--out", str(self.out), "--manifest", str(self.manifest),
                                            "--stage", "st11", "x", str(source)],
                                 cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(refused.returncode, 1)
        self.assertIn("invalid stage id", refused.stderr)
        reused = subprocess.run(command + ["add", "--out", str(self.out), "--manifest", str(self.manifest),
                                           "--stage", "st013", "013_cyber", str(self.pack("b", b"other"))],
                                cwd=self.root, capture_output=True, text=True, timeout=60)
        self.assertEqual(reused.returncode, 1)
        self.assertIn("new folder", reused.stderr)


if __name__ == "__main__":
    unittest.main()
