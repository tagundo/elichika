"""Install MV for the iOS game: the bundles are converted, the iOS catalogs name them, Remove MV takes them along."""
from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import unittest
from unittest.mock import patch

import database_maintenance
import mv_song_catalog_delta as catalog_delta
import mv_song_ledger as ledger
import mv_song_pack
import mv_studio_manage as manage
import sifac_ios_pack

sys.path.insert(0, str(Path(__file__).resolve().parent))
from mv_pack_fixture import GL, LANGUAGES, Song, bundle, dump, install, listing, rows  # noqa: E402
from test_mv_song_remove import RemoveTestCase  # noqa: E402
from test_mv_studio_manage import png  # noqa: E402

BUNDLES = ("timeline", "stage", "effect", "suit")
CONVERT = sifac_ios_pack.to_ios_file


def longer(source, target, *, shaders):
    """The real conversion with another size, as a bundle with shaders gets."""
    CONVERT(source, target, shaders=shaders)
    with open(target, "ab") as out:
        out.write(b"ios")
    content = mv_song_pack._file_content(Path(target))
    return content.sha256, content.bytes


def refused(source, target, *, shaders):
    raise sifac_ios_pack.ShaderNeeded(["Test/Unknown"])


def converter(function):
    return patch.object(sifac_ios_pack, "to_ios_file", function)


def ios_rows(song, sizes=None):
    """The rows of the song's iOS catalogs with converted files; without sizes the ones the package has."""
    tables = song.delta["catalogs"]["asset_i_ko.db"]
    return catalog_delta._with_ios_files(tables, sizes) if sizes else tables


