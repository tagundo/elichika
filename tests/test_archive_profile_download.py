import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest import mock
import urllib.error

import archive_profile_download as a


def encoded(value):
    return (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode()


class Response(io.BytesIO):
    status = 200

    def __init__(self, value, hook=None):
        super().__init__(value)
        self.headers = {"Content-Length": str(len(value))}
        self.hook = hook

    def read(self, size=-1):
        if self.hook:
            self.hook()
        return super().read(size)


class HTTP:
    def __init__(self, values):
        self.values, self.calls, self.hooks = values, [], {}
        self.ranges = []
        self.lock = threading.Lock()

    def open(self, url):
        with self.lock:
            self.calls.append(url)
        value = self.values[url]
        if isinstance(value, Exception):
            raise value
        return Response(value, self.hooks.get(url))

    def open_range(self, url, first, last):
        with self.lock:
            self.ranges.append((url, first, last))
        value = self.values[url]
        response = Response(value[first:last + 1])
        response.status = 206
        response.headers["Content-Range"] = f"bytes {first}-{last}/{len(value)}"
        return response


class Fixture:
    def __init__(self, mutate_profile=None, mutate_catalog=None):
        self.item = "elichika-fixture-data-b00"
        self.index = "elichika-fixture-data-index"
        self.catalog_url = a.archive_url(self.index, "catalog.json")
        self.payloads = {"shared": b"shared pixels", "english": b"voice-en", "korean": b"voice-ko", "japanese": b"voice-ja"}
        self.rows = {}
        memberships = {"shared": ["gl/android/en", "gl/android/ko"], "english": ["gl/android/en"],
                       "korean": ["gl/android/ko"], "japanese": ["jp/android/ja"]}
        for name, data in self.payloads.items():
            self.rows[name] = {"name": name, "path": "packs/" + name, "item": self.item,
                               "url": a.archive_url(self.item, "packs/" + name), "size": len(data),
                               "sha256": hashlib.sha256(data).hexdigest(), "md5": hashlib.md5(data).hexdigest(),
                               "profiles": memberships[name], "source": {"unused": "test"}}
        self.values = {r["url"]: self.payloads[name] for name, r in self.rows.items()}
        self.documents = {}
        descriptors = []
        for profile in a.PROFILES:
            objects = [r.copy() for r in self.rows.values() if profile in r["profiles"]]
            size = sum(r["size"] for r in objects)
            header = {"schema": 1, "document_type": "profile", "profile": profile, "status": "COMPLETE", "target_status": "COMPLETE",
                      "scope": "authoritative_target", "inventory_sha256": "1" * 64, "expected_objects": len(objects),
                      "available_objects": len(objects), "declared_bytes": size, "verified_bytes": size, "unavailable": []}
            if mutate_profile:
                mutate_profile(profile, header, objects)
            raw = encoded(header).rstrip()[:-1] + b',"objects":[' + b",".join(encoded(o).rstrip() for o in objects) + b"]}\n"
            url = a.archive_url(self.index, "profiles/" + profile + ".json")
            self.values[url] = raw
            self.documents[profile] = (header, objects)
            descriptors.append({"profile": profile, "url": url, "bytes": len(raw), "sha256": hashlib.sha256(raw).hexdigest(),
                                "md5": hashlib.md5(raw).hexdigest(), **{k: header[k] for k in ("status", "target_status", "scope", "expected_objects", "available_objects", "declared_bytes", "verified_bytes")}})
        catalog = {"schema": 1, "document_type": "catalog", "status": "COMPLETE", "target_status": "COMPLETE", "scope": "authoritative_target",
                   "target_manifest_sha256": "2" * 64, "inventory_sha256": "1" * 64, "requested_total": 42830,
                   "expected_objects": 42830, "available_objects": 42830, "declared_bytes": 100000,
                   "verified_bytes": 100000, "missing_objects": 0, "unavailable_objects": 0, "conflicting_objects": 0,
                   "profile_manifests": descriptors}
        if mutate_catalog:
            mutate_catalog(catalog)
        raw = encoded(catalog)
        self.values[self.catalog_url] = raw
        self.source = a.Source(self.catalog_url, hashlib.sha256(raw).hexdigest(), "2" * 64)
        self.http = HTTP(self.values)

    def run(self, directory, **kwargs):
        return a.download(self.source, directory, http=self.http, **kwargs)


class Tests(unittest.TestCase):
    def compact_fixture(self, *, whole=False):
        f = Fixture()
        alias = f.payloads["shared"][3:8]
        required = a.decode_required_files({"names": ["shared"] if whole else [], "compact": [{
            "name": "alias", "metapack": "shared", "offset": 3, "size": len(alias),
            "metapack_size": len(f.payloads["shared"]), "sha256": hashlib.sha256(alias).hexdigest(),
        }]})
        return f, alias, required

    def test_compact_fetch_reuses_alias_and_uses_only_its_verified_range(self):
        f, alias, required = self.compact_fixture()
        with tempfile.TemporaryDirectory() as root:
            result = f.run(root, language="en", required_names=required)
            self.assertEqual((result["total_files"], result["total_bytes"], result["downloaded_files"]), (1, len(alias), 1))
            self.assertEqual(Path(root, "alias").read_bytes(), alias)
            self.assertFalse(Path(root, "shared").exists())
            self.assertEqual(f.http.ranges, [(f.rows["shared"]["url"], 3, 7)])
            self.assertNotIn(f.rows["shared"]["url"], f.http.calls)
            f.http.ranges.clear()
            result = f.run(root, language="en", required_names=required)
            self.assertEqual(result["reused_files"], 1)
            self.assertFalse(f.http.ranges)

    def test_compact_alias_extracts_locally_and_keeps_independently_requested_parent_whole(self):
        f, alias, required = self.compact_fixture()
        with tempfile.TemporaryDirectory() as root:
            bucket = Path(root, "pac0")
            bucket.mkdir()
            Path(bucket, "shared").write_bytes(f.payloads["shared"])
            Path(root, "alias").write_bytes(b"wrong")
            self.assertEqual(f.run(root, language="en", required_names=required)["reused_files"], 1)
            self.assertEqual(Path(root, "alias").read_bytes(), alias)
            self.assertFalse(f.http.ranges)
            self.assertNotIn(f.rows["shared"]["url"], f.http.calls)
        f, alias, required = self.compact_fixture(whole=True)
        with tempfile.TemporaryDirectory() as root:
            result = f.run(root, language="en", required_names=required)
            self.assertEqual((result["total_files"], result["total_bytes"]), (1, len(f.payloads["shared"])))
            self.assertTrue(Path(root, "shared").is_file())
            self.assertFalse(Path(root, "alias").exists())
            self.assertFalse(f.http.ranges)
            self.assertEqual(f.http.calls.count(f.rows["shared"]["url"]), 1)

    def test_unsupported_range_verifies_whole_fallback_and_bad_ranges_fail_closed(self):
        f, alias, required = self.compact_fixture()
        whole_url = f.rows["shared"]["url"]

        def unexpected_body():
            self.fail("the range-ignored response should be closed before reading its body")

        with tempfile.TemporaryDirectory() as root:
            with mock.patch.object(f.http, "open_range", return_value=Response(f.payloads["shared"], unexpected_body)):
                f.run(root, language="en", required_names=required)
            self.assertEqual(f.http.calls.count(whole_url), 1)
            self.assertEqual(Path(root, "alias").read_bytes(), alias)
            self.assertFalse(Path(root, "shared").exists())

        for content_range, body, error in [("bytes 4-8/13", alias, "unexpected byte range"),
                                           ("bytes 3-7/13", b"wrong", "SHA256 verification failed")]:
            with self.subTest(error=error), tempfile.TemporaryDirectory() as root:
                f.http.calls.clear()
                response = Response(body)
                response.status = 206
                response.headers["Content-Range"] = content_range
                with mock.patch.object(f.http, "open_range", return_value=response), self.assertRaisesRegex(a.DownloadError, error):
                    f.run(root, language="en", required_names=required)
                self.assertNotIn(whole_url, f.http.calls)
                self.assertFalse(Path(root, "alias").exists())

    def test_compact_parent_missing_from_manifest_allows_verified_local_alias_only(self):
        f, alias, required = self.compact_fixture()
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaisesRegex(a.DownloadError, "1 required files.*alias"):
                f.run(root, region="jp", language="ja", required_names=required)
            self.assertFalse(f.http.ranges)
            Path(root, "alias").write_bytes(alias)
            self.assertEqual(f.run(root, region="jp", language="ja", required_names=required)["reused_files"], 1)

    def test_profile_selectors(self):
        self.assertEqual(a.select_profiles("gl", "android", "ko"), ("gl/android/ko",))
        self.assertEqual(a.select_profiles("jp", "ios", "all"), ("jp/ios/ja",))
        self.assertEqual(a.select_profiles("both", "both", "all"), a.PROFILES)
        for args in (("gl", "android", "ja"), ("both", "ios", "ko"), ("jp", "apple", "all")):
            with self.subTest(args=args), self.assertRaises(a.DownloadError):
                a.select_profiles(*args)

    def test_selected_union_shared_only_once_no_jp_or_ios(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as root:
            result = f.run(root, region="gl", platform="android", language="all", workers=2)
            self.assertEqual(result["total_files"], 3)
            self.assertEqual(result["downloaded_files"], 3)
            self.assertEqual(sorted(p.name for p in Path(root).iterdir() if p.is_file()), ["english", "korean", "shared"])
            self.assertEqual(f.http.calls.count(f.rows["shared"]["url"]), 1)
            self.assertNotIn(f.rows["japanese"]["url"], f.http.calls)
            self.assertFalse(any("/gl/ios/" in url for url in f.http.calls))

    def test_verified_metadata_reused_across_runs_and_selection_changes(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as root:
            f.run(root, language="en")
            f.http.calls.clear()
            result = f.run(root, language="en")
            self.assertEqual(f.http.calls, [])
            self.assertEqual(result["transferred_bytes"], 0)
            f.run(root, language="ko")
            self.assertEqual(f.http.calls,
                             [a.archive_url(f.index, "profiles/gl/android/ko.json"), f.rows["korean"]["url"]])
            cache = Path(root, a.METADATA_DIR)
            self.assertEqual(sorted(p.name for p in cache.iterdir()),
                             [".catalog.json", ".gl-android-en.json", ".gl-android-ko.json"])

    def test_metadata_cache_replaces_corrupt_or_unpinned_slots(self):
        f = Fixture()
        profile = a.archive_url(f.index, "profiles/gl/android/en.json")
        with tempfile.TemporaryDirectory() as root:
            f.run(root, language="en")
            cache = Path(root, a.METADATA_DIR)
            for leaf, url in ((".catalog.json", f.catalog_url), (".gl-android-en.json", profile)):
                with self.subTest(leaf=leaf):
                    entry = cache / leaf
                    entry.write_bytes(b"x" * len(f.values[url]))  # Keep the expected length.
                    f.http.calls.clear()
                    f.run(root, language="en")
                    self.assertEqual(f.http.calls, [url])
                    self.assertEqual(entry.read_bytes(), f.values[url])

            def revise_profile(name, header, objects):
                if name == "gl/android/en":
                    header["publication_note"] = "new reviewed manifest"

            revised = Fixture(mutate_profile=revise_profile)
            revised.run(root, language="en")
            self.assertEqual(revised.http.calls, [revised.catalog_url, profile])
            self.assertEqual(sorted(p.name for p in cache.iterdir()), [".catalog.json", ".gl-android-en.json"])
            self.assertEqual((cache / ".gl-android-en.json").read_bytes(), revised.values[profile])

    @unittest.skipIf(os.name == "nt", "symbolic link setup requires Windows developer permissions")
    def test_metadata_cache_does_not_follow_directory_or_file_symlinks(self):
        f = Fixture()
        profile = a.archive_url(f.index, "profiles/gl/android/en.json")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, external = root / "packs", root / "external"
            packs.mkdir()
            external.mkdir()
            (external / ".catalog.json").write_bytes(f.values[f.catalog_url])

            cache = packs / a.METADATA_DIR
            cache.symlink_to(external, target_is_directory=True)
            f.run(packs, language="en")
            self.assertIn(f.catalog_url, f.http.calls)
            self.assertTrue(cache.is_symlink())
            self.assertEqual([p.name for p in external.iterdir()], [".catalog.json"])
            cache.unlink()
            cache.mkdir()

            (cache / ".catalog.json").symlink_to(external / ".catalog.json")
            f.http.calls.clear()
            f.run(packs, language="en")
            self.assertEqual(f.http.calls, [f.catalog_url, profile])
            self.assertTrue((cache / ".catalog.json").is_symlink())
            self.assertEqual((external / ".catalog.json").read_bytes(), f.values[f.catalog_url])
            self.assertEqual((cache / ".gl-android-en.json").read_bytes(), f.values[profile])

    def test_existing_verified_files_reused_and_corruption_repaired(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as root:
            f.run(root, language="en")
            Path(root, "english").write_bytes(b"corruption")
            f.http.calls.clear()
            result = f.run(root, language="en")
            self.assertEqual(result["reused_files"], 1)
            self.assertEqual(result["downloaded_files"], 1)
            self.assertEqual(Path(root, "english").read_bytes(), f.payloads["english"])
            self.assertNotIn(f.rows["shared"]["url"], f.http.calls)

    def test_reuses_flat_static_and_nested_alias_without_moving_either(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, static, external = root / "packs", root / "static", root / "external"
            for folder in (packs, static, external):
                folder.mkdir()
            (packs / "bucket").symlink_to(external, target_is_directory=True)
            (external / "cycle").symlink_to(packs, target_is_directory=True)
            source_shared = root / "shared-source"
            source_shared.write_bytes(f.payloads["shared"])
            (external / "shared").symlink_to(source_shared)
            (static / "english").write_bytes(f.payloads["english"])

            result = f.run(packs, language="en", static_packs=static)
            self.assertEqual((result["reused_files"], result["downloaded_files"]), (2, 0))
            self.assertEqual([path.name for path in packs.iterdir() if path.name != a.METADATA_DIR], ["bucket"])
            self.assertTrue((external / "shared").is_symlink())
            self.assertEqual(source_shared.read_bytes(), f.payloads["shared"])
            self.assertEqual((static / "english").read_bytes(), f.payloads["english"])
            self.assertFalse(any(pack["url"] in f.http.calls for pack in f.rows.values()))

    def test_repairs_served_corruption_even_with_valid_lower_priority_alias(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, static = root / "packs", root / "static"
            first, last = packs / "01-first", packs / "99-last"
            for folder in (packs, static, first, last):
                folder.mkdir()
            wrong_english = b"?" * len(f.payloads["english"])
            wrong_shared = b"?" * len(f.payloads["shared"])
            (packs / "english").write_bytes(wrong_english)
            (first / "english").write_bytes(f.payloads["english"])
            (first / "shared").write_bytes(f.payloads["shared"])
            (last / "shared").write_bytes(wrong_shared)
            for name in ("shared", "english"):
                (static / name).write_bytes(f.payloads[name])

            result = f.run(packs, language="en", static_packs=static)
            self.assertEqual((result["reused_files"], result["downloaded_files"]), (0, 2))
            for name in ("shared", "english"):
                self.assertIn(f.rows[name]["url"], f.http.calls)
                self.assertEqual((packs / name).read_bytes(), f.payloads[name])
                self.assertEqual((static / name).read_bytes(), f.payloads[name])
            self.assertEqual((last / "shared").read_bytes(), wrong_shared)
            self.assertEqual((first / "shared").read_bytes(), f.payloads["shared"])

    def test_static_lookup_is_flat_and_uses_exact_filename(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, static = root / "packs", root / "static"
            (static / "bucket").mkdir(parents=True)
            (static / "bucket" / "shared").write_bytes(f.payloads["shared"])
            (static / "english-backup").write_bytes(f.payloads["english"])
            result = f.run(packs, language="en", static_packs=static)
            self.assertEqual((result["reused_files"], result["downloaded_files"]), (0, 2))
            self.assertTrue((static / "bucket" / "shared").is_file())

    def test_missing_only_uses_exact_required_scope_and_reports_local_unpublished_files(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, static = root / "packs", root / "static"
            static.mkdir()
            (static / "local-costume").write_bytes(b"owner content")
            result = f.run(packs, language="en", static_packs=static,
                           required_names={"local-costume", "english"})
            self.assertEqual((result["total_files"], result["downloaded_files"], result["local_unpublished_files"]),
                             (1, 1, 1))
            self.assertEqual(result["completed_bytes"], len(f.payloads["english"]))
            self.assertEqual((static / "local-costume").read_bytes(), b"owner content")
            self.assertEqual([path.name for path in packs.iterdir() if path.is_file()], ["english"])
            self.assertNotIn(f.rows["shared"]["url"], f.http.calls)

    def test_songs_of_earlier_installers_count_as_present(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            packs, static = root / "packs", root / "static"
            (static / "assets").mkdir(parents=True)
            (static / "assets/song").write_bytes(b"owner content")
            result = f.run(packs, language="en", static_packs=static, required_names={"song", "english"})
            self.assertEqual((result["downloaded_files"], result["local_unpublished_files"]), (1, 1))

    def test_a_download_removes_what_a_stopped_one_left(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            packs = Path(directory)
            for name, age in ((".elichika-download-old", 7200), (".elichika-download-running", 5)):
                (packs / name).mkdir()
                for file in ("asset-1", "selection.sqlite3"):
                    (packs / name / file).write_bytes(b"x")
                    os.utime(packs / name / file, (time.time() - 7200,) * 2)
                os.utime(packs / name / "asset-1", (time.time() - age,) * 2)
                os.utime(packs / name, (time.time() - age,) * 2)
            f.run(packs, language="en")
            self.assertEqual([path.name for path in packs.iterdir() if path.is_dir() and path.name.startswith(".elichika-download-")],
                             [".elichika-download-running"])

    def test_unavailable_required_names_are_reported_before_pack_transfer(self):
        for missing in ("local-costume", "English"):
            f = Fixture()
            with self.subTest(missing=missing), tempfile.TemporaryDirectory() as root:
                with self.assertRaisesRegex(a.DownloadError, f"1 required files.*{missing}"):
                    f.run(root, language="en", required_names={"shared", missing})
                self.assertFalse(any(pack["url"] in f.http.calls for pack in f.rows.values()))
                self.assertEqual(list(Path(root).iterdir()), [])

    def test_required_names_cannot_bypass_manifest_validation(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "42,830"):
            f.run(root, region="both", platform="both", required_names=[])
        invalid = ({"../escape"}, {"has/slash"}, ["english", "english"], {"english": 1}, [True])
        for names in invalid:
            f = Fixture()
            with self.subTest(names=names), tempfile.TemporaryDirectory() as root, self.assertRaises(a.DownloadError):
                f.run(root, required_names=names)
                self.assertEqual(f.http.calls, [])

    def test_wrong_payload_sha_keeps_existing_file_and_cleans_temps(self):
        f = Fixture()
        f.values[f.rows["english"]["url"]] = b"WRONG---"
        with tempfile.TemporaryDirectory() as root:
            Path(root, "english").write_bytes(b"old")
            with self.assertRaisesRegex(a.DownloadError, "english: SHA256"):
                f.run(root, language="en", workers=1)
            self.assertEqual(Path(root, "english").read_bytes(), b"old")
            self.assertFalse(any(p.name.startswith(".elichika-download-") for p in Path(root).iterdir()))

    def test_cancel_mid_transfer_does_not_replace_current_asset(self):
        f, cancel = Fixture(), threading.Event()
        f.http.hooks[f.rows["english"]["url"]] = cancel.set
        with tempfile.TemporaryDirectory() as root:
            Path(root, "english").write_bytes(b"old")
            with self.assertRaises(a.Cancelled):
                f.run(root, language="en", workers=1, cancelled=cancel.is_set)
            self.assertEqual(Path(root, "english").read_bytes(), b"old")
            self.assertFalse(any(p.name.startswith(".elichika-download-") for p in Path(root).iterdir()))

    def test_cancel_retains_verified_files_and_next_call_resumes(self):
        f, cancel = Fixture(), threading.Event()
        shared_url = f.rows["shared"]["url"]
        f.http.hooks[shared_url] = cancel.set
        with tempfile.TemporaryDirectory() as root:
            with self.assertRaises(a.Cancelled):
                f.run(root, language="en", workers=1, cancelled=cancel.is_set)
            self.assertEqual(Path(root, "english").read_bytes(), f.payloads["english"])
            self.assertFalse(Path(root, "shared").exists())
            f.http.hooks.clear()
            f.http.calls.clear()
            result = f.run(root, language="en", workers=1)
            self.assertEqual(result["reused_files"], 1)
            self.assertEqual(result["downloaded_files"], 1)
            self.assertNotIn(f.rows["english"]["url"], f.http.calls)

    def test_catalog_digest_pin_checked_before_profiles(self):
        f = Fixture()
        bad = a.Source(f.source.catalog_url, "0" * 64, f.source.target_manifest_sha256)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "SHA256"):
            a.download(bad, root, http=f.http)
        self.assertEqual(f.http.calls, [f.catalog_url])

    def test_profile_digest_pin_checked_before_asset_writes(self):
        f = Fixture()
        url = a.archive_url(f.index, "profiles/gl/android/en.json")
        f.values[url] += b" "
        with tempfile.TemporaryDirectory() as root, self.assertRaises(a.DownloadError):
            f.run(root, language="en")
            self.assertEqual(list(Path(root).iterdir()), [])

    def test_incomplete_or_wrong_total_catalog_rejected(self):
        for mutate in (lambda c: c.update(status="INCOMPLETE"), lambda c: c.update(expected_objects=42778),
                       lambda c: c.update(missing_objects=1), lambda c: c.update(target_manifest_sha256="3" * 64),
                       lambda c: c.update(schema=True)):
            f = Fixture(mutate_catalog=mutate)
            with self.subTest(mutate=mutate), tempfile.TemporaryDirectory() as root, self.assertRaises(a.DownloadError):
                f.run(root, language="en")

    def test_duplicate_descriptor_rejected(self):
        def mutate(c):
            c["profile_manifests"][-1] = c["profile_manifests"][0]
        f = Fixture(mutate_catalog=mutate)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "Duplicate"):
            f.run(root)

    def test_duplicate_profile_object_rejected(self):
        def mutate(p, h, objects):
            if p == "gl/android/en":
                objects.append(objects[0])
                h.update(expected_objects=3, available_objects=3, declared_bytes=h["declared_bytes"] + objects[0]["size"], verified_bytes=h["verified_bytes"] + objects[0]["size"])
        f = Fixture(mutate_profile=mutate)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "duplicate asset"):
            f.run(root, language="en")

    def test_cross_profile_conflicting_shared_hash_rejected(self):
        def mutate(p, h, objects):
            if p == "gl/android/ko":
                objects[0]["sha256"] = "4" * 64
        f = Fixture(mutate_profile=mutate)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "disagree"):
            f.run(root)

    def test_path_escape_and_foreign_urls_rejected(self):
        for field, value in (("name", "../escape"), ("path", "../escape"), ("url", "https://example.com/file"), ("size", True), ("profiles", [{}])):
            def mutate(p, h, objects):
                if p == "gl/android/en":
                    objects[0][field] = value
            f = Fixture(mutate_profile=mutate)
            with self.subTest(field=field), tempfile.TemporaryDirectory() as root, self.assertRaises(a.DownloadError):
                f.run(root, language="en")

    def test_symlink_destination_never_follows_or_replaces_target(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory, "packs")
            root.mkdir()
            outside = Path(directory, "user-file")
            outside.write_bytes(b"keep")
            (root / "english").symlink_to(outside)
            with self.assertRaisesRegex(a.DownloadError, "symbolic links"):
                f.run(root, language="en", workers=1)
            self.assertEqual(outside.read_bytes(), b"keep")
            self.assertTrue((root / "english").is_symlink())

    def test_symlink_pack_directory_rejected(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as directory:
            real = Path(directory, "real")
            real.mkdir()
            link = Path(directory, "packs")
            link.symlink_to(real, target_is_directory=True)
            with self.assertRaises(a.DownloadError):
                f.run(link)
            self.assertEqual(list(real.iterdir()), [])

    def test_http_status_reason_is_specific_and_bounded_retry(self):
        f = Fixture()
        url = f.rows["english"]["url"]
        f.values[url] = urllib.error.HTTPError(url, 404, "not found", {}, None)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "english: archive.org returned HTTP 404"):
            f.run(root, language="en", workers=1)
        self.assertEqual(f.http.calls.count(url), 1)

    def test_observer_exception_does_not_break_transfer(self):
        f = Fixture()
        def observer(_):
            raise RuntimeError("UI unavailable")
        with tempfile.TemporaryDirectory() as root:
            self.assertEqual(f.run(root, language="en", progress=observer)["downloaded_files"], 2)

    def test_all_profiles_union_must_match_global_42830(self):
        f = Fixture()
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "42,830"):
            f.run(root, region="both", platform="both")

    def test_progress_throttle_and_final_completion(self):
        f, seen = Fixture(), []
        with tempfile.TemporaryDirectory() as root:
            f.run(root, language="en", progress=seen.append)
        self.assertEqual(seen[-1]["stage"], "complete")
        self.assertEqual(seen[-1]["percent"], 100)
        self.assertEqual(seen[-1]["completed_files"], 2)
        self.assertLessEqual(len(seen), 7)
        mapped = a.console_progress_record(seen[-1])
        self.assertEqual(mapped["completed"], mapped["total"])
        self.assertEqual(mapped["stage"], "archive_complete")

    def test_streamed_parser_crosses_boundaries_and_rejects_trailer(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "profile.json")
            records = [{"padding": "x" * 15000}, {"padding": "y" * 15000}]
            raw = b'{"profile":"fixture","objects":[' + b",".join(encoded(r).rstrip() for r in records) + b"]}\n"
            path.write_bytes(raw)
            self.assertEqual(list(a.profile_records(path)), [{"profile": "fixture"}, *records])
            path.write_bytes(raw + b"{}")
            with self.assertRaises(a.DownloadError):
                list(a.profile_records(path))

    def test_unsafe_source_urls_are_rejected_before_network(self):
        for url in ("http://archive.org/download/item/catalog.json", "https://user:password@archive.org/download/item/catalog.json", "https://archive.org.evil.test/download/item/catalog.json", "https://archive.org/download/item/../catalog.json"):
            with self.subTest(url=url), self.assertRaises(a.DownloadError):
                a.Source(url, "1" * 64, "2" * 64).validate()

    def test_disk_write_failure_is_not_retried_as_network(self):
        progress = a.Progress(None, lambda: False)
        f = Fixture()
        output = mock.Mock()
        output.write.side_effect = OSError(28, "No space left on device")
        url = f.rows["english"]["url"]
        with self.assertRaisesRegex(a.DownloadError, "temporary asset write failed.*No space"):
            a.fetch(f.http, url, output, 100, progress, label="english")
        self.assertEqual(f.http.calls, [url])

    def test_transfer_has_whole_response_deadline(self):
        f, observer = Fixture(), mock.Mock()
        url = f.rows["english"]["url"]
        with tempfile.TemporaryFile() as output, mock.patch.object(a.time, "monotonic", side_effect=[0, 1801]):
            with self.assertRaisesRegex(a.DownloadError, "exceeded 30 minutes"):
                a.fetch(f.http, url, output, 100, observer, label="english")
            self.assertEqual(output.tell(), 0)

    def test_retryable_http_error_is_retried_without_output_duplication(self):
        f = Fixture()
        url = f.rows["english"]["url"]
        original = f.http.open
        calls = 0
        def transient(request_url):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise urllib.error.HTTPError(url, 503, "temporary", {"Retry-After": "1"}, None)
            return original(request_url)
        with tempfile.TemporaryFile() as output, mock.patch.object(f.http, "open", side_effect=transient), mock.patch.object(a.Progress, "wait"):
            a.fetch(f.http, url, output, 100, a.Progress(None, lambda: False), sha256=f.rows["english"]["sha256"], label="english")
            output.seek(0)
            self.assertEqual(output.read(), f.payloads["english"])
        self.assertEqual(calls, 2)

    def test_network_failure_retains_specific_reason_without_remote_body(self):
        f = Fixture()
        url = f.rows["english"]["url"]
        f.values[url] = urllib.error.URLError(OSError("DNS lookup failed for archive.org"))
        with tempfile.TemporaryFile() as output, mock.patch.object(a.Progress, "wait"):
            with self.assertRaisesRegex(a.DownloadError, "english: archive.org download failed.*DNS lookup failed"):
                a.fetch(f.http, url, output, 100, a.Progress(None, lambda: False), label="english")
        self.assertEqual(f.http.calls.count(url), 4)

    def test_casefold_destination_collision_is_rejected(self):
        def mutate(p, h, objects):
            if p == "gl/android/ko":
                row = objects[0]
                row.update(name="SHARED", path="packs/SHARED", url=a.archive_url(row["item"], "packs/SHARED"))
        f = Fixture(mutate_profile=mutate)
        with tempfile.TemporaryDirectory() as root, self.assertRaisesRegex(a.DownloadError, "disagree"):
            f.run(root)

    def test_peer_transfer_stops_after_another_worker_fails(self):
        f, started, iterations = Fixture(), threading.Event(), []
        original = a.fetch
        def transfer(http, url, output, maximum, progress, **kwargs):
            if kwargs.get("label") == "english":
                self.assertTrue(started.wait(1))
                raise a.DownloadError("english: intentional transfer failure")
            if kwargs.get("label") == "shared":
                started.set()
                for i in range(1000):
                    iterations.append(i)
                    progress.check()
                    time.sleep(.001)
                self.fail("peer transfer was not stopped")
            return original(http, url, output, maximum, progress, **kwargs)
        with tempfile.TemporaryDirectory() as root, mock.patch.object(a, "fetch", side_effect=transfer):
            with self.assertRaisesRegex(a.DownloadError, "english: intentional"):
                f.run(root, language="en", workers=2)
        self.assertLess(len(iterations), 1000)


class _Position(a.Progress):
    """What a resumable download reports: positions and retries, without the pauses."""

    def __init__(self):
        super().__init__(None, lambda: False)
        self.positions, self.retries = [], []

    def position(self, count):
        self.positions.append(count)

    def retry(self, attempt, limit, pause, reason):
        self.retries.append((attempt, limit, reason))

    def wait(self, seconds):
        self.check()


class ResumeTests(unittest.TestCase):
    URL = "https://archive.org/download/item/file.bin"
    DATA = bytes(range(256)) * 40

    def file(self, data=b""):
        output = tempfile.TemporaryFile()
        self.addCleanup(output.close)
        output.write(data)
        return output

    def contents(self, output):
        output.seek(0)
        return output.read()

    def fetch(self, http, output, progress=None):
        return a.fetch(http, self.URL, output, len(self.DATA), progress or _Position(), size=len(self.DATA),
                                sha256=hashlib.sha256(self.DATA).hexdigest(), label="file.bin", resume=True)

    def test_a_partial_file_is_continued_and_verified_as_a_whole(self):
        http, output, progress = HTTP({self.URL: self.DATA}), self.file(self.DATA[:3000]), _Position()
        self.assertEqual(self.fetch(http, output, progress), len(self.DATA))
        self.assertEqual((http.calls, http.ranges), ([], [(self.URL, 3000, len(self.DATA) - 1)]))
        self.assertEqual((self.contents(output), progress.positions[0], progress.positions[-1]), (self.DATA, 3000, len(self.DATA)))
        # A complete file needs no request, and one that only has the right length starts again.
        http = HTTP({self.URL: self.DATA})
        self.fetch(http, output)
        self.assertEqual((http.calls, http.ranges), ([], []))
        output = self.file(bytes(len(self.DATA)))
        self.fetch(http, output)
        self.assertEqual((http.calls, self.contents(output)), ([self.URL], self.DATA))

    def test_a_cut_connection_is_retried_from_the_last_byte(self):
        class Cut(HTTP):
            def open(self, url):
                response = super().open(url)
                response.truncate(5000)
                return response
        http, output, progress = Cut({self.URL: self.DATA}), self.file(), _Position()
        self.fetch(http, output, progress)
        self.assertEqual((http.calls, http.ranges), ([self.URL], [(self.URL, 5000, len(self.DATA) - 1)]))
        self.assertEqual((len(progress.retries), self.contents(output)), (1, self.DATA))

    def test_a_prefix_of_something_else_is_dropped(self):
        http, output, progress = HTTP({self.URL: self.DATA}), self.file(b"x" * 100), _Position()
        self.fetch(http, output, progress)
        self.assertEqual((http.ranges, http.calls, self.contents(output)), ([(self.URL, 100, len(self.DATA) - 1)], [self.URL], self.DATA))

    def test_only_a_pinned_whole_file_may_be_continued(self):
        with self.assertRaises(a.DownloadError):
            a.fetch(HTTP({}), self.URL, io.BytesIO(), 10, _Position(), size=10, resume=True)


class _Headers(dict):
    def get(self, key, default=None):
        return super().get(key.lower(), default)


class _Response:
    def __init__(self, status, body=b"", headers=None):
        self.status, self.reason, self._body = status, "x", io.BytesIO(body)
        self.headers, self.will_close, self._size = _Headers({k.lower(): v for k, v in (headers or {}).items()}), False, len(body)

    def read(self, amount=-1):
        return self._body.read() if amount is None or amount < 0 else self._body.read(amount)

    def isclosed(self):
        return self._body.tell() == self._size


class _Archive:
    """archive.org redirects /download/ITEM/PATH to a data node; nodes serve the files."""

    def __init__(self, node="ia800100.us.archive.org"):
        self.node, self.requests, self.connects, self.files, self.lock = node, [], [], {}, threading.Lock()
        self.status = {}

    def connect(self, host):
        archive = self
        with self.lock:
            self.connects.append(host)

        class Connection:
            closed, pending = False, None

            def request(self, method, path, headers):
                with archive.lock:
                    archive.requests.append((host, path, headers.get("Range")))
                self.pending = (path, headers)

            def getresponse(self):
                path, headers = self.pending
                if host == "archive.org":
                    if host in archive.status:
                        return _Response(archive.status[host], headers={"Retry-After": "3"})
                    item_path = path[len("/download/"):]
                    return _Response(302, headers={"Location": f"https://{archive.node}/7/items/{item_path}"})
                if host in archive.status:
                    return _Response(archive.status[host])
                if host != archive.node:
                    return _Response(404)
                return _Response(200, archive.files[path.split("/items/", 1)[1]])

            def close(self):
                self.closed = True

        return Connection()


class KeepAliveTests(unittest.TestCase):
    def setUp(self):
        self.archive = _Archive()
        self.archive.files = {"item1/a.bin": b"A" * 300, "item1/b.bin": b"B" * 70}
        self.slept = []
        self.http = a.KeepAliveHTTP(connect=self.archive.connect, sleep=self.slept.append)

    def get(self, url):
        with self.http.open(url) as response:
            self.assertEqual(response.status, 200)
            return response.read()

    def test_later_files_of_an_item_go_straight_to_its_node_on_one_connection(self):
        self.assertEqual(self.get(a.archive_url("item1", "a.bin")), b"A" * 300)
        self.assertEqual(self.get(a.archive_url("item1", "b.bin")), b"B" * 70)
        hosts = [host for host, _, _ in self.archive.requests]
        self.assertEqual(hosts, ["archive.org", self.archive.node, self.archive.node])
        self.assertEqual(sorted(self.archive.connects), sorted(["archive.org", self.archive.node]))

    def test_a_range_request_keeps_its_range_through_the_redirect(self):
        with self.http.open_range(a.archive_url("item1", "a.bin"), 10, 19) as response:
            response.read()
        self.assertEqual([r for _, _, r in self.archive.requests], ["bytes=10-19", "bytes=10-19"])

    def test_a_node_that_stops_serving_the_item_is_forgotten_and_archive_org_is_asked_again(self):
        self.get(a.archive_url("item1", "a.bin"))
        self.archive.status[self.archive.node] = 404
        old = self.archive.node
        self.archive.node = "ia900200.us.archive.org"
        self.assertEqual(self.get(a.archive_url("item1", "b.bin")), b"B" * 70)
        self.assertEqual([h for h, _, _ in self.archive.requests][-3:], [old, "archive.org", self.archive.node])

    def test_a_redirect_outside_archive_org_is_refused(self):
        self.archive.node = "evil.example.com"
        with self.assertRaisesRegex(a.DownloadError, "outside its public HTTPS hosts"):
            self.http.open(a.archive_url("item1", "a.bin"))

    def test_throttling_pauses_every_later_request(self):
        self.archive.status["archive.org"] = 429
        with self.assertRaises(urllib.error.HTTPError) as caught:
            self.http.open(a.archive_url("item1", "a.bin"))
        self.assertEqual(caught.exception.code, 429)
        self.assertEqual(caught.exception.headers.get("Retry-After"), "3")
        del self.archive.status["archive.org"]
        self.get(a.archive_url("item1", "a.bin"))
        self.assertTrue(self.slept)

    def test_an_unfinished_response_drops_its_connection(self):
        with self.http.open(a.archive_url("item1", "a.bin")) as response:
            response.read(5)
        self.get(a.archive_url("item1", "b.bin"))
        # The node was forgotten with the dropped connection: archive.org is asked again, on new connections.
        self.assertEqual([h for h, _, _ in self.archive.requests][-2:], ["archive.org", self.archive.node])
        self.assertEqual(self.archive.connects.count(self.archive.node), 2)

    def test_fetch_verifies_a_file_read_over_kept_alive_connections(self):
        body = self.archive.files["item1/a.bin"]
        report = a.Progress(None, lambda: False)
        with tempfile.TemporaryFile() as output:
            count = a.fetch(self.http, a.archive_url("item1", "a.bin"), output, len(body), report, size=len(body),
                            sha256=hashlib.sha256(body).hexdigest(), label="a.bin")
        self.assertEqual(count, len(body))

    def test_the_default_client_keeps_connections_unless_a_proxy_is_set(self):
        with mock.patch.object(a.urllib.request, "getproxies", return_value={}):
            self.assertIsInstance(a.public_http(), a.KeepAliveHTTP)
        with mock.patch.object(a.urllib.request, "getproxies", return_value={"https": "http://proxy:3128"}):
            self.assertIsInstance(a.public_http(), a.PublicHTTP)


if __name__ == "__main__":
    unittest.main()
