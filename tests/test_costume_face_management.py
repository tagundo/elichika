"""Real generated Body/Face bundles through install, clone and owned removal.

No installer response, catalogue write or Unity identity transformation is
mocked. Only the server-stopped check and deliberate publication faults are
injected; every runtime pack is decrypted and parsed independently.
"""
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import unittest
from unittest.mock import patch
import zipfile

import UnityPy
from UnityPy.helpers.Tpk import get_typetree_node
from UnityPy.helpers.UnityVersion import UnityVersion
from PIL import Image

import addon_store
from adminui.tools import costume_clone as adapter
import costume_clone
import costume_face_installer as installer
import costume_installed
import costume_management as management
import costume_prepare
import costume_scene_installer as publisher
from sifas_asset_crypto import crypt_section
import sifac_ios_pack as packs
import test_costume_clone as clone_fixture
from test_costume_clone import _bundle, fixture_bundle
import test_costume_clone_batch as clone_batch
import unity_platforms


ROOT = Path(__file__).resolve().parent.parent
BODY_CAB = 'CAB-' + '1' * 32
BARE_CAB = 'CAB-' + '2' * 32
FACE_CAB = 'CAB-' + '3' * 32
MOUTH_CAB = 'CAB-' + '4' * 32


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def rows(path):
    with closing(sqlite3.connect(path)) as db:
        return {table: db.execute('SELECT * FROM "' + table + '" ORDER BY rowid').fetchall()
                for table, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def native_face(platform, member):
    """A real CAB graph containing a typed Mouth mesh and constant red19 mask."""
    env = UnityPy.load((ROOT / 'modtools/tests/fixtures/viewer_persistence.unity').read_bytes())
    for asset in env.assets:
        asset._m_target_platform = platform
    for obj in env.objects:
        if obj.type.name == 'Mesh':
            tree = obj.read_typetree(); tree['m_Name'] = 'Mouth'
            vertex = tree['m_VertexData']; channel = vertex['m_Channels'][3]
            assert channel['stream'] == 0 and channel['format'] == 2 and channel['dimension'] == 4
            raw = bytearray(vertex['m_DataSize']); stride = len(raw) // vertex['m_VertexCount']
            for index in range(vertex['m_VertexCount']):
                raw[index * stride + channel['offset']] = 19
            vertex['m_DataSize'] = bytes(raw); obj.save_typetree(tree)
        elif obj.type.name == 'Texture2D':
            tree = obj.read_typetree(); tree['m_Name'] = f'ch{member:04}_co0001_face'
            obj.save_typetree(tree)
    identity = UnityPy.load(fixture_bundle(platform, 'face', cab=FACE_CAB, bundle_name='private_face'))
    entries = [(name, value.save() if hasattr(value, 'save') else value.bytes)
               for name, value in identity.file.files.items()]
    return _bundle(entries + [(MOUTH_CAB, env.file.save())])


def with_trees(raw):
    """The same bundle with type trees, as costumes have them: it can be converted."""
    env = UnityPy.load(raw)
    for asset in env.assets:
        asset._enable_type_tree = True
        for kind in asset.types:
            kind.node = get_typetree_node(kind.class_id, UnityVersion.from_str(clone_fixture.VERSION))
            for index, node in enumerate(kind.node.traverse()):
                node.m_TypeFlags, node.m_Index = int(node.m_Type in ('Array', 'TypelessData')), index
        asset.mark_changed()
    return env.file.save()


def unity_facts(raw):
    """Read actual runtime identities and serialized mask/texture payloads."""
    env = UnityPy.load(raw)
    result = {'cabs': set(), 'runtime': set(), 'dependencies': set(), 'mouth': [], 'textures': [], 'meshes': []}
    for asset in env.assets:
        result['cabs'].add(asset.name)
    for obj in env.objects:
        tree = obj.read_typetree()
        if obj.type.name == 'AssetBundle':
            result['runtime'].add(tree['m_AssetBundleName'])
            result['dependencies'].update(tree['m_Dependencies'])
        elif obj.type.name == 'Mesh':
            result['meshes'].append(tree)
            if tree.get('m_Name') == 'Mouth':
                vertex = tree['m_VertexData']; channel = vertex['m_Channels'][3]
                stride = len(vertex['m_DataSize']) // vertex['m_VertexCount']
                result['mouth'] = [vertex['m_DataSize'][i * stride + channel['offset']]
                                   for i in range(vertex['m_VertexCount'])]
        elif obj.type.name == 'Texture2D':
            result['textures'].append((tree['m_Name'], bytes(obj.read().get_image_data())))
    return result


class FaceServer(unittest.TestCase):
    def setUp(self):
        self.fx = clone_fixture.CloneIntegrationTests('test_default_clone_preserves_independent_rina_view')
        self.fx.setUp(); self.addCleanup(self.fx.doCleanups)
        # The made-up face has a shader for no game, so these costumes stay in one. Nothing is downloaded.
        self.addCleanup(patch.stopall)
        patch('unity_platforms.originals', lambda root: lambda data, target: None).start()
        self.root, self.packs = self.fx.root, self.fx.packs
        # Complete real schemas without replacing the clone fixture's stock rows.
        for region in ('gl', 'jp'):
            path = self.root / f'assets/db/{region}/masterdata.db'
            with closing(sqlite3.connect(path)) as db:
                db.execute('CREATE TABLE m_member(id INTEGER PRIMARY KEY)')
                db.executemany('INSERT INTO m_member VALUES(?)', [(101,), (201,), (209,)])
                db.execute("INSERT INTO m_suit SELECT 6001,201,'k.ayumu','thumbnail',2,0,model_asset_path,11 FROM m_suit WHERE id=5001")
                db.commit()
        for language in ('ko', 'zh'):
            with closing(sqlite3.connect(self.root / f'assets/db/gl/dictionary_{language}_k.db')) as db:
                db.execute('CREATE TABLE m_dictionary(id TEXT PRIMARY KEY,message TEXT)'); db.commit()
        defaults = publisher._defaults()
        for region, kind, path in self.fx.catalogs:
            platform = 13 if kind == 'a' else 9
            with closing(sqlite3.connect(path)) as db:
                for column in ('pack_name TEXT', 'head INTEGER', 'size INTEGER', 'key1 INTEGER', 'key2 INTEGER'):
                    db.execute('ALTER TABLE shader ADD COLUMN ' + column)
                db.execute('CREATE TABLE texture(asset_path TEXT PRIMARY KEY,pack_name TEXT,head INTEGER,size INTEGER,key1 INTEGER,key2 INTEGER)')
                db.execute('CREATE TABLE shader_dependency(asset_path TEXT,dependency TEXT,PRIMARY KEY(asset_path,dependency))')
                for member in (201, 209):
                    for _, _, asset in defaults['DEPENDENCIES'][member]:
                        table = 'shader' if asset.startswith('§') else 'member_model'
                        if db.execute(f'SELECT 1 FROM {table} WHERE asset_path=?', (asset,)).fetchone():
                            continue
                        pack = 'stock' + digest((str(path) + asset).encode())[:24]
                        raw = fixture_bundle(platform, 'stock', cab='CAB-' + digest((pack + ':cab').encode())[:32],
                                             bundle_name='stock_' + pack)
                        encoded = bytearray(raw); crypt_section(encoded, 12345, 0, 0)
                        (self.packs / pack).write_bytes(encoded)
                        db.execute(f'INSERT INTO {table} VALUES(?,?,0,?,0,0)', (asset, pack, len(raw)))
                        db.execute('INSERT INTO m_asset_pack VALUES(?,0)', (pack,))
                        db.execute('INSERT INTO m_asset_package_mapping VALUES(?,?,?,NULL,0,3)',
                                   (f'stock:{member}', pack, len(encoded)))
                db.execute("INSERT INTO m_asset_package VALUES('main','stock-main',0)")
                db.commit()
        self.baseline = {path: rows(path) for path in self.root.rglob('*.db')}
        self.stock = {path: path.read_bytes() for path in self.packs.iterdir()}

    def delete(self, receipt):
        plan = management.plan_delete(receipt['install_id'], self.root)
        self.assertTrue(plan['deletable'], plan['blocked_reasons'])
        with patch.object(management, 'assert_server_stopped'):
            management.delete_install(receipt['install_id'], root=self.root, expected_token=plan['review_token'], log=lambda _: None)
        self.assertEqual(json.loads((self.root / '.costume-management/receipts' / (receipt['install_id'] + '.json')).read_text())['state'], 'deleted')
        return plan

    def assert_stock_preserved(self):
        for path, raw in self.stock.items(): self.assertEqual(path.read_bytes(), raw, str(path))
        for path, tables in self.baseline.items():
            current = rows(path)
            for table, original in tables.items():
                for row in original:
                    if table == 'm_asset_package' and row[0] == 'main': continue
                    self.assertIn(row, current[table], (str(path), table, row))


class FaceManagementTests(FaceServer):
    def archive(self, member=201, native='android', thumbnail=False, body_member=None):
        platform = 13 if native == 'android' else 9
        prefix = 'v' + 'a' * 16 + 'role'
        files = {prefix + '1.unity': fixture_bundle(platform, 'body', cab=BODY_CAB,
                    bundle_name='private_body', model_dependency=(FACE_CAB, 'private_face')),
                 prefix + '2.unity': native_face(platform, member)}
        if body_member is not None:
            env = UnityPy.load(files[prefix + '1.unity'])
            for obj in env.objects:
                if obj.type.name == 'Texture2D':
                    tree = obj.read_typetree(); tree['m_Name'] = f'ch{body_member:04}_co0001_body'
                    obj.save_typetree(tree)
            files[prefix + '1.unity'] = env.file.save(packer='original')
        fields = {'costume_name_en': 'Private Mouth', 'costume_name_ko': '입 편집',
            'costume_name_zh': 'Private Mouth', 'costume_name_ja': '口編集', 'costume_description': '',
            'chara_id': member, 'costume_file': prefix + '1.unity', 'rina_unmask_costume_file': '',
            'costume_file_ios': '', 'rina_unmask_costume_file_ios': '', 'thumbnail_file': '',
            'costume_facedynamic_file': prefix + '2.unity', 'costume_facedynamic_file_ios': '',
            'chara_id_append': None, 'id_costume': None, 'id_trade_product': None}
        if member == 209:
            fields['rina_unmask_costume_file'] = prefix + '3.unity'
            files[prefix + '3.unity'] = fixture_bundle(platform, 'bare', cab=BARE_CAB,
                bundle_name='private_bare', model_dependency=(FACE_CAB, 'private_face'))
        if thumbnail:
            stream = io.BytesIO(); Image.new('RGBA', (32, 32), (201, 36, 57, 255)).save(stream, 'PNG')
            fields['thumbnail_file'] = prefix + '4.png'; files[prefix + '4.png'] = stream.getvalue()
        path = self.root / 'generated-face.zip'
        with zipfile.ZipFile(path, 'w') as archive:
            archive.writestr('modinstall.txt', '\n'.join(key + ' = ' + repr(value) for key, value in fields.items()) + '\n')
            for name, raw in files.items():
                archive.writestr(name, raw)
        return path, fields, files

    def install(self, path):
        self.assertTrue(installer.is_generated_face_package(path))
        result = installer.install_package(path, digest(path.read_bytes()), root=self.root, do_backup=False, log=lambda _: None)
        receipt = json.loads(Path(result['receipt_path']).read_text())
        self.assertEqual(receipt['state'], 'committed'); self.assertEqual(receipt['kind'], 'costume')
        self.assertTrue(receipt['source']['generated_private_face'])
        private_paths = set(receipt['source']['private_model_paths'].values())
        owned_models = {item['row']['asset_path'] for item in receipt['owned_rows'] if item['table'] == 'member_model'}
        self.assertEqual(owned_models, private_paths, 'Shared stock Face/animation models are not installation ownership')
        for item in receipt['owned_files']:
            owned = Path(item['path'])
            self.assertNotIn(owned, self.stock)
            self.assertEqual(digest(owned.read_bytes()), item['sha256'])
        self.assertEqual(Path(receipt['source']['archive_path']).read_bytes(), path.read_bytes())
        self.assert_download_closure(result['suit_id'], receipt['source']['native_platforms'])
        return result['suit_id'], receipt

    def assert_download_closure(self, suit, natives):
        """A fresh client downloads every model/shader pack from this suit alone."""
        for region, languages in publisher.REGION_LANGUAGES.items():
            with closing(sqlite3.connect(self.root / f'assets/db/{region}/masterdata.db')) as master:
                roots = [master.execute('SELECT model_asset_path FROM m_suit WHERE id=?', (suit,)).fetchone()[0]]
                roots += [value for value, in master.execute('SELECT model_asset_path FROM m_suit_view WHERE suit_master_id=?', (suit,))]
            for native in natives:
                for language in languages:
                    code = 'a' if native == 'android' else 'i'
                    catalog = self.root / f'assets/db/{region}/asset_{code}_{language}.db'
                    with closing(sqlite3.connect(catalog)) as db:
                        pending, seen, expected = list(roots), set(), set()
                        while pending:
                            asset = pending.pop()
                            if asset in seen: continue
                            seen.add(asset)
                            found = [(table, row) for table in ('member_model', 'shader')
                                     for row in db.execute(f'SELECT pack_name FROM {table} WHERE asset_path=?', (asset,))]
                            self.assertEqual(len(found), 1, asset)
                            table, (pack,) = found[0]; expected.add(pack)
                            dependency_table = 'member_model_dependency' if table == 'member_model' else 'shader_dependency'
                            pending += [value for value, in db.execute(f'SELECT dependency FROM {dependency_table} WHERE asset_path=?', (asset,))]
                        mappings = db.execute('SELECT pack_name,file_size FROM m_asset_package_mapping WHERE package_key=?', (f'suit:{suit}',)).fetchall()
                        actual = {pack for pack, _ in mappings}
                        self.assertTrue(expected <= actual, f'{catalog}: this suit omits dependency packs {expected - actual}')
                        self.assertEqual(len(actual), len(mappings))
                        for pack, size in mappings:
                            self.assertEqual((self.packs / pack).stat().st_size, size)
                        self.assertEqual(db.execute('SELECT pack_num FROM m_asset_package WHERE package_key=?', (f'suit:{suit}',)).fetchone(), (len(mappings),))

    def primary(self, suit):
        return self.fx.primary('gl', suit)

    def graph(self, suit, native, region='gl'):
        language = 'en' if region == 'gl' else 'ja'
        path = self.root / f"assets/db/{region}/asset_{'a' if native == 'android' else 'i'}_{language}.db"
        with closing(sqlite3.connect(path)) as db:
            primary = self.fx.primary(region, suit)
            with closing(sqlite3.connect(self.root / f'assets/db/{region}/masterdata.db')) as master:
                bare = master.execute('SELECT model_asset_path FROM m_suit_view WHERE suit_master_id=? AND view_status=2', (suit,)).fetchone()
            roots = [primary] + ([bare[0]] if bare else [])
            pending, closure = list(roots), {}
            while pending:
                model = pending.pop()
                if model in closure: continue
                record = db.execute('SELECT pack_name,head,size,key1,key2 FROM member_model WHERE asset_path=?', (model,)).fetchone()
                self.assertIsNotNone(record, model)
                pack, head, size, key1, key2 = record
                raw = bytearray((self.packs / pack).read_bytes()[int(head):int(head) + int(size)])
                crypt_section(raw, 12345, int(key1), int(key2))
                dependencies = [value for value, in db.execute('SELECT dependency FROM member_model_dependency WHERE asset_path=?', (model,))]
                closure[model] = {'pack': pack, 'raw': bytes(raw), 'facts': unity_facts(bytes(raw)), 'dependencies': dependencies}
                pending += [value for value in dependencies if db.execute('SELECT 1 FROM member_model WHERE asset_path=?', (value,)).fetchone()]
        mouth = [model for model, value in closure.items() if value['facts']['mouth']]
        self.assertEqual(len(mouth), 1)
        self.assertEqual(set(closure[mouth[0]]['facts']['mouth']), {19})
        self.assertIn(mouth[0], closure[roots[-1]]['dependencies'])
        self.assertTrue(closure[roots[-1]]['facts']['dependencies'] & closure[mouth[0]]['facts']['runtime'])
        return closure, mouth[0]

    def lifecycle(self, member, native, original_first, reinstall=False, body_member=None):
        path, fields, payloads = self.archive(member, native, body_member=body_member)
        if body_member is not None:
            producer_body = unity_facts(payloads[fields['costume_file']])
            self.assertTrue(producer_body['textures'])
            self.assertTrue(all(name.startswith(f'ch{body_member:04}_') for name, _ in producer_body['textures']))
            self.assertFalse(fields['rina_unmask_costume_file'])
            self.assertEqual(installer.read_package(path)['member'], member)
        producer = path.read_bytes()
        suit, original = self.install(path)
        if body_member is not None:
            for region in ('gl', 'jp'):
                with closing(sqlite3.connect(self.root / f'assets/db/{region}/masterdata.db')) as db:
                    self.assertEqual(db.execute('SELECT member_m_id FROM m_suit WHERE id=?', (suit,)).fetchone(), (member,))
                    self.assertIsNone(db.execute('SELECT 1 FROM m_suit_view WHERE suit_master_id=?', (suit,)).fetchone())
        self.assertEqual(original['source']['native_platforms'], [native])
        original_graph, original_face = self.graph(suit, native)
        producer_face = payloads['v' + 'a' * 16 + 'role2.unity']
        producer_facts = unity_facts(producer_face)
        installed_facts = original_graph[original_face]['facts']
        self.assertNotEqual(original_graph[original_face]['raw'], producer_face)
        self.assertTrue(producer_facts['cabs'].isdisjoint(installed_facts['cabs']))
        self.assertTrue(producer_facts['runtime'].isdisjoint(installed_facts['runtime']))
        self.assertEqual(producer_facts['mouth'], installed_facts['mouth'])
        self.assertEqual(producer_facts['textures'], installed_facts['textures'])
        self.assertEqual(producer_facts['meshes'], installed_facts['meshes'])
        before_duplicate = {path: digest(path.read_bytes()) for path in self.root.rglob('*.db')}
        before_files = {path: digest(path.read_bytes()) for path in self.packs.iterdir()}
        again = installer.install_package(path, root=self.root, do_backup=False, log=lambda _: None)
        self.assertEqual((again['installed'], again['suit_id'], again['notes'][0]['kind']), (False, suit, 'known'))
        self.assertEqual(before_duplicate, {path: digest(path.read_bytes()) for path in self.root.rglob('*.db')})
        self.assertEqual(before_files, {path: digest(path.read_bytes()) for path in self.packs.iterdir()})
        clone = costume_clone.clone_costume(member, suit, 101, do_backup=False, log=lambda _: None)
        self.assert_download_closure(clone, [native])
        receipts = [json.loads(path.read_text()) for path in (self.root / '.costume-management/receipts').glob('*.json')]
        copied = next(row for row in receipts if row['kind'] == 'clone' and clone in row['suit_ids'])
        clone_graph, clone_face = self.graph(clone, native)
        self.assertTrue(set(original_graph).isdisjoint(clone_graph))
        self.assertNotEqual(original_face, clone_face)
        self.assertTrue({row['pack'] for row in original_graph.values()}.isdisjoint(row['pack'] for row in clone_graph.values()))
        old_facts, new_facts = original_graph[original_face]['facts'], clone_graph[clone_face]['facts']
        self.assertTrue(old_facts['cabs'].isdisjoint(new_facts['cabs']))
        self.assertTrue(old_facts['runtime'].isdisjoint(new_facts['runtime']))
        self.assertEqual(old_facts['textures'], new_facts['textures'])
        self.assertEqual(old_facts['mouth'], new_facts['mouth'])
        self.assertEqual(old_facts['meshes'], new_facts['meshes'])
        jp_original, jp_face = self.graph(suit, native, region='jp')
        jp_clone, jp_clone_face = self.graph(clone, native, region='jp')
        self.assertTrue(set(jp_original).isdisjoint(jp_clone))
        self.assertNotEqual(jp_face, jp_clone_face)
        self.assertEqual(jp_clone[jp_clone_face]['facts']['mouth'], producer_facts['mouth'])
        # Whole absent native is valid; no clone models may appear there.
        absent = 'i' if native == 'android' else 'a'
        for region, languages in publisher.REGION_LANGUAGES.items():
            for language in languages:
                catalog = self.root / f'assets/db/{region}/asset_{absent}_{language}.db'
                with closing(sqlite3.connect(catalog)) as db:
                    for model in clone_graph:
                        self.assertIsNone(db.execute('SELECT 1 FROM member_model WHERE asset_path=?', (model,)).fetchone())
        first, second = (original, copied) if original_first else (copied, original)
        self.delete(first)
        remaining = clone if original_first else suit
        self.graph(remaining, native)
        self.assert_download_closure(remaining, [native])
        self.delete(second)
        for receipt in (original, copied):
            for item in receipt['owned_files']:
                self.assertFalse(Path(item['path']).exists(), 'An exclusive installed Face/body pack or source archive leaked: ' + item['path'])
        self.assert_stock_preserved(); self.assertEqual(path.read_bytes(), producer)
        if reinstall:
            replacement, receipt = self.install(path)
            self.assertNotEqual(replacement, suit)
            self.graph(replacement, native); self.delete(receipt)
            self.assert_stock_preserved()

    def test_android_face_original_then_clone_delete_and_same_zip_reinstall(self):
        self.lifecycle(201, 'android', True, reinstall=True)

    def test_ios_face_clone_then_original_delete(self):
        self.lifecycle(201, 'ios', False)

    def test_android_rina_clone_then_original_delete(self):
        self.lifecycle(209, 'android', False)

    def test_ios_rina_original_then_clone_delete(self):
        self.lifecycle(209, 'ios', True)

    def test_wearer_identity_overrides_rina_donor_body_texture_names(self):
        self.lifecycle(201, 'android', True, body_member=209)

    def test_external_face_dependency_preserves_shared_private_graph(self):
        path, _, _ = self.archive()
        suit, receipt = self.install(path)
        graph, face = self.graph(suit, 'android')
        catalog = self.root / 'assets/db/gl/asset_a_en.db'
        with closing(sqlite3.connect(catalog)) as db:
            db.execute('INSERT INTO member_model_dependency VALUES(?,?)', ('gl/default', face)); db.commit()
        plan = self.delete(receipt)
        self.assertTrue(plan['preserved_assets'])
        for value in graph.values(): self.assertTrue((self.packs / value['pack']).is_file())
        with closing(sqlite3.connect(catalog)) as db:
            self.assertIsNotNone(db.execute('SELECT 1 FROM member_model WHERE asset_path=?', (face,)).fetchone())
            self.assertEqual(set(db.execute("SELECT dependency FROM member_model_dependency WHERE asset_path='gl/default'").fetchall()), {('shared-face',), (face,)})
        self.assert_stock_preserved()

    def test_clone_sharing_a_custom_thumbnail_keeps_the_source_graph(self):
        path, _, _ = self.archive(thumbnail=True)
        suit, receipt = self.install(path)
        graph, _ = self.graph(suit, 'android')
        copied = costume_clone.clone_costume(201, suit, 101, do_backup=False, log=lambda _: None)
        with closing(sqlite3.connect(self.root / 'assets/db/gl/masterdata.db')) as db:
            thumbnails = db.execute('SELECT thumbnail_image_asset_path FROM m_suit WHERE id IN (?,?)', (suit, copied)).fetchall()
        self.assertEqual(len(thumbnails), 2); self.assertEqual(thumbnails[0], thumbnails[1])
        thumbnail = thumbnails[0][0]
        expected_mappings = {}
        for _, kind, catalog in self.fx.catalogs:
            if kind != 'a': continue
            with closing(sqlite3.connect(catalog)) as db:
                pack, head, size, key1, key2 = db.execute('SELECT pack_name,head,size,key1,key2 FROM texture WHERE asset_path=?', (thumbnail,)).fetchone()
                original = db.execute("SELECT pack_name,file_size,metapack_name,metapack_offset,category FROM m_asset_package_mapping WHERE package_key='main' AND pack_name=?", (pack,)).fetchone()
                self.assertIsNotNone(original)
                mapped = db.execute('SELECT pack_name,file_size,metapack_name,metapack_offset,category FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?', (f'suit:{copied}', pack)).fetchone()
                self.assertEqual(mapped, original, 'The clone independently downloads its retained source thumbnail')
                expected_mappings[catalog] = original
                raw = bytearray((self.packs / pack).read_bytes()[head:head + size])
                crypt_section(raw, 12345, key1, key2)
                with Image.open(io.BytesIO(raw)) as image:
                    self.assertEqual(image.size, (32, 32)); self.assertEqual(image.getpixel((0, 0)), (201, 36, 57, 255))
        plan = self.delete(receipt)
        self.assertTrue(plan['preserved_assets'], 'A clone still references the source-owned thumbnail')
        for catalog, expected in expected_mappings.items():
            with closing(sqlite3.connect(catalog)) as db:
                pack = expected[0]
                self.assertIsNone(db.execute("SELECT 1 FROM m_asset_package_mapping WHERE package_key='main' AND pack_name=?", (pack,)).fetchone())
                self.assertEqual(db.execute('SELECT pack_name,file_size,metapack_name,metapack_offset,category FROM m_asset_package_mapping WHERE package_key=? AND pack_name=?', (f'suit:{copied}', pack)).fetchone(), expected)
                count = db.execute('SELECT count(*) FROM m_asset_package_mapping WHERE package_key=?', (f'suit:{copied}',)).fetchone()[0]
                self.assertEqual(db.execute('SELECT pack_num FROM m_asset_package WHERE package_key=?', (f'suit:{copied}',)).fetchone(), (count,))
        for value in graph.values(): self.assertTrue((self.packs / value['pack']).is_file())
        self.graph(copied, 'android')
        self.assert_stock_preserved()

    def test_publication_fault_restores_every_database_and_private_face_file(self):
        path, _, _ = self.archive(thumbnail=True)
        original = {path: path.read_bytes() for path in self.root.rglob('*.db')}
        original_files = {path: path.read_bytes() for path in self.packs.iterdir()}
        replace = publisher.os.replace
        def fail_after_first_database(source, destination):
            if '/new/assets/db/' in str(source).replace('\\', '/'):
                raise OSError('Injected first database publication failure after original moved')
            return replace(source, destination)
        with patch.object(publisher.os, 'replace', side_effect=fail_after_first_database):
            with self.assertRaisesRegex(OSError, 'Injected first database'):
                installer.install_package(path, root=self.root, do_backup=False, log=lambda _: None)
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*.db')}, original)
        self.assertEqual({path: path.read_bytes() for path in self.packs.iterdir()}, original_files)
        receipts = [json.loads(path.read_text()) for path in (self.root / '.costume-management/receipts').glob('*.json')]
        self.assertEqual(len(receipts), 1); self.assertEqual(receipts[0]['state'], 'rolled_back')
        self.assertFalse(list((self.root / '.costume-management/sources').glob('*.zip')))
        self.assert_stock_preserved()

    def test_one_missing_native_locale_face_dependency_refuses_clone_before_publication(self):
        path, _, _ = self.archive()
        suit, receipt = self.install(path)
        face = receipt['source']['private_model_paths']['face']
        with closing(sqlite3.connect(self.root / 'assets/db/gl/asset_a_ko.db')) as db:
            db.execute('DELETE FROM member_model WHERE asset_path=?', (face,)); db.commit()
        before_dbs = {path: path.read_bytes() for path in self.root.rglob('*.db')}
        before_files = {path: path.read_bytes() for path in self.packs.iterdir()}
        with self.assertRaisesRegex(ValueError, 'missing|ambiguous|dependency'):
            costume_clone.clone_costume(201, suit, 101, do_backup=False, log=lambda _: None)
        self.assertEqual({path: path.read_bytes() for path in self.root.rglob('*.db')}, before_dbs)
        self.assertEqual({path: path.read_bytes() for path in self.packs.iterdir()}, before_files)
        self.assertEqual(len(list((self.root / '.costume-management/receipts').glob('*.json'))), 1)

    def test_public_face_outgoing_dependency_is_shared_then_cloned_independently(self):
        public_face, shared_target = 'f%', ".'"
        active = [path for _, kind, path in self.fx.catalogs if kind == 'a']
        original_target = {}
        for catalog in active:
            with closing(sqlite3.connect(catalog)) as db:
                db.execute('INSERT INTO member_model_dependency VALUES(?,?)', (public_face, shared_target)); db.commit()
                original_target[catalog] = db.execute('SELECT * FROM member_model WHERE asset_path=?', (shared_target,)).fetchone()
        path, _, _ = self.archive()
        suit, receipt = self.install(path)
        graph, face = self.graph(suit, 'android')
        self.assertIn(shared_target, graph[face]['dependencies'])
        self.assertFalse(any(row['table'] == 'member_model' and row['row']['asset_path'] == shared_target
                             for row in receipt['owned_rows']))
        clone = costume_clone.clone_costume(201, suit, 101, do_backup=False, log=lambda _: None)
        clone_graph, clone_face = self.graph(clone, 'android')
        self.assertNotIn(shared_target, clone_graph[clone_face]['dependencies'])
        targets = [key for key in clone_graph[clone_face]['dependencies'] if key in clone_graph]
        self.assertEqual(len(targets), 1)
        self.assertEqual(graph[shared_target]['facts']['textures'], clone_graph[targets[0]]['facts']['textures'])
        copied = next(json.loads(path.read_text()) for path in (self.root / '.costume-management/receipts').glob('*.json')
                      if clone in json.loads(path.read_text())['suit_ids'])
        self.delete(receipt); self.graph(clone, 'android'); self.delete(copied)
        for catalog, expected in original_target.items():
            with closing(sqlite3.connect(catalog)) as db:
                self.assertEqual(db.execute('SELECT * FROM member_model WHERE asset_path=?', (shared_target,)).fetchone(), expected)
                self.assertEqual(db.execute('SELECT dependency FROM member_model_dependency WHERE asset_path=?', (public_face,)).fetchall(), [(shared_target,)])
        self.assert_stock_preserved()

    def test_legacy_names_are_not_promoted_to_managed_face_ownership(self):
        path, _, files = self.archive()
        with zipfile.ZipFile(path) as incoming:
            manifest = incoming.read('modinstall.txt').decode()
        legacy = self.root / 'arbitrary-legacy.zip'
        body, face = 'v' + 'a' * 16 + 'role1.unity', 'v' + 'a' * 16 + 'role2.unity'
        with zipfile.ZipFile(legacy, 'w') as outgoing:
            outgoing.writestr('modinstall.txt', manifest.replace(body, 'my-body.unity').replace(face, 'my-face.unity'))
            outgoing.writestr('my-body.unity', files[body]); outgoing.writestr('my-face.unity', files[face])
        self.assertFalse(installer.is_generated_face_package(legacy))
        with self.assertRaisesRegex(ValueError, 'reference'):
            installer.install_package(legacy, root=self.root, do_backup=False, log=lambda _: None)
        self.assertFalse((self.root / '.costume-management/receipts').exists())
        self.assert_stock_preserved()


class BothGamesTests(FaceServer):
    """A ZIP with a private face for one game: the costume works in both, and its record knows both versions."""

    BODY, FACE = ('v' + 'b' * 16 + f'role{number}.unity' for number in (1, 2))

    def setUp(self):
        super().setUp()
        self.files = {self.BODY: with_trees(fixture_bundle(13, 'body', cab=BODY_CAB, bundle_name='private_body', model_dependency=(FACE_CAB, 'private_face'))),
                      self.FACE: with_trees(fixture_bundle(13, 'face', cab=FACE_CAB, bundle_name='private_face'))}
        self.path = self.root / 'one-game.zip'
        self.zip(self.files)

    def zip(self, files, **more):
        package = installer._modules()[1]
        fields = dict.fromkeys(package._SUPPORTED_CONFIG, '') | dict(
            costume_file=self.BODY, costume_facedynamic_file=self.FACE, chara_id=201, chara_id_append=None,
            id_costume=None, id_trade_product=None, costume_name_en='Dress') | more
        with zipfile.ZipFile(self.path, 'w') as archive:
            archive.writestr('modinstall.txt', ''.join(f'{key} = {value!r}\n' for key, value in fields.items()))
            for name, raw in files.items():
                archive.writestr(name, raw)

    def record(self):
        path, = (self.root / '.costume-management/receipts').glob('*.json')
        return json.loads(path.read_text())

    def add(self):
        return installer.install_package(self.path, root=self.root, do_backup=False, log=lambda _: None)

    def assert_works_in(self, *games):
        """The body and its private face, for each game, under names of this costume alone."""
        receipt = self.record()
        self.assertEqual(receipt['source']['native_platforms'], sorted(games))
        for region, languages in publisher.REGION_LANGUAGES.items():
            body, face = self.fx.primary(region, receipt['suit_ids'][0]), receipt['source']['private_model_paths']['face']
            for path in [self.root / f'assets/db/{region}/asset_{game[0]}_{language}.db' for language in languages for game in games]:
                files = {}
                with closing(sqlite3.connect(path)) as db:
                    self.assertTrue(db.execute('SELECT 1 FROM member_model_dependency WHERE asset_path=? AND dependency=?', (body, face)).fetchone())
                    for model in (body, face):
                        pack, = db.execute('SELECT pack_name FROM member_model WHERE asset_path=?', (model,)).fetchone()
                        raw = bytes(packs.crypt((self.packs / pack).read_bytes()))
                        self.assertEqual(unity_platforms.platform_of(raw)[0], path.name[6])
                        files[model], = packs.Bundle(packs.Source(io.BytesIO(raw))).files()
                self.assertIn(files[face].name.lower(), files[body].externals[1].lower())
                self.assertNotIn(FACE_CAB.lower(), files[body].externals[1].lower())
        return receipt

    def assert_removed_without_a_trace(self):
        self.delete(self.record())
        self.assertEqual({path for path in self.packs.iterdir() if path.is_file()}, set(self.stock))
        for path, tables in self.baseline.items():
            current = rows(path)
            for table, original in tables.items():
                self.assertEqual(len(current[table]), len(original), (str(path), table))
        self.assert_stock_preserved()

    def test_one_game_becomes_two(self):
        result = self.add()
        self.assertEqual([note['kind'] for note in result['notes']], ['finished', 'made'])
        receipt = self.assert_works_in('android', 'ios')
        self.assertEqual(Path(receipt['source']['archive_path']).read_bytes(), self.path.read_bytes())  # the user's ZIP as it was
        self.assertEqual(receipt['source']['package_sha256'], digest(self.path.read_bytes()))
        self.assertEqual(self.add()['notes'], [{'kind': 'installed', 'name': 'Dress'}])
        self.assert_removed_without_a_trace()

    def test_a_damaged_record_does_not_block_other_costumes(self):
        self.one_game_first()
        noted = self.root / '.costume-management' / management.VERSIONS
        for text in ('{', '{"install_id": "' + '0' * 32 + '"}'):
            noted.write_text(text)
            management.finish_versions(self.root)
            self.assertFalse(noted.exists())

    def one_game_first(self):
        """As earlier installers did it, and as it still is when there is no space."""
        with patch.object(costume_prepare.Session, 'room', return_value=0):
            result = self.add()
        self.assertEqual([note['kind'] for note in result['notes']], ['space', 'home'])
        return self.assert_works_in('android')

    def test_the_same_zip_adds_the_missing_version_and_removal_finds_it(self):
        before = self.one_game_first()
        result = self.add()
        self.assertEqual((result['installed'], result['suit_id']), (True, before['suit_ids'][0]))
        self.assertEqual(result['notes'], [{'kind': 'added', 'B': 'ios', 'name': 'Dress'}])
        after = self.assert_works_in('android', 'ios')
        self.assertEqual(len(after['owned_files']), len(before['owned_files']) + 2)
        self.assertEqual(self.add()['notes'][0]['kind'], 'installed')
        self.assert_removed_without_a_trace()

    def test_lost_files_come_back_with_the_same_zip(self):
        self.add()
        first = self.assert_works_in('android', 'ios')
        for path in self.packs.iterdir():
            if path.is_file() and path not in self.stock:
                path.unlink()
        result = self.add()
        self.assertEqual((result['installed'], result['suit_id']), (True, first['suit_ids'][0]))
        self.assertEqual(result['notes'], [{'kind': 'restored', 'name': 'Dress'}])
        after = self.assert_works_in('android', 'ios')
        self.assertEqual([len(after[key]) for key in ('owned_files', 'owned_rows')], [len(first[key]) for key in ('owned_files', 'owned_rows')])
        self.assertEqual(self.add()['notes'][0]['kind'], 'installed')
        self.assert_removed_without_a_trace()

    def test_two_different_models_and_the_choice_of_one(self):
        """The buttons did nothing here, because the same ZIP was installed already."""
        from adminui.tools import installers
        android = {name: unity_platforms.fit(raw, 'android')[0] for name, raw in self.files.items()}
        ios = {name.replace('role', 'role1'): unity_platforms.fit(raw, 'ios')[0] for name, raw in self.files.items()}
        body, face = ios
        changed = with_trees(fixture_bundle(9, 'another body', cab=BODY_CAB, bundle_name='private_body', model_dependency=(FACE_CAB, 'private_face')))
        self.zip({**android, **ios, body: changed}, costume_file_ios=body, costume_facedynamic_file_ios=face)
        job = clone_batch.Job()

        def run(**params):
            with patch.object(installers, '_locate', return_value=str(self.path)):
                return installers.run_costume(job, {'addon': ['one-game.zip'], 'backup': False, 'stop_server': False} | params)

        def labels():
            """What the body of each game holds; its names are private."""
            found, receipt = [], self.assert_works_in('android', 'ios')
            for path in ('assets/db/gl/asset_a_en.db', 'assets/db/gl/asset_i_en.db'):
                with closing(sqlite3.connect(self.root / path)) as db:
                    pack, = db.execute('SELECT pack_name FROM member_model WHERE asset_path=?', (receipt['source']['private_model_paths']['primary'],)).fetchone()
                raw = b''.join(file.body(number) for file in packs.Bundle(packs.Source(io.BytesIO((self.packs / pack).read_bytes()))).files() for number in file.objects)
                found.append(b'another body' in raw)
            return found
        self.assertIn('are different', run())
        self.assertEqual([offer['params']['make_from'] for offer in job.offers], ['android', 'ios'])
        self.assertEqual(labels(), [False, True])
        for choice, wanted in (('android', False), ('ios', True)):
            self.assertIn(f'was made again from the {unity_platforms.GAMES[choice]} model.', run(make_from=choice))
            self.assertEqual(labels(), [wanted] * 2)
            result = run()
            self.assertIn('already installed for both games: Dress', result)
            self.assertIn(f'was made from the {unity_platforms.GAMES[choice]} model of this ZIP.', result)
            self.assertEqual([offer['params']['make_from'] for offer in job.offers], [unity_platforms.other(choice)])
        for path in self.packs.iterdir():
            if path.is_file() and path not in self.stock:
                path.unlink()
        self.assertIn('were put back', run())
        self.assertEqual(labels(), [True] * 2)
        # The menu of Termux asks.
        menu = self.root / 'library/suit'
        menu.mkdir(parents=True)
        (menu / 'mod.zip').write_bytes(self.path.read_bytes())
        (self.root / 'config.json').write_text(json.dumps({'cdn_cache_dir': str(self.packs)}))
        done = subprocess.run([sys.executable, '-B', str(Path(installer.__file__).with_name('costume_addon_installer.py'))], input='1\ny\nn\n1\n',
                              capture_output=True, text=True, timeout=60, env={**os.environ, 'ELICHIKA_TOOL_MODE': 'cli', 'TERM': 'dumb', 'LANG': 'C.UTF-8',
                                                                               'SUKUSTA_DIR': str(self.root / 'library'), 'PYTHONIOENCODING': 'utf-8'})
        self.assertIn('was made again from the Android model.', done.stdout, done.stderr)
        self.assertEqual(labels(), [False] * 2)
        self.assert_removed_without_a_trace()

    def test_a_costume_that_a_restored_backup_does_not_have_is_installed_anew(self):
        before = {path: path.read_bytes() for path in self.root.rglob('*.db')}
        self.add()
        old = self.record()
        for path, data in before.items():
            path.write_bytes(data)
        self.assertTrue(self.add()['installed'])
        path = self.root / '.costume-management/receipts' / (old['install_id'] + '.json')
        self.assertEqual(json.loads(path.read_text())['state'], 'rolled_back')
        path.unlink()
        self.assertNotEqual(self.assert_works_in('android', 'ios')['suit_ids'], old['suit_ids'])
        self.assertEqual(self.add()['notes'][0]['kind'], 'installed')

    def test_removal_after_the_backup_from_before_the_other_version_was_restored(self):
        """The record names rows that the databases do not have yet. The backup is how the repair is undone."""
        self.one_game_first()
        backup = {path: path.read_bytes() for path in self.root.rglob('*.db')}
        self.add()
        self.assert_works_in('android', 'ios')
        for path, data in backup.items():
            path.write_bytes(data)
        plan = management.plan_delete(self.record()['install_id'], self.root)
        self.assertTrue(plan['deletable'], plan['blocked_reasons'])
        self.assert_removed_without_a_trace()

    def test_a_clone_of_a_costume_for_one_game_works_in_both(self):
        source, = self.one_game_first()['suit_ids']
        said = []
        clone = costume_clone.clone_costume(201, source, 101, do_backup=False, log=lambda line: said.append(str(line)))
        self.assertIn('The iOS version was added to the installed costume "Dress".', said)
        receipts = [json.loads(path.read_text()) for path in (self.root / '.costume-management/receipts').glob('*.json')]
        for receipt in receipts:
            for region, languages in publisher.REGION_LANGUAGES.items():
                body = self.fx.primary(region, receipt['suit_ids'][0])
                for path in [self.root / f'assets/db/{region}/asset_{game}_{language}.db' for language in languages for game in 'ai']:
                    with closing(sqlite3.connect(path)) as db:
                        pack, = db.execute('SELECT pack_name FROM member_model WHERE asset_path=?', (body,)).fetchone()
                    self.assertEqual(unity_platforms.platform_of(self.packs / pack)[0], path.name[6])
        for receipt in sorted(receipts, key=lambda receipt: receipt['suit_ids'] != [clone]):
            self.delete(receipt)
        self.assert_stock_preserved()
        self.assertEqual({path for path in self.packs.iterdir() if path.is_file()}, set(self.stock))

    def test_a_clone_says_when_its_source_cannot_be_completed(self):
        source, = self.one_game_first()['suit_ids']
        with patch.object(costume_installed, '_convert', side_effect=unity_platforms.CannotFit('shader', name='x', A='android', B='ios')), \
                patch.object(adapter, 'stop_server'):
            job = clone_batch.Job()
            job.lang = 'ko'
            result = adapter.run_costume_clone(job, {'src_id': '201', 'costume': str(source), 'tgt_ids': [101], 'backup': False})
        self.assertRegex(result, r'\(1/1 targets\).*\nAndroid 게임에서만 쓸 수 있습니다\. "x" 셰이더는 Android 전용이라 변환할 수 없습니다\.$')
        costume_installed._hopeless.clear()

    @unittest.skipUnless(hasattr(os, 'fork'), 'Needs a process of its own')
    def test_a_process_that_ends_anywhere_leaves_a_costume_that_can_be_completed_and_removed(self):
        self.one_game_first()
        states = {path: path.read_bytes() for path in [*self.root.rglob('*.db'), *(self.root / '.costume-management').rglob('*.json')]}

        def in_the_middle():
            for connection in list(addon_store._databases.values())[:5]:
                connection.commit()
            os._exit(9)
        for stop in ('before the rows', 'in the middle', 'before the record'):
            for path, data in states.items():
                path.write_bytes(data)
            child = os.fork()
            if not child:
                try:
                    if stop == 'before the record':
                        real, calls = management.finish_versions, []
                        management.finish_versions = lambda root: os._exit(9) if len(calls) == 2 else calls.append(real(root))
                    else:
                        addon_store.commit = in_the_middle if stop == 'in the middle' else lambda: os._exit(9)
                    self.add()
                finally:
                    os._exit(1)
            self.assertEqual(os.waitstatus_to_exitcode(os.waitpid(child, 0)[1]), 9, stop)
            with self.subTest(stop):
                self.assertIn(self.add()['notes'][0]['kind'], ('added', 'installed'))
                self.assert_works_in('android', 'ios')
                plan = management.plan_delete(self.record()['install_id'], self.root)
                self.assertTrue(plan['deletable'], plan['blocked_reasons'])
        self.assert_removed_without_a_trace()


if __name__ == '__main__':
    unittest.main()
