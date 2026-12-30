"""Atomic parent publication tests at the independently tested scene-codec boundary.

The tiny role models below are made up.  This suite injects an already
validated codec document to test real SQLite/catalogue/file ownership, fault
rollback and adapter dispatch; native role validation belongs to the shared
codec's serialized-Unity tests.
"""
from contextlib import closing
import copy
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import warnings
import zipfile

import costume_scene_installer as scene
from llas_asset_extractor import decrypt_section
from adminui.tools import installers
from adminui import serverctl
from adminui.jobs import Job
import costume_installed
import unity_platforms
from unity_bundle_fixture import model, packs


NATIVE = {"android": packs.ANDROID, "ios": packs.IOS}


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def body(name, platform, **options):
    return model(name, NATIVE[platform], **options)


class SceneInstallerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.previous = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, self.previous)
        (self.root / "config.json").write_text(json.dumps({"cdn_cache_dir": "custom-packs"}))
        self.platforms = ("android", "ios")
        self.create_databases()
        self.archive = self.root / "scene.zip"
        with zipfile.ZipFile(self.archive, "w") as archive:
            archive.writestr("elichika-scene-mod.json", "{}")
        self.document = self.document_for(self.platforms)
        self.real_codec = scene._codec()
        codec = SimpleNamespace(read_package=lambda raw, **options: copy.deepcopy(self.document),
                                is_scene_package=self.real_codec.is_scene_package)
        self.codec_patch = patch.object(scene, "_codec", return_value=codec)
        self.codec_patch.start()
        self.addCleanup(self.codec_patch.stop)

    def connect(self, relative):
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        return sqlite3.connect(path)

    def create_databases(self):
        defaults = scene._defaults()
        for relative in scene.MASTER_DBS:
            with closing(self.connect(relative)) as db:
                db.executescript("""
                  CREATE TABLE m_member(id INTEGER PRIMARY KEY);
                  INSERT INTO m_member VALUES(209),(109);
                  CREATE TABLE m_suit(id INTEGER PRIMARY KEY,member_m_id INTEGER,name TEXT,
                    thumbnail_image_asset_path TEXT,suit_release_route INTEGER,suit_release_value INTEGER,
                    model_asset_path TEXT,display_order INTEGER,untouched TEXT DEFAULT 'template');
                  CREATE TABLE m_suit_view(suit_master_id INTEGER,view_status INTEGER,model_asset_path TEXT,
                    PRIMARY KEY(suit_master_id,view_status));
                  INSERT INTO m_suit VALUES(320913,209,'k.source','thumb',2,0,'board',5,'keep-template');
                  INSERT INTO m_suit VALUES(10900001,109,'k.target','target-thumb',2,0,'target-existing',70,'keep-target');
                  INSERT INTO m_suit_view VALUES(320913,2,'bare');
                """)
                db.commit()
        for region, languages in scene.REGION_LANGUAGES.items():
            for language in languages:
                with closing(self.connect(f"assets/db/{region}/dictionary_{language}_k.db")) as db:
                    db.executescript("CREATE TABLE m_dictionary(id TEXT PRIMARY KEY,message TEXT); INSERT INTO m_dictionary VALUES('source','Original');")
                    db.commit()
                for platform, code in scene.PLATFORM_CODES.items():
                    relative = f"assets/db/{region}/asset_{code}_{language}.db"
                    with closing(self.connect(relative)) as db:
                        db.executescript("""
                          CREATE TABLE m_asset_pack(pack_name TEXT PRIMARY KEY,auto_delete INTEGER);
                          CREATE TABLE member_model(asset_path TEXT PRIMARY KEY,pack_name TEXT,head INTEGER,size INTEGER,key1 INTEGER,key2 INTEGER);
                          CREATE TABLE shader(asset_path TEXT PRIMARY KEY,pack_name TEXT,head INTEGER,size INTEGER,key1 INTEGER,key2 INTEGER);
                          CREATE TABLE texture(asset_path TEXT PRIMARY KEY,pack_name TEXT,head INTEGER,size INTEGER,key1 INTEGER,key2 INTEGER);
                          CREATE TABLE member_model_dependency(asset_path TEXT,dependency TEXT,PRIMARY KEY(asset_path,dependency));
                          CREATE TABLE m_asset_package(package_key TEXT PRIMARY KEY,version TEXT,pack_num INTEGER);
                          CREATE TABLE m_asset_package_mapping(package_key TEXT,pack_name TEXT,file_size INTEGER,metapack_name TEXT,
                            metapack_offset INTEGER,category INTEGER,PRIMARY KEY(package_key,pack_name));
                        """)
                        dependencies = list(dict.fromkeys([row[2] for row in defaults["DEPENDENCIES"][209]]))
                        for index, dependency in enumerate(dependencies + ["board", "bare"]):
                            table = "shader" if dependency.startswith("§") else "member_model"
                            pack = platform[0] + "public" + str(index)
                            db.execute("INSERT INTO m_asset_pack VALUES(?,0)", (pack,))
                            db.execute(f"INSERT INTO {table} VALUES(?,?,0,10,7,9)", (dependency, pack))
                            package = "suit:320913" if dependency == "Z$" else "main"
                            db.execute("INSERT INTO m_asset_package_mapping VALUES(?,?,10,NULL,0,3)", (package, pack))
                        db.execute("INSERT INTO member_model_dependency VALUES('board','ID')")
                        db.execute("INSERT INTO member_model_dependency VALUES('bare','Z$')")
                        db.execute("INSERT INTO m_asset_package SELECT 'main','old-main',count(*) FROM m_asset_package_mapping WHERE package_key='main'")
                        db.execute("INSERT INTO m_asset_package SELECT 'suit:320913','old-source',count(*) FROM m_asset_package_mapping WHERE package_key='suit:320913'")
                        db.commit()
        with closing(self.connect("userdata.db")) as db:
            db.executescript("""
              CREATE TABLE u_status(user_id INTEGER PRIMARY KEY,progress TEXT);
              CREATE TABLE u_suit(user_id INTEGER,suit_master_id INTEGER,is_new INTEGER,PRIMARY KEY(user_id,suit_master_id));
              CREATE TABLE u_member(user_id INTEGER,member_master_id INTEGER,suit_master_id INTEGER);
              INSERT INTO u_status VALUES(7,'keep progress');
              INSERT INTO u_suit VALUES(7,320913,0);
              INSERT INTO u_member VALUES(7,209,320913);
            """)
            db.commit()

    def document_for(self, platforms, *, thumbnail=True, source=False):
        files, roles = {}, {}
        def ref(member, raw, native=None):
            files[member] = raw
            output = {"member": member, "sha256": digest(raw), "bytes": len(raw)}
            if native:
                output["target_platform"] = native
            return output
        for platform in platforms:
            roles[platform] = {role: ref(platform + "/" + role + ".unity",
                body(role, platform), NATIVE[platform]) for role in scene.ROLES}
        image = ref("thumbnail.png", b"prevalidated image") if thumbnail else None
        manifest = {"character_id": 209, "display_name": "리나 · XYZ test", "platforms": roles,
                    "thumbnail": image, "dependencies": {}, "source_suit_id": 320913 if source else None}
        if source:
            provenance = {}
            for region, languages in scene.REGION_LANGUAGES.items():
                provenance[region] = {}
                for platform in platforms:
                    relative = f"assets/db/{region}/asset_{scene.PLATFORM_CODES[platform]}_{languages[0]}.db"
                    with closing(self.connect(relative)) as db:
                        provenance[region][platform] = {variant: scene._descriptor(db, path)[1]
                            for variant, path in (("primary", "board"), ("unmasked", "bare"))}
            manifest["source_provenance"] = provenance
        return {"manifest": manifest, "files": files}

    def shared_document(self, *, target=209, default="primary", source=True):
        document = self.document_for(self.platforms, thumbnail=False, source=source)
        manifest = document["manifest"]
        manifest.update(version=2, requires=["rina-shared-board-v2"],
                        target_member_id=target, default_variant=default)
        for refs in manifest["platforms"].values():
            unused = refs["mv_board"]["member"]
            refs["mv_board"] = copy.deepcopy(refs["navi_board"])
            del document["files"][unused]
        return document

    def graph_document(self):
        document = self.shared_document(target=109, default="unmasked")
        graph = {}
        shader = next(value for _, _, value in scene._defaults()["DEPENDENCIES"][209] if value.startswith("§"))
        for platform, roles in document["manifest"]["platforms"].items():
            def resource(name, raw):
                member = platform + "/" + name + ".unity"
                document["files"][member] = raw
                return {"member": member, "sha256": digest(raw), "bytes": len(raw),
                        "target_platform": NATIVE[platform]}
            original_face = resource("original-face", body("original-face", platform))
            document["manifest"]["dependencies"][platform] = {"facedynamic": original_face}
            graph[platform] = {"role_bindings": {"navi_board": "board", "mv_board": "board", "mv_unmasked": "bare"},
                "nodes": {"board": {"resource": roles["mv_board"], "model_dependencies": ["face"], "shared_shader_dependencies": []},
                          "bare": {"resource": roles["mv_unmasked"], "model_dependencies": ["face"], "shared_shader_dependencies": []},
                          "face": {"resource": resource("private-face", body("private-face", platform)),
                                   "model_dependencies": ["animation"], "shared_shader_dependencies": []},
                          "animation": {"resource": resource("private-animation", body("private-animation", platform)),
                                        "model_dependencies": [], "shared_shader_dependencies": [shader]}}}
        document["manifest"]["execution_model_graph"] = graph
        return document

    def test_graph_sql_publication_keeps_private_face_animation_and_authoring_face_separate(self):
        self.document = self.graph_document()
        # Native identity rebasing is exercised by the generated-bundle interop
        # suite. Here the validated identity boundary isolates real SQL/rollback.
        with patch.object(scene, "_rebase_execution_graph", side_effect=lambda decoded, _: decoded):
            result = self.install()
        self.assertEqual(len(list((self.root / "custom-packs").iterdir())), 8)
        for region, languages in scene.REGION_LANGUAGES.items():
            for platform, code in scene.PLATFORM_CODES.items():
                paths = result["graph_model_paths"][region][platform]
                self.assertEqual(set(paths), {"board", "bare", "face", "animation"})
                for language in languages:
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (paths["bare"],)).fetchall(), [(paths["face"],)])
                        self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (paths["face"],)).fetchall(), [(paths["animation"],)])
                        self.assertEqual(db.execute("SELECT count(*) FROM member_model WHERE asset_path LIKE 'scene%'").fetchone()[0], 4)
        receipt = json.loads(Path(result["receipt_path"]).read_text())
        self.assertEqual(receipt["source"]["manifest"]["dependencies"], self.document["manifest"]["dependencies"])
        self.assertEqual(scene.installed_scene_source(result["suit_id"])["graph_model_paths"], result["graph_model_paths"])

    def test_graph_invalid_closure_and_shader_kind_are_refused_without_publication(self):
        changes = (
            lambda g: g["nodes"]["animation"]["model_dependencies"].append("bare"),
            lambda g: g["nodes"]["face"]["model_dependencies"].append("missing"),
            lambda g: g["role_bindings"].update(mv_board="bare"),
            lambda g: g["nodes"]["animation"].update(shared_shader_dependencies=["ID"]),
            lambda g: g["nodes"]["animation"].update(shared_shader_dependencies=["bad\u0085shader"]),
        )
        for change in changes:
            self.document = self.graph_document()
            change(self.document["manifest"]["execution_model_graph"]["android"])
            before = self.snapshots()
            with patch.object(scene, "_rebase_execution_graph", side_effect=lambda decoded, _: decoded):
                with self.subTest(change=change), self.assertRaises(ValueError):
                    self.install()
            self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / "custom-packs").exists())

    def test_plain_v2_reuses_verified_original_face_with_recursive_model_closure(self):
        self.document = self.shared_document(target=109, default="unmasked")
        for platform in self.platforms:
            raw = body("original-face", platform)
            member = platform + "/authoring-face.unity"
            self.document["files"][member] = raw
            self.document["manifest"]["dependencies"][platform] = {"facedynamic": {
                "member": member, "sha256": digest(raw), "bytes": len(raw),
                "target_platform": NATIVE[platform]}}
        for region, languages in scene.REGION_LANGUAGES.items():
            for language in languages:
                for platform, code in scene.PLATFORM_CODES.items():
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        pack = platform[0] + "sourceanimation"
                        db.execute("INSERT INTO m_asset_pack VALUES(?,0)", (pack,))
                        db.execute("INSERT INTO member_model VALUES('source-animation',?,0,10,7,9)", (pack,))
                        db.execute("INSERT INTO member_model_dependency VALUES('Z$','source-animation')")
                        db.execute("INSERT INTO m_asset_package_mapping VALUES('suit:320913',?,10,NULL,0,3)", (pack,))
                        db.commit()
        def verified(_db, raw, **_kwargs):
            return {"asset_path": "Z$", "sha256": digest(raw), "native_cabs": ["CAB-original-face"]}
        with patch("costume_scene_sources.face_preflight", side_effect=verified) as preflight:
            result = self.install()
        self.assertEqual(preflight.call_count, 8)
        self.assertEqual(len(list((self.root / "custom-packs").iterdir())), 4)
        for region, languages in scene.REGION_LANGUAGES.items():
            for language in languages:
                for platform, code in scene.PLATFORM_CODES.items():
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (result["model_paths"]["mv_unmasked"],)).fetchall(), [("Z$",)])
                        mapped = {row[0] for row in db.execute("SELECT pack_name FROM m_asset_package_mapping WHERE package_key=?", ("suit:" + str(result["suit_id"]),))}
                        self.assertIn(platform[0] + "sourceanimation", mapped)
        self.assertEqual(len(json.loads(Path(result["receipt_path"]).read_text())["source"]["authoring_face_reuse"]), 8)

    def test_v2_shared_board_is_registered_once_and_reopens_its_canonical_archive(self):
        self.document = self.shared_document()
        result = self.install()
        sid, paths = result["suit_id"], result["model_paths"]
        self.assertEqual(paths["navi_board"], paths["mv_board"])
        self.assertNotEqual(paths["mv_board"], paths["mv_unmasked"])
        self.assertEqual(len(list((self.root / "custom-packs").iterdir())), 4)
        for platform, code in scene.PLATFORM_CODES.items():
            for region, languages in scene.REGION_LANGUAGES.items():
                for language in languages:
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        models = db.execute("SELECT asset_path,pack_name FROM member_model WHERE asset_path LIKE 'scene%'").fetchall()
                        self.assertEqual(len(models), 2)
                        self.assertEqual(len({row[1] for row in models}), 2)
                        self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (paths["mv_board"],)).fetchall(), [("ID",)])
        source = scene.installed_scene_source(sid)
        self.assertEqual(source["manifest_version"], 2)
        self.assertEqual(source["target_member_id"], 209)
        self.assertEqual(source["default_variant"], "primary")
        self.assertEqual(source["runtime_model_paths"], paths)
        self.assertEqual(source["canonical_model_paths"]["gl"], {"primary": paths["mv_board"], "unmasked": paths["mv_unmasked"]})
        receipt = json.loads(Path(result["receipt_path"]).read_text())
        self.assertEqual(len(receipt["owned_files"]), 5)  # two OS × two physical roles + archive

    def test_v1_equal_bytes_keep_three_distinct_physical_role_identities(self):
        for platform, refs in self.document["manifest"]["platforms"].items():
            for ref in refs.values():
                raw = body("equal", platform)
                self.document["files"][ref["member"]] = raw
                ref.update(sha256=digest(raw), bytes=len(raw))
        result = self.install()
        self.assertEqual(len(set(result["model_paths"].values())), 3)
        # Six model packs plus the independently owned thumbnail.
        self.assertEqual(len(list((self.root / "custom-packs").iterdir())), 7)

    def test_v2_shared_board_unions_and_deduplicates_both_source_dependency_routes(self):
        for relative in scene.MASTER_DBS:
            with closing(self.connect(relative)) as db:
                db.execute("INSERT INTO m_suit_view VALUES(320913,1,'board-mv')")
                db.commit()
        for region, languages in scene.REGION_LANGUAGES.items():
            for language in languages:
                for platform, code in scene.PLATFORM_CODES.items():
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        pack = platform[0] + "alternateboard"
                        db.execute("INSERT INTO m_asset_pack VALUES(?,0)", (pack,))
                        db.execute("INSERT INTO member_model VALUES('board-mv',?,0,10,7,9)", (pack,))
                        db.execute("INSERT INTO member_model_dependency VALUES('board-mv','ID'),('board-mv','Z$')")
                        db.execute("INSERT INTO m_asset_package_mapping VALUES('main',?,10,NULL,0,3)", (pack,))
                        db.commit()
        self.document = self.shared_document()
        for region, languages in scene.REGION_LANGUAGES.items():
            for platform, code in scene.PLATFORM_CODES.items():
                with closing(self.connect(f"assets/db/{region}/asset_{code}_{languages[0]}.db")) as db:
                    self.document["manifest"]["source_provenance"][region][platform]["primary"] = scene._descriptor(db, "board-mv")[1]
        result = self.install()
        for region, languages in scene.REGION_LANGUAGES.items():
            for language in languages:
                for code in scene.PLATFORM_CODES.values():
                    with closing(self.connect(f"assets/db/{region}/asset_{code}_{language}.db")) as db:
                        self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=? ORDER BY dependency", (result["model_paths"]["mv_board"],)).fetchall(), [("ID",), ("Z$",)])

    def test_v2_target_owner_display_order_thumbnail_and_grant_keep_rina_donor(self):
        self.document = self.shared_document(target=109)
        before = self.snapshots()
        result = self.install()
        for relative in scene.MASTER_DBS:
            with closing(self.connect(relative)) as db:
                self.assertEqual(db.execute("SELECT member_m_id,display_order,thumbnail_image_asset_path,untouched FROM m_suit WHERE id=?", (result["suit_id"],)).fetchone(),
                                 (109, 71, scene._defaults()["DEFAULT_THUMBNAILS"][209], "keep-template"))
                self.assertEqual(db.execute("SELECT member_m_id FROM m_suit WHERE id=320913").fetchone(), (209,))
        with closing(self.connect("userdata.db")) as db:
            self.assertEqual(db.execute("SELECT suit_master_id FROM u_member").fetchone(), (320913,))
            self.assertEqual(db.execute("SELECT user_id FROM u_suit WHERE suit_master_id=?", (result["suit_id"],)).fetchall(), [(7,)])
        receipt = json.loads(Path(result["receipt_path"]).read_text())
        self.assertEqual(receipt["source"]["manifest"]["character_id"], 209)
        self.assertEqual(receipt["source"]["manifest"]["source_suit_id"], 320913)
        self.assertEqual(receipt["source"]["target_member_id"], 109)
        self.assertNotEqual(before, self.snapshots())

    def test_v2_bare_default_keeps_unselected_board_authority_and_both_physical_roles(self):
        self.document = self.shared_document(target=109, default="unmasked")
        result = self.install()
        sid, runtime = result["suit_id"], result["model_paths"]
        self.assertEqual(len(set(runtime.values())), 1)
        physical = result["canonical_model_paths"]["gl"]
        self.assertNotEqual(physical["primary"], physical["unmasked"])
        self.assertEqual(runtime["navi_board"], physical["unmasked"])
        for relative in scene.MASTER_DBS:
            with closing(self.connect(relative)) as db:
                self.assertEqual(db.execute("SELECT member_m_id,model_asset_path FROM m_suit WHERE id=?", (sid,)).fetchone(), (109, physical["unmasked"]))
                self.assertEqual(db.execute("SELECT model_asset_path FROM m_suit_view WHERE suit_master_id=? ORDER BY view_status", (sid,)).fetchall(), [(physical["unmasked"],), (physical["unmasked"],)])
        source = scene.installed_scene_source(sid)
        self.assertEqual(source["default_variant"], "unmasked")
        self.assertEqual(source["canonical_model_paths"], result["canonical_model_paths"])
        self.assertEqual(len(list((self.root / "custom-packs").iterdir())), 4)

    def test_v2_target_must_exist_in_both_regional_masters(self):
        self.document = self.shared_document(target=109)
        with closing(self.connect(scene.MASTER_DBS[1])) as db:
            db.execute("DELETE FROM m_member WHERE id=109")
            db.commit()
        before = self.snapshots()
        with self.assertRaisesRegex(ValueError, "target character"):
            self.install()
        self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / ".costume-management").exists())

    def test_malformed_v2_routing_is_refused_without_publication(self):
        for change in (lambda m: m.update(target_member_id=True), lambda m: m.update(target_member_id=0),
                       lambda m: m.update(target_member_id=2**31), lambda m: m.pop("target_member_id"),
                       lambda m: m.pop("default_variant"), lambda m: m.update(default_variant="unmasked"),
                       lambda m: m.update(requires=["rina-scene-routing-v1"]),
                       lambda m: m["platforms"]["android"]["mv_board"].update(member="another.unity")):
            self.document = self.shared_document()
            change(self.document["manifest"])
            before = self.snapshots()
            with self.subTest(manifest=self.document["manifest"]), self.assertRaises(ValueError):
                self.install()
            self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / "custom-packs").exists())

    def test_v2_shared_publication_fault_rolls_back_all_deduplicated_outputs(self):
        self.document = self.shared_document(target=109, default="unmasked")
        self.test_mid_database_publication_fault_restores_every_db_and_owned_file()

    def snapshots(self):
        return {str(path.relative_to(self.root)): path.read_bytes() for path in self.root.rglob("*.db")}

    def install(self):
        return scene.install_package(self.archive, digest(self.archive.read_bytes()), do_backup=False, log=lambda _: None)

    def test_complete_six_roles_grants_and_durable_reopen_preserve_existing_data(self):
        before = self.snapshots()
        result = self.install()
        sid, paths = result["suit_id"], result["model_paths"]
        self.assertEqual(len(set(paths.values())), 3)
        for relative in scene.MASTER_DBS:
            with closing(self.connect(relative)) as db:
                self.assertEqual(db.execute("SELECT member_m_id,model_asset_path,untouched FROM m_suit WHERE id=?", (sid,)).fetchone(),
                                 (209, paths["navi_board"], "keep-template"))
                self.assertEqual(db.execute("SELECT view_status,model_asset_path FROM m_suit_view WHERE suit_master_id=? ORDER BY 1", (sid,)).fetchall(),
                                 [(1, paths["mv_board"]), (2, paths["mv_unmasked"])])
                self.assertEqual(db.execute("SELECT model_asset_path FROM m_suit WHERE id=320913").fetchone(), ("board",))
        for platform, role_refs in self.document["manifest"]["platforms"].items():
            for region, languages in scene.REGION_LANGUAGES.items():
                for language in languages:
                    relative = f"assets/db/{region}/asset_{scene.PLATFORM_CODES[platform]}_{language}.db"
                    with closing(self.connect(relative)) as db:
                        mappings = db.execute("SELECT pack_name FROM m_asset_package_mapping WHERE package_key=?", (f"suit:{sid}",)).fetchall()
                        self.assertEqual(db.execute("SELECT pack_num FROM m_asset_package WHERE package_key=?", (f"suit:{sid}",)).fetchone()[0], len(mappings))
                        for role, ref in role_refs.items():
                            pack, size = db.execute("SELECT pack_name,size FROM member_model WHERE asset_path=?", (paths[role],)).fetchone()
                            clear = bytearray((self.root / "custom-packs" / pack).read_bytes())
                            decrypt_section(clear, 12345, 0, 0)
                            self.assertEqual(clear, self.document["files"][ref["member"]])
                            self.assertEqual(size, len(clear))
                            self.assertEqual(pack[:8], f"{__import__('zlib').crc32(clear)&0xffffffff:08x}")
                        main_count = db.execute("SELECT count(*) FROM m_asset_package_mapping WHERE package_key='main'").fetchone()[0]
                        self.assertEqual(db.execute("SELECT pack_num FROM m_asset_package WHERE package_key='main'").fetchone()[0], main_count)
        with closing(self.connect("userdata.db")) as db:
            self.assertEqual(db.execute("SELECT progress FROM u_status WHERE user_id=7").fetchone(), ("keep progress",))
            self.assertEqual(db.execute("SELECT suit_master_id FROM u_member").fetchone(), (320913,))
            self.assertEqual(db.execute("SELECT count(*) FROM u_suit WHERE suit_master_id=?", (sid,)).fetchone(), (1,))
        source = scene.installed_scene_source(sid)
        self.assertEqual(Path(source["archive_path"]).read_bytes(), self.archive.read_bytes())
        self.assertEqual(source["runtime_model_paths"], paths)
        receipt = json.loads(Path(result["receipt_path"]).read_text())
        self.assertEqual(receipt["state"], "committed")
        self.assertFalse(any(row["db"] == "userdata.db" for row in receipt["owned_rows"]))
        self.assertGreater(len(before), 10)

    def served(self, result):
        """{catalog: {model: (game its file is made for, what it uses)}} of an installed costume."""
        found = {}
        for region, languages in scene.REGION_LANGUAGES.items():
            for relative in [f"assets/db/{region}/asset_{code}_{language}.db" for language in languages for code in "ai"]:
                found[relative] = {}
                with closing(self.connect(relative)) as db:
                    for path in set(result["model_paths"].values()):
                        for pack, in db.execute("SELECT pack_name FROM member_model WHERE asset_path=?", (path,)):
                            links = [linked for linked, in db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (path,))]
                            found[relative][path] = unity_platforms.platform_of(self.root / "custom-packs" / pack), sorted(links)
                            for used, in [(pack,), *db.execute("SELECT pack_name FROM member_model WHERE asset_path IN (%s)" % ",".join("?" * len(links)), links)]:
                                self.assertTrue(db.execute("SELECT 1 FROM m_asset_package_mapping WHERE package_key IN ('main',?) AND pack_name=?",
                                                           (f"suit:{result['suit_id']}", used)).fetchone(), used)
        return found

    def assert_both(self, result):
        found = self.served(result)
        for relative, models in found.items():
            self.assertEqual(set(models), set(result["model_paths"].values()))
            self.assertEqual({game for game, _ in models.values()}, {"ios" if "/asset_i_" in relative else "android"})
            self.assertEqual({path: links for path, (_, links) in models.items()},
                             {path: links for path, (_, links) in found["assets/db/gl/asset_a_en.db"].items()})

    def test_a_package_for_one_game_is_installed_for_both(self):
        for platform in self.platforms:
            for shared in (False, True):
                with self.subTest(platform=platform, shared=shared):
                    self.document = self.shared_document() if shared else self.document_for(self.platforms, source=True)
                    self.only(platform)
                    self.archive.write_bytes(self.archive.read_bytes() + b"another ZIP")
                    result = self.install()
                    self.assertEqual([note["kind"] for note in result["notes"]], ["finished", "made"])
                    self.assert_both(result)
                    source = scene.installed_scene_source(result["suit_id"])
                    self.assertEqual(Path(source["archive_path"]).read_bytes(), self.archive.read_bytes())
                    self.assertEqual([needed.suit.id for needed in costume_installed.gaps(again=True)], [])

    def only(self, platform):
        """The document as somebody makes it who has one game."""
        manifest = self.document["manifest"]
        for refs in manifest["platforms"].pop(unity_platforms.other(platform)).values():
            self.document["files"].pop(refs["member"], None)
        for region in (manifest.get("source_provenance") or {}).values():
            del region[unity_platforms.other(platform)]

    def test_what_cannot_be_made_is_said_and_left_out(self):
        for change, said in (("shader", "iOS 게임에서만 쓸 수 있습니다."), ("catalog", "지금은 iOS 게임에서만 쓸 수 있습니다. 이 서버에 Android 게임의 데이터가 일부 없습니다.")):
            self.document = self.document_for(("ios",))
            self.archive.write_bytes(self.archive.read_bytes() + change.encode())
            before = self.snapshots()
            if change == "catalog":
                with closing(self.connect("assets/db/jp/asset_a_ja.db")) as db:
                    db.execute("DELETE FROM member_model WHERE asset_path='Z$'")
                    db.commit()
                before = self.snapshots()
                failing = patch.object(scene, "_sync_directory")
            else:
                failing = patch("costume_prepare._with_original", side_effect=lambda data, target, _: (data, []) if target == "ios" else self.refuse())
            job = SimpleNamespace(log=lambda _: None, progress=lambda *_: None, should_stop=lambda: False, lang="ko")
            with failing, patch.object(installers, "_locate", return_value=str(self.archive)):
                result = installers.run_costume(job, {"addon": ["scene.zip"], "backup": False, "stop_server": False})
            self.assertTrue(result.startswith("파일 1/1개 설치 완료 — 서버를 다시 시작한 뒤 게임을 다시 실행하면 적용됩니다.\n" + said), result)
            for relative, raw in self.snapshots().items():
                self.assertEqual(raw == before[relative], "/asset_a_" in relative, relative)

    def test_a_model_its_own_game_cannot_read_stays_as_it_is_and_is_named(self):
        self.document = self.document_for(("android",), thumbnail=False)
        problem = unity_platforms.CannotFit("format_both", name="body", format="BC6H", A="ios", B="android")
        with patch("costume_prepare._with_original", side_effect=problem):
            result = self.install()
        self.assertEqual({note["kind"] for note in result["notes"]}, {"format_both"})
        self.assertEqual(result["platforms"], ["android"])

    @staticmethod
    def refuse():
        raise unity_platforms.CannotFit("shader", name="Eye", A="ios", B="android")

    def test_an_installed_costume_for_one_game_gets_the_other_version(self):
        """From before both versions were made. The same ZIP adds it, and so does the tool for installed costumes."""
        for again in (True, False):
            self.document = self.shared_document(target=109, default="unmasked")
            self.only("android")
            self.archive.write_bytes(self.archive.read_bytes() + bytes([again]))
            with patch.object(costume_installed, "again", return_value=None), patch.object(
                    scene, "for_both_games", side_effect=lambda decoded, *_: {**decoded, "notes": []}):
                old = self.install()
            self.assertEqual({game for models in self.served(old).values() for game, _ in models.values()}, {"android"})
            needed, = costume_installed.gaps(again=True)
            self.assertEqual(needed.games(), {"ios"})
            if again:
                result = self.install()
                self.assertEqual((result["installed"], result["suit_id"]), (True, old["suit_id"]))
                self.assertEqual([(note["kind"], note.get("B")) for note in result["notes"]], [("added", "ios")])
            else:
                from adminui.tools import costume_games
                job = SimpleNamespace(log=lambda _: None, progress=lambda *_: None, should_stop=lambda: False, lang="en")
                self.assertIn("Works in both", costume_games.run(job, {"backup": False, "stop_server": False}))
            self.assert_both({**old, "model_paths": old["canonical_model_paths"]["gl"]})  # the board is not in the list of costumes
            self.assertEqual(costume_installed.gaps(again=True), [])
            self.assertEqual(scene.installed_scene_source(old["suit_id"])["default_variant"], "unmasked")

    def test_two_different_models_are_named_and_one_can_be_made_from_the_other(self):
        self.document = self.shared_document(source=False)
        refs = self.document["manifest"]["platforms"]["ios"]
        raw = body("navi_board", "ios", textures=b"another picture." * 4)
        self.document["files"][refs["navi_board"]["member"]] = raw
        for role in ("navi_board", "mv_board"):
            refs[role].update(sha256=digest(raw), bytes=len(raw))
        job = SimpleNamespace(log=lambda _: None, progress=lambda *_: None, should_stop=lambda: False, lang="en")
        def models():
            """{game: the pictures of its board model}"""
            suit = job.scene_install_result["suit_id"]
            found = {}
            for code, platform in zip("ai", self.platforms):
                with closing(self.connect(f"assets/db/gl/asset_{code}_en.db")) as db, closing(self.connect(scene.MASTER_DBS[0])) as master:
                    path, = master.execute("SELECT model_asset_path FROM m_suit WHERE id=?", (suit,)).fetchone()
                    pack, = db.execute("SELECT pack_name FROM member_model WHERE asset_path=?", (path,)).fetchone()
                clear = bytearray((self.root / "custom-packs" / pack).read_bytes())
                decrypt_section(clear, 12345, 0, 0)
                self.assertEqual(unity_platforms.platform_of(bytes(clear)), platform)
                found[platform] = "changed" if unity_platforms.compare(bytes(clear), body("navi_board", "android")) else "plain"
            return found
        params = {"addon": ["scene.zip"], "backup": False, "stop_server": False}
        with patch.object(installers, "_locate", return_value=str(self.archive)):
            result = installers.run_costume(job, params)
            self.assertIn("The Android and the iOS model in this ZIP are different: body_rim.", result)
            offers = [offer["params"] for offer in job.offers]
            self.assertEqual(offers, [{"addon": ["scene.zip"], "make_from": platform} for platform in self.platforms])
            self.assertEqual(models(), {"android": "plain", "ios": "changed"})
            suit = job.scene_install_result["suit_id"]
            for offer, wanted, said in zip(offers, ("plain", "changed"), ("The iOS version was made again from the Android model.",
                                                                         "The Android version was made again from the iOS model.")):
                self.assertIn(said, installers.run_costume(job, params | offer))
                self.assertEqual(models(), {"android": wanted, "ios": wanted})
                self.assertEqual(job.scene_install_result["suit_id"], suit)
                self.assertEqual([needed.suit.id for needed in costume_installed.gaps(again=True)], [])
                scene.installed_scene_source(suit)
                result = installers.run_costume(job, params)  # and the same ZIP once more
                self.assertIn("already installed for both games", result)
                self.assertIn(f"was made from the {unity_platforms.GAMES[offer['make_from']]} model of this ZIP.", result)
                self.assertEqual([other["params"]["make_from"] for other in job.offers], [unity_platforms.other(offer["make_from"])])
                self.assertEqual(models(), {"android": wanted, "ios": wanted})
            for path in (self.root / "custom-packs").iterdir():
                path.unlink()
            self.assertIn("were put back", installers.run_costume(job, params))
            self.assertEqual(models(), {"android": "changed", "ios": "changed"})
            self.archive.write_bytes(self.archive.read_bytes() + b"another ZIP")
            installers.run_costume(job, params | offers[0])
            self.assertEqual(models(), {"android": "plain", "ios": "plain"})
            self.assertNotEqual(job.scene_install_result["suit_id"], suit)

    def test_trusted_source_dependencies_and_fingerprint_mismatch(self):
        self.document = self.document_for(self.platforms, source=True)
        self.document["manifest"]["source_provenance"]["gl"]["android"]["primary"]["size"] += 1
        before = self.snapshots()
        with self.assertRaisesRegex(ValueError, "fingerprint"):
            self.install()
        self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / ".costume-management").exists())
        self.document = self.document_for(self.platforms, source=True)
        result = self.install()
        with closing(self.connect("assets/db/gl/asset_a_en.db")) as db:
            self.assertEqual(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path=?", (result["model_paths"]["mv_board"],)).fetchall(), [("ID",)])

    def test_missing_dependency_refuses_all_publication(self):
        with closing(self.connect("assets/db/jp/asset_i_ja.db")) as db:
            db.execute("DELETE FROM member_model WHERE asset_path='Z$'")
            db.commit()
        before = self.snapshots()
        with self.assertRaisesRegex(ValueError, "dependency"):
            self.install()
        self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / "custom-packs").exists())

    def test_source_hash_is_checked_before_codec_or_mutation(self):
        with patch.object(scene, "_codec") as codec:
            with self.assertRaisesRegex(ValueError, "changed before"):
                scene.install_package(self.archive, "0" * 64, do_backup=False)
        codec.assert_not_called()

    def test_new_suit_identity_never_reuses_a_historical_receipt_id(self):
        with closing(self.connect(scene.MASTER_DBS[0])) as db, \
                patch.object(scene.secrets, "randbelow", side_effect=[123, 124]):
            self.assertEqual(scene._fresh_suit([db], {100000123}), 100000124)

    def test_exact_repeat_does_nothing_but_different_package_can_reuse_thumbnail_bytes(self):
        first = self.install()
        before = self.snapshots()
        again = self.install()
        self.assertEqual((again["installed"], again["suit_id"], [note["kind"] for note in again["notes"]]), (False, first["suit_id"], ["installed"]))
        os.chdir(self.previous)  # only the folder of the server can tell whether the costume still works
        with self.assertRaisesRegex(ValueError, "already installed"):
            scene.install_package(self.archive, root=self.root, do_backup=False, log=lambda _: None)
        os.chdir(self.root)
        self.assertEqual(before, self.snapshots())
        with zipfile.ZipFile(self.archive, "a") as archive:
            archive.writestr("new-package-marker", "different completed package")
        # Both new packages intentionally use identical thumbnail bytes; pack
        # names must still be private, without replacing the first thumbnail.
        second = self.install()
        self.assertTrue(second["installed"])
        self.assertEqual(len(list((self.root / ".costume-management/receipts").glob("*.json"))), 2)

    def test_too_little_space_is_said_before_anything_is_written(self):
        """All databases are copied first. The disk was full in the middle of that, with the words of SQLite."""
        before, usage = self.snapshots(), type("Usage", (), {"free": 70 << 20})
        size = sum(path.stat().st_size for path in self.root.rglob("*.db"))
        job = SimpleNamespace(log=lambda _: None, progress=lambda *_: None, should_stop=lambda: False, lang="ko")
        with patch.object(installers, "_locate", return_value=str(self.archive)), patch.object(scene, "SPARE_BYTES", (80 << 20) - size), \
                patch.object(scene.shutil, "disk_usage", return_value=usage), \
                patch.object(scene, "_stage_databases", side_effect=AssertionError("The space was not checked")), \
                self.assertRaisesRegex(ValueError, "^scene.zip: .*80 ?MB.* 70 ?MB"):
            installers.run_costume(job, {"addon": ["scene.zip"], "backup": False, "stop_server": False})
        self.assertEqual(self.snapshots(), before)
        self.assertFalse((self.root / "custom-packs").exists())

    def test_missing_space_is_added_up_for_the_whole_costume(self):
        self.document = self.document_for(("android",))
        with patch("costume_prepare.Session.space", return_value=0), patch.object(unity_platforms, "_megabytes", side_effect=lambda size: f"{size} B"):
            notes = [note for note in self.install()["notes"] if note["kind"] == "space"]
        size = sum(len(raw) for name, raw in self.document["files"].items() if raw.startswith(b"UnityFS"))
        self.assertEqual([note["size"] for note in notes], [f"{size} B"])

    def test_a_package_inside_another_zip(self):
        """It was refused there, because it has no text with costume_file."""
        outer = self.root / "outer.zip"
        with zipfile.ZipFile(outer, "w") as archive:
            archive.writestr("scene.zip", self.archive.read_bytes())
        job = SimpleNamespace(log=lambda _: None, progress=lambda *_: None, should_stop=lambda: False, lang="en")
        with patch.dict(os.environ, {"SUKUSTA_DIR": str(self.root / "library")}), patch.object(installers, "_locate", return_value=str(outer)):
            result = installers.run_costume(job, {"addon": ["outer.zip"], "backup": False, "stop_server": False})
            self.assertIn("installed 1/1", result)
            self.assertIn("Works in both the Android and the iOS game.", result)
            self.assertIn("already installed for both games", installers.run_costume(job, {"addon": ["outer.zip"], "backup": False, "stop_server": False}))

    def test_lost_files_come_back_with_the_same_package(self):
        """Clear Pack Cache of earlier versions deleted them. The databases and the record stay as they are."""
        documents = {"shared": self.shared_document, "version 1": lambda: self.document_for(("android",))}
        for label, document in documents.items():
            for archive_too in (False, True):
                with self.subTest(label, archive_too=archive_too):
                    self.document = document()
                    self.archive.write_bytes(self.archive.read_bytes() + label.encode() + bytes([archive_too]))
                    first = self.install()
                    folders = [self.root / "custom-packs"] + [self.root / ".costume-management/sources"] * archive_too
                    kept = {path: path.read_bytes() for folder in folders for path in folder.iterdir()}
                    before = self.snapshots()
                    for path in kept:
                        path.unlink()
                    again = self.install()
                    self.assertEqual((again["installed"], again["suit_id"]), (True, first["suit_id"]))
                    self.assertEqual([note["kind"] for note in again["notes"]], ["restored"])
                    mine = {Path(item["path"]) for item in json.loads(Path(first["receipt_path"]).read_text())["owned_files"]}
                    self.assertEqual({path: path.read_bytes() for folder in folders for path in folder.iterdir()},
                                     {path: data for path, data in kept.items() if path in mine})
                    self.assertEqual(self.snapshots(), before)
                    scene.installed_scene_source(first["suit_id"])
                    self.assertEqual([note["kind"] for note in self.install()["notes"]], ["installed"])
                    for path, data in kept.items():
                        path.write_bytes(data)

    def test_a_costume_that_a_restored_backup_does_not_have_is_installed_anew(self):
        before = {path: path.read_bytes() for path in self.root.rglob("*.db")}
        first = self.install()
        for path, data in before.items():
            path.write_bytes(data)
        second = self.install()
        self.assertTrue(second["installed"])
        self.assertNotEqual(second["suit_id"], first["suit_id"])
        self.assertEqual([json.loads(Path(result["receipt_path"]).read_text())["state"] for result in (first, second)], ["rolled_back", "committed"])
        self.assertEqual([note["kind"] for note in self.install()["notes"]], ["installed"])

    @unittest.skipUnless(hasattr(os, "fork"), "requires a process boundary")
    def test_mac_user_reviewed_crash_recovery_is_resumable(self):
        self.crash_recovery(True)

    @unittest.skipUnless(hasattr(os, "fork"), "requires a process boundary")
    def test_mac_checks_old_receipts_by_replaying_only_on_scratch_databases(self):
        self.crash_recovery(False)

    def interrupt_database_publication(self):
        pid = os.fork()
        if not pid:
            real = os.replace
            count = []
            def crash(source, target):
                if "/new/" in str(source) and str(source).endswith(".db"):
                    count.append(target)
                    if len(count) == 3:
                        os._exit(82)
                return real(source, target)
            with patch.dict(os.environ, ELICHIKA_MAC_RECOVERY="1"), patch.object(scene.os, "replace", side_effect=crash):
                self.install()
            os._exit(1)
        self.assertEqual(os.waitpid(pid, 0)[1], 82 << 8)

    def crash_recovery(self, pinned):
        from adminui.costume_recovery import recover
        import costume_management as cm
        before = self.snapshots()
        self.interrupt_database_publication()
        if not pinned:
            path = next((self.root / cm.STATE_DIR / "receipts").glob("*.json"))
            value = json.loads(path.read_text())
            del value["source"]["database_hashes"]
            path.write_text(json.dumps(value))
        cm_stopped = patch.object(cm, "assert_server_stopped")
        cm_stopped.start()
        self.addCleanup(cm_stopped.stop)
        with self.assertRaises(cm.ManagementError):
            cm.assert_safe_to_start(self.root)
        review = recover(self.root)
        self.assertEqual(review["databases"], 3)
        with self.assertRaises(cm.ManagementError):
            recover(self.root, "stale")
        pack = next((self.root / "custom-packs").iterdir())
        data = pack.read_bytes()
        pack.write_bytes(data+b"changed")
        with self.assertRaises(cm.ManagementError):
            recover(self.root, review["token"])
        pack.write_bytes(data)
        real = os.replace
        moved = []
        def interrupt(source, target):
            if str(target).endswith(".db"):
                moved.append(target)
                if len(moved) == 2:
                    raise OSError("paused")
            return real(source, target)
        with patch.object(os, "replace", side_effect=interrupt), self.assertRaisesRegex(OSError, "paused"):
            recover(self.root, review["token"])
        next_review = recover(self.root)
        self.assertEqual(next_review["databases"], 2)
        self.assertTrue(recover(self.root, next_review["token"])["rolled_back"])
        cm.assert_safe_to_start(self.root)
        self.assertFalse(pack.exists())
        self.assertEqual(before, {name: (self.root / name).read_bytes() for name in before})
        with self.assertRaises(cm.ManagementError):
            recover(self.root, next_review["token"])

    def test_mid_database_publication_fault_restores_every_db_and_owned_file(self):
        before = self.snapshots()
        real_replace = os.replace
        calls = []
        def fault(source, target):
            if "/new/" in str(source) and str(source).endswith(".db"):
                calls.append(str(source))
                if len(calls) == 3:
                    raise OSError("injected publication failure")
            return real_replace(source, target)
        with patch.object(scene.os, "replace", side_effect=fault):
            with self.assertRaisesRegex(OSError, "injected publication"):
                self.install()
        self.assertEqual(before, self.snapshots())
        self.assertEqual(list((self.root / "custom-packs").glob("*")), [])
        self.assertEqual(list((self.root / ".costume-management/sources").glob("*")), [])
        receipts = list((self.root / ".costume-management/receipts").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        self.assertEqual(json.loads(receipts[0].read_text())["state"], "rolled_back")
        from costume_management import assert_safe_to_start
        assert_safe_to_start(self.root)

    def test_unknown_owned_file_after_failure_stays_incomplete_and_keeps_server_stopped(self):
        before = self.snapshots()
        real_replace = os.replace
        calls = []
        def fault(source, target):
            if "/new/" in str(source) and str(source).endswith(".db"):
                calls.append(str(source))
                if len(calls) == 3:
                    pack = next((self.root / "custom-packs").iterdir())
                    pack.write_bytes(pack.read_bytes() + b"unknown concurrent change")
                    raise OSError("injected publication failure")
            return real_replace(source, target)
        with patch.object(scene.os, "replace", side_effect=fault):
            with self.assertRaisesRegex(RuntimeError, "keep the server stopped"):
                self.install()
        self.assertEqual(before, self.snapshots())
        self.assertEqual(len(list((self.root / "custom-packs").glob("*"))), 1)
        receipts = list((self.root / ".costume-management/receipts").glob("*.json"))
        self.assertEqual(json.loads(receipts[0].read_text())["state"], "incomplete")
        from costume_management import assert_safe_to_start, ManagementError
        with self.assertRaisesRegex(ManagementError, "COSTUME_RECOVERY_REQUIRED"):
            assert_safe_to_start(self.root)

    def test_changed_owned_pack_refuses_canonical_reopen_instead_of_navi_fallback(self):
        result = self.install()
        pack = next((self.root / "custom-packs").iterdir())
        pack.write_bytes(pack.read_bytes() + b"changed")
        with self.assertRaisesRegex(ValueError, "changed or is missing"):
            scene.installed_scene_source(result["suit_id"])

    def test_late_ui_log_failure_cannot_roll_back_durably_committed_install(self):
        def failed_log(_):
            raise RuntimeError("closed UI channel")
        with self.assertRaisesRegex(RuntimeError, "closed UI channel"):
            scene.install_package(self.archive, digest(self.archive.read_bytes()), do_backup=False, log=failed_log)
        receipts = list((self.root / ".costume-management/receipts").glob("*.json"))
        self.assertEqual(len(receipts), 1)
        receipt = json.loads(receipts[0].read_text())
        self.assertEqual(receipt["state"], "committed")
        self.assertIsNotNone(scene.installed_scene_source(receipt["suit_ids"][0]))

    def test_marker_dispatch_bypasses_legacy_exec_and_keeps_source_digest(self):
        marked = self.root / "marked.zip"
        with zipfile.ZipFile(marked, "w") as archive:
            archive.writestr("elichika-scene-mod.json", "{}")
        expected = digest(marked.read_bytes())
        job = SimpleNamespace(log=lambda _: None)
        result = {"receipt_path": "receipt.json", "platforms": ["android"], "installed": True, "notes": []}
        with patch.object(scene, "install_package", return_value=result) as install, patch.object(installers, "_reload") as legacy:
            self.assertTrue(installers._install_one(job, "costume", installers.INSTALLERS["costume"],
                marked.name, True, source_path=str(marked), expected_sha256=expected))
        legacy.assert_not_called()
        install.assert_called_once_with(str(marked), expected, do_backup=True, log=job.log)

    def test_missing_manifest_magic_payload_never_falls_through_to_legacy(self):
        marked = self.root / "missing-manifest.zip"
        with zipfile.ZipFile(marked, "w") as archive:
            archive.writestr("resources.payload", b"ELICHIKA-SCENE-RESOURCES\x00\x01\nnot-an-inner-zip")
        expected = digest(marked.read_bytes())
        job = SimpleNamespace(log=lambda _: None)
        with patch.object(scene, "install_package", side_effect=ValueError("missing scene manifest")), \
                patch.object(installers, "_reload") as legacy:
            with self.assertRaisesRegex(ValueError, "missing scene manifest"):
                installers._install_one(job, "costume", installers.INSTALLERS["costume"], marked.name,
                    True, source_path=str(marked), expected_sha256=expected)
        legacy.assert_not_called()

    def test_recognized_unsafe_scene_uses_strict_reader_and_never_legacy(self):
        marked = self.root / "unsafe-scene.zip"
        with zipfile.ZipFile(marked, "w") as archive:
            archive.writestr("elichika-scene-mod.json", "{}")
            archive.writestr("../bad.txt", "never execute")
        expected = digest(marked.read_bytes())
        before = self.snapshots()
        with patch.object(scene, "_codec", return_value=self.real_codec), \
                patch.object(installers, "_reload") as legacy:
            with self.assertRaisesRegex(ValueError, "unsafe path"):
                installers._install_one(SimpleNamespace(log=lambda _: None), "costume", installers.INSTALLERS["costume"],
                    marked.name, True, source_path=str(marked), expected_sha256=expected)
        legacy.assert_not_called()
        self.assertEqual(before, self.snapshots())
        self.assertFalse((self.root / ".costume-management").exists())

    def test_oversized_scene_directory_fails_classification_without_legacy_fallback(self):
        marked = self.root / "many-members.zip"
        with zipfile.ZipFile(marked, "w") as archive:
            archive.writestr("elichika-scene-mod.json", "{}")
            for ordinal in range(128):
                archive.writestr(str(ordinal) + ".txt", "inert")
        with patch.object(scene, "_codec", return_value=self.real_codec), \
                patch.object(installers, "_reload") as legacy:
            with self.assertRaisesRegex(ValueError, "directory exceeds its bounds"):
                installers._install_one(SimpleNamespace(log=lambda _: None), "costume", installers.INSTALLERS["costume"],
                    marked.name, True, source_path=str(marked), expected_sha256=digest(marked.read_bytes()))
        legacy.assert_not_called()

    def test_unmarked_legacy_129_members_keeps_existing_legacy_dispatch(self):
        unmarked = self.root / "large-legacy.zip"
        with zipfile.ZipFile(unmarked, "w") as archive:
            archive.writestr("modinstall.txt", "costume_file='model.unity'\n")
            for ordinal in range(128):
                archive.writestr(str(ordinal) + ".data", "legacy companion")
        legacy_module = SimpleNamespace(mod_installed=True, batch_proccess_list=["one"], installed_count=1)
        with patch.object(scene, "install_package") as strict, \
                patch.object(installers, "_dirs", return_value=[str(self.root / "legacy-drop")]), \
                patch.object(installers, "_reload", return_value=legacy_module) as legacy:
            self.assertTrue(installers._install_one(SimpleNamespace(log=lambda _: None), "costume", installers.INSTALLERS["costume"],
                unmarked.name, False, source_path=str(unmarked), expected_sha256=digest(unmarked.read_bytes())))
        strict.assert_not_called()
        legacy.assert_called_once_with("costume_addon_installer")

    def test_nested_case_unsafe_and_duplicate_scene_markers_remain_strict(self):
        cases = (
            ["nested/ELICHIKA-SCENE-MOD.JSON"],
            ["../ELICHIKA-SCENE-MOD.JSON"],
            ["elichika-scene-mod.json", "elichika-scene-mod.json"],
            ["elichika-scene-mod.json", "note.data", "note.data"],
        )
        before = self.snapshots()
        for ordinal, entries in enumerate(cases):
            with self.subTest(entries=entries):
                marked = self.root / f"marker-{ordinal}.zip"
                with warnings.catch_warnings():
                    warnings.simplefilter("ignore", UserWarning)
                    with zipfile.ZipFile(marked, "w") as archive:
                        for entry in entries:
                            archive.writestr(entry, "{}")
                with patch.object(scene, "_codec", return_value=self.real_codec), \
                        patch.object(installers, "_reload") as legacy:
                    with self.assertRaises(ValueError):
                        installers._install_one(SimpleNamespace(log=lambda _: None), "costume", installers.INSTALLERS["costume"],
                            marked.name, True, source_path=str(marked), expected_sha256=digest(marked.read_bytes()))
                legacy.assert_not_called()
                self.assertEqual(before, self.snapshots())

    def test_real_adapter_pauses_once_backs_up_once_then_restarts_after_all_roles(self):
        events = []
        controller = SimpleNamespace(running=True)
        controller.is_running = lambda: controller.running
        def stop():
            events.append("stop")
            controller.running = False
            return True
        def start():
            events.append("start")
            controller.running = True
            return True
        controller.stop, controller.start = stop, start
        controller.finish = lambda: events.append("finish")
        serverctl.register_controller(controller)
        self.addCleanup(serverctl.register_controller, None)
        stage = scene._stage_databases
        def check_stage(*args):
            self.assertFalse(controller.running)
            events.append("stage")
            return stage(*args)
        def backup():
            self.assertFalse(controller.running)
            events.append("backup")
            return True
        job = Job("scene", "viewer_mod_install")
        with patch("database_backup.backup_database_files", side_effect=backup), \
                patch.object(scene, "_stage_databases", side_effect=check_stage), \
                patch.object(installers, "_reload") as legacy:
            installers.run_costume_file(job, str(self.archive), digest(self.archive.read_bytes()), restart_server=True)
        self.assertEqual(events, ["stop", "backup", "stage", "start", "finish"])
        self.assertTrue(controller.running)
        self.assertTrue(job.scene_install_result["installed"])
        self.assertEqual(job.output_paths(), [job.scene_install_result["receipt_path"]])
        legacy.assert_not_called()


if __name__ == "__main__":
    unittest.main()