class IosFilesTests(RemoveTestCase):
    def setUp(self):
        super().setUp()
        longer_files = converter(longer)
        longer_files.start()
        self.addCleanup(longer_files.stop)

    def ios_files(self, song, roles=BUNDLES):
        return {song.packs[role]: (self.root / "static" / (song.packs[role] + "_i")).stat().st_size
                for role in roles if role in song.packs}

    def assert_rows(self, song, platform, tables):
        for language in LANGUAGES:
            for table, entry in tables.items():
                found = rows(self.root, f"asset_{platform}_{language}.db", table)
                for old, new in entry["rows"]:
                    if old is None:
                        self.assertIn(tuple(new), found, (platform, language, table))

    def assert_plays_on(self, song, *platforms, files=None):
        """The rows of both games, the files they name and the headers of the song's packages."""
        self.assert_rows(song, "a", song.delta["catalogs"]["asset_a_ko.db"])
        self.assert_rows(song, "i", ios_rows(song, files or (self.ios_files(song) if "ios" in platforms else None)))
        for platform in "ai":
            for language in LANGUAGES:
                catalog = f"asset_{platform}_{language}.db"
                mapped = {}
                for key, pack, size, *_ in rows(self.root, catalog, "m_asset_package_mapping"):
                    mapped.setdefault(key, []).append((pack, size))
                    if pack.startswith("mvstudio_"):
                        self.assertEqual((self.root / "static" / pack).stat().st_size, size)
                for key, version, count in rows(self.root, catalog, "m_asset_package"):
                    if key != "main" or any(pack.startswith("mvstudio_") for pack, _ in mapped[key]):
                        self.assertEqual((version, count), (listing(mapped[key]), len(mapped[key])), (catalog, key))
        for pack, data in song.payload.items():
            self.assertEqual((self.root / "static" / pack).read_bytes(), data)

    def assert_gone(self):
        self.catalogs_equal_stock(userdata=True)
        self.assertEqual(self.game_files(), [])

    def test_each_game_gets_its_own_bundles_and_both_the_same_audio_and_jacket(self):
        song = Song(93004, suit=True, jacket=True, unity=True)
        with converter(CONVERT):
            result = install(self.root, self.pack(song))
        self.assertEqual((result["platforms"], result["iosProblem"], result["filesAdded"]),
                         (("android", "ios"), None, len(song.files) + len(BUNDLES)))
        self.assert_plays_on(song, "android", "ios")
        for role, pack in song.packs.items():
            path = self.root / "static" / (pack + "_i")
            if role in BUNDLES:
                self.assertEqual(path.read_bytes(), sifac_ios_pack.to_ios(song.payload[pack]))
                self.assertNotEqual(path.read_bytes(), song.payload[pack])
                self.assertEqual(path.stat().st_mode & 0o044, 0o044)
            else:
                self.assertFalse(path.exists(), role)
        self.assertEqual(rows(self.root, "asset_i_ko.db", "m_asset_pack", "pack_name IN (?,?)",
                              (song.packs["stage"], song.packs["jacket"])), [(song.packs["jacket"], 0)])

    def test_a_bundle_that_is_for_ios_already_is_used_as_it_is(self):
        source, target = self.base / "bundle", self.base / "bundle_i"
        source.write_bytes(sifac_ios_pack.to_ios(bundle("a prop the package has for both games")))
        with converter(CONVERT):
            self.assertIsNone(mv_song_pack._convert(source, target, mv_song_pack._file_content(source), []))
        self.assertFalse(target.exists())

    def test_a_repeated_install_changes_nothing_and_converts_nothing(self):
        song = Song(93004, suit=True, unity=True)
        pack = self.pack(song)  # Built once: a rebuilt ZIP has other times and is another file.
        install(self.root, pack)
        before = self.database_bytes()
        with converter(refused):
            result = install(self.root, pack)
        self.assertEqual((result["platforms"], result["filesAdded"]), (("android", "ios"), 0))
        self.assertEqual(self.database_bytes(), before)
        damaged = self.root / "static" / (song.packs["stage"] + "_i")
        whole = damaged.read_bytes()
        damaged.write_bytes(b"cut off")
        self.assertEqual(install(self.root, pack)["filesAdded"], 1)
        self.assertEqual((damaged.read_bytes(), self.database_bytes()), (whole, before))

    def test_removal_takes_the_ios_files_into_the_backup(self):
        song = Song(93004, suit=True, jacket=True, unity=True)
        install(self.root, self.pack(song))
        made = {pack + "_i" for pack in self.ios_files(song)}
        review, result = self.remove(93004)
        self.assertEqual(set(review["summary"]["packs"]["move"]), set(song.packs.values()) | made)
        self.assertEqual(set(result["movedPacks"]), set(song.packs.values()) | made)
        self.assertEqual({path.name for path in (Path(result["backup"]) / "static").iterdir()},
                         set(song.packs.values()) | made)
        self.assert_gone()

    def test_an_older_backup_gets_the_ios_files_it_names_before_they_go(self):
        first, second = Song(93004, unity=True), Song(93005, unity=True)
        install(self.root, self.pack(first))
        install(self.root, self.pack(second))
        _, result = self.remove(93005)
        kept = Path(result["backup"]) / "static"
        self.assertFalse((kept / (first.packs["stage"] + "_i")).exists())
        self.remove(93004)
        for pack in first.packs.values():
            self.assertTrue((kept / pack).is_file())
        for pack in (first.packs[role] + "_i" for role in BUNDLES[:3]):
            self.assertTrue((kept / pack).is_file())
        self.assert_gone()

    def test_mv_studio_keeps_the_ios_timeline(self):
        song = Song(93004, suit=True, jacket=True, unity=True)
        install(self.root, self.pack(song))
        def packages(platform):
            """What the game of this platform downloads, by the name of the Android bundle."""
            return {name.removesuffix("_i") for _key, name, *_ in
                    rows(self.root, f"asset_{platform}_ko.db", "m_asset_package_mapping")
                    if name.startswith("mvstudio_") and (platform == "a" or name.endswith("_i"))}
        listed = {row["liveId"]: row for row in manage.list_mv_songs(self.root, region="gl")}
        self.assertEqual(listed[song.live]["platforms"], {"android": "custom", "ios": "custom"})
        with database_maintenance.guard(self.root):
            manage.update_mv_song(self.root, region="gl", live_id=song.live, jacket=png(400, 400), log=None)
        self.assertIn(song.packs["timeline"], packages("i"))
        self.assertEqual(packages("i"), packages("a") & {song.packs[role] for role in BUNDLES})

    def test_a_song_that_cannot_be_converted_is_an_android_song_as_before(self):
        song = Song(93004, unity="shader")
        result = install(self.root, self.pack(song))
        self.assertEqual(result["platforms"], ("android",))
        self.assertIn(song.packs["timeline"], result["iosProblem"])
        self.assert_plays_on(song, "android")
        self.assertEqual(sorted(self.game_files()), sorted(song.files))
        self.remove(93004)
        self.assert_gone()

    def test_the_iphone_app_refuses_it_before_writing(self):
        before = self.database_bytes()
        with patch.object(mv_song_pack.sys, "platform", "ios"):
            with self.assertRaisesRegex(mv_song_pack.PackError, "cannot be converted for the iPhone game") as caught:
                install(self.root, self.pack(Song(93004, unity="shader")))
            self.assertTrue(caught.exception.labels)
            self.assertEqual((self.database_bytes(), self.game_files()), (before, []))
            self.assertEqual(install(self.root, self.pack(Song(93005, unity=True)))["platforms"], ("android", "ios"))

    def test_an_installed_android_song_is_upgraded_by_installing_it_again(self):
        song = Song(93004, suit=True, jacket=True, unity=True)
        with converter(refused):
            self.assertEqual(install(self.root, self.pack(song))["platforms"], ("android",))
        self.assert_plays_on(song, "android")
        self.assertEqual(install(self.root, self.pack(song))["platforms"], ("android", "ios"))
        self.assert_plays_on(song, "android", "ios")
        self.assertEqual(rows(self.root, "asset_i_ko.db", "m_asset_package_mapping", "pack_name=?",
                              (song.packs["stage"],)), [])
        self.remove(93004)
        self.assert_gone()

    def test_updates_between_versions_with_and_without_ios_files(self):
        first = Song(93004, suit=True, unity=True)
        changed = {"variants": {"timeline": "b", "stage": "b"}}
        for before, after, version in ((refused, longer, Song(93004, revision=2, suit=True, unity=True, **changed)),
                                       (longer, longer, Song(93004, revision=2, suit=True, unity=True, **changed)),
                                       (longer, refused, Song(93004, revision=2, suit=True, unity=True, **changed)),
                                       (longer, longer, Song(93004, revision=2, unity=True))):
            with self.subTest(before=before.__name__, after=after.__name__):
                with converter(before):
                    install(self.root, self.pack(first))
                with converter(after):
                    result = install(self.root, self.pack(version, name="update.sifasmv", predecessors=[first]))
                self.assertEqual("ios" in result["platforms"], after is longer)
                # What the first version left for iOS stays in use where the second one has the same file.
                self.assert_plays_on(version, *result["platforms"],
                                     files=None if after is longer else self.ios_files(version, ("effect", "suit")))
                self.remove(93004)
                self.assert_gone()

    def test_songs_that_share_a_stage_can_have_ios_files_or_not(self):
        first, second = Song(93004, unity=True), Song(93005, stage_of=93004, unity=True)
        for before, after, upgrade in ((refused, longer, False), (refused, longer, True), (longer, refused, False),
                                       (longer, longer, False)):
            for order in ((93004, 93005), (93005, 93004)):
                with self.subTest(before=before.__name__, after=after.__name__, upgrade=upgrade, order=order):
                    with converter(before):
                        install(self.root, self.pack(first))
                    with converter(after):
                        install(self.root, self.pack(second))
                    stage = first.packs["stage"] + "_i"
                    self.assertEqual({row[1] for row in rows(self.root, "asset_i_en.db", "stage", "asset_path=?",
                                                             (first.stage_model,))}, {stage})
                    if upgrade:
                        self.assertEqual(install(self.root, self.pack(first))["platforms"], ("android", "ios"))
                        self.assert_plays_on(first, "android", "ios")
                    self.remove(order[0])
                    self.assertTrue((self.root / "static" / stage).is_file())
                    self.remove(order[1])
                    self.assert_gone()

    def test_an_install_that_stops_before_its_commit_is_finished_or_removed(self):
        song = Song(93004, unity=True)
        apply = mv_song_pack.apply_delta

        def stop(root, delta, *, dry_run=False, **scope):
            if not dry_run:
                raise KeyboardInterrupt
            return apply(root, delta, dry_run=True, **scope)

        for installed in (False, True):
            for again in (False, True):
                with self.subTest(installed=installed, again=again):
                    if installed:
                        with converter(refused):
                            install(self.root, self.pack(song))
                    with patch.object(mv_song_pack, "apply_delta", stop), self.assertRaises(KeyboardInterrupt):
                        install(self.root, self.pack(song))
                    self.assertTrue((self.root / "static" / (song.packs["stage"] + "_i")).is_file())
                    if again:
                        self.assertEqual(install(self.root, self.pack(song))["filesAdded"], 0)
                        self.assert_plays_on(song, "android", "ios")
                    self.remove(93004)
                    self.assert_gone()

    def test_ios_files_go_with_a_song_whose_install_record_is_lost(self):
        song = Song(93004, suit=True, unity=True)
        for directory in ((), (self.base / "packs",)):
            with self.subTest(directory=directory):
                install(self.root, self.pack(song))
                with closing(sqlite3.connect(self.root / GL / "masterdata.db")) as db, db:
                    db.execute(f"DROP TABLE {ledger.INSTALLS}")
                review, _ = self.remove(93004, directory)
                self.assertEqual(review["summary"]["source"], "pack" if directory else "derived")
                for language in LANGUAGES:
                    self.assertEqual(rows(self.root, f"asset_i_{language}.db", "m_asset_pack", "pack_name LIKE 'mvstudio%'"), [])
                self.assertEqual(self.game_files(), [])

    def test_a_row_another_tool_changed_still_stops_the_install(self):
        song = Song(93004, unity=True)
        with converter(refused):
            install(self.root, self.pack(song))
        for sql, values in (("UPDATE stage SET pack_name='ddd444' WHERE asset_path=?", (song.stage_model,)),
                            ("UPDATE m_asset_package SET version='x' WHERE package_key=?", (f"live:{song.asset}",))):
            with self.subTest(sql=sql):
                path = self.root / GL / "asset_i_ko.db"
                saved = path.read_bytes()
                with closing(sqlite3.connect(path)) as db, db:
                    db.execute(sql, values)
                before = dump(self.root)
                with self.assertRaisesRegex(ValueError, "Conflicting installed row"):
                    install(self.root, self.pack(song))
                self.assertEqual(dump(self.root), before)
                path.write_bytes(saved)


if __name__ == "__main__":
    unittest.main()
