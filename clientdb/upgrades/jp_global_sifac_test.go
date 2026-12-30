package upgrades

import (
	"bytes"
	"compress/gzip"
	"compress/zlib"
	"encoding/hex"
	"encoding/json"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func packedSQL(t *testing.T, text string) string {
	t.Helper()
	var packed bytes.Buffer
	writer := zlib.NewWriter(&packed)
	if _, err := writer.Write([]byte(text)); err != nil {
		t.Fatal(err)
	}
	if err := writer.Close(); err != nil {
		t.Fatal(err)
	}
	return "X'" + hex.EncodeToString(packed.Bytes()) + "'"
}

const (
	sifacPack    = "mvstudio_0123456789abcdef_0123456789ab"
	sifacJacket  = "mvstudio_fedcba9876543210_ba9876543210"
	sifacCatalog = `"live_timeline":[["asset_path","pack_name"],[["T0220","PACK"]]],
		"m_asset_pack":[["pack_name","auto_delete"],[["PACK",0],["` + sifacJacket + `",0]]],
		"m_asset_package":[["package_key","version","pack_num"],[["live:9322001","v",2],["live:1900000003","v",1]]],
		"m_asset_package_mapping":[["package_key","pack_name","file_size","metapack_name","metapack_offset","category"],
			[["live:9322001","PACK",70,null,0,0],["live:9322001","base",10,null,0,1],["live:1900000003","base",10,null,0,1],["main","` + sifacJacket + `",5,null,0,8]]]`
	sifacMaster = `"m_live":[["live_id"],[[93220]]],"m_live_3d_asset":[["id"],[[9322001]]],
		"m_live_difficulty":[["live_difficulty_id"],[[93220301]]],"m_live_difficulty_gimmick":[["id"],[[932203010]]],
		"m_live_stage":[["id"],[[1900000003]]],"_elichika_mv_studio_song":[["live_id"],[[93220]]]`
)

// sifacFixture installs one song and one stage in JP, as sifac_install.py leaves them: a slot with its own
// 3D asset, a difficulty alias and an added chart are in no record.
func sifacFixture(t *testing.T) (f japaneseContentFixture, install func()) {
	f = newJapaneseContentFixture(t)
	tables := []string{
		`CREATE TABLE m_live (live_id INTEGER NOT NULL PRIMARY KEY)`, `INSERT INTO m_live VALUES (10001)`,
		`CREATE TABLE m_live_3d_asset (id INTEGER NOT NULL PRIMARY KEY)`, `INSERT INTO m_live_3d_asset VALUES (1000101)`,
		`CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER NOT NULL PRIMARY KEY)`, `INSERT INTO m_live_difficulty VALUES (10001301)`,
		`CREATE TABLE m_live_difficulty_gimmick (id INTEGER NOT NULL PRIMARY KEY)`, `INSERT INTO m_live_difficulty_gimmick VALUES (1000649)`,
		`CREATE TABLE m_live_stage (id INTEGER NOT NULL PRIMARY KEY)`, `INSERT INTO m_live_stage VALUES (1000101)`,
		`CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY)`,
	}
	for _, path := range []string{f.jpMaster, f.glMaster} {
		db := testDatabase(t, path)
		execTestSQL(t, db, tables...)
		db.Close()
	}
	timeline := `CREATE TABLE live_timeline (asset_path TEXT NOT NULL PRIMARY KEY, pack_name TEXT NOT NULL)`
	for _, path := range append(append([]string{}, f.jpAssets...), f.glAssets...) {
		db := testDatabase(t, path)
		execTestSQL(t, db, timeline, `INSERT INTO live_timeline VALUES ('stock', 'base')`,
			`INSERT INTO m_asset_package VALUES ('main', 'stock main', 1)`,
			`INSERT INTO m_asset_package_mapping VALUES ('main', 'mainpack', 1, NULL, 0, 1)`)
		db.Close()
	}
	return f, func() {
		db := testDatabase(t, f.jpMaster)
		replace := func(text, pack string) string {
			return string(bytes.ReplaceAll([]byte(text), []byte("PACK"), []byte(pack)))
		}
		execTestSQL(t, db,
			`INSERT INTO m_live VALUES (93220)`, `INSERT INTO m_live_3d_asset VALUES (9322001), (9322002)`,
			`INSERT INTO m_live_difficulty VALUES (93220301), (93220101), (93220201), (93220401)`,
			`INSERT INTO m_live_difficulty_gimmick VALUES (932203010)`, `INSERT INTO m_live_stage VALUES (1900000003)`,
			`INSERT INTO _elichika_mv_studio_song VALUES (93220)`,
			`CREATE TABLE _elichika_sifac_song (live_id INTEGER PRIMARY KEY)`, `INSERT INTO _elichika_sifac_song VALUES (93220)`,
			`CREATE TABLE _elichika_sifac_bank (id TEXT PRIMARY KEY, snapshot BLOB NOT NULL)`,
			`INSERT INTO _elichika_sifac_bank VALUES ('x', `+packedSQL(t, `{"tables":{"masterdata.db":{`+sifacMaster+`},
				"asset_a_ja.db":{`+replace(sifacCatalog, sifacPack)+`},
				"dictionary_ja_k.db":{"m_dictionary":[["id","message"],[["elichika_mv_studio_93220","Song"]]]}}}`)+`)`,
			`CREATE TABLE _elichika_sifac_ios (token TEXT PRIMARY KEY, record BLOB NOT NULL)`,
			`INSERT INTO _elichika_sifac_ios VALUES ('t', `+packedSQL(t, `{"ios":{"asset_i_ja.db":{`+replace(sifacCatalog, sifacPack+"_i")+`}},
				"main":{"asset_a_ja":{"before":["stock main",1],"after":["counted again",2]},"asset_i_ja":{"before":["stock main",1]}}}`)+`)`)
		db.Close()
		for index, path := range f.jpAssets {
			pack := sifacPack + []string{"", "_i"}[index]
			db := testDatabase(t, path)
			execTestSQL(t, db, `INSERT INTO live_timeline VALUES ('T0220', '`+pack+`')`,
				`INSERT INTO m_asset_pack VALUES ('`+pack+`', 0), ('`+sifacJacket+`', 0)`,
				`INSERT INTO m_asset_package VALUES ('live:9322001', 'v', 2), ('live:9322002', 'v', 2), ('live:1900000003', 'v', 1)`,
				`INSERT INTO m_asset_package_mapping VALUES ('live:9322001', '`+pack+`', 70, NULL, 0, 0), ('live:9322001', 'base', 10, NULL, 0, 1),
					('live:9322002', '`+pack+`', 70, NULL, 0, 0), ('live:9322002', 'base', 10, NULL, 0, 1),
					('live:1900000003', 'base', 10, NULL, 0, 1), ('main', '`+sifacJacket+`', 5, NULL, 0, 8)`,
				`UPDATE m_asset_package SET version = 'counted again', pack_num = 2 WHERE package_key = 'main'`)
			db.Close()
		}
		db = testDatabase(t, f.jpDictionary)
		execTestSQL(t, db, `INSERT INTO m_dictionary VALUES ('elichika_mv_studio_93220', 'Song')`)
		db.Close()
	}
}

func (f japaneseContentFixture) global() []string {
	return append(append([]string{f.glMaster}, f.glAssets...), f.glDictionaries...)
}

// SIFAC songs installed in JP change no byte of GL, so GL clients download nothing.
func TestJapaneseSIFACInstallationLeavesGlobalFilesAlone(t *testing.T) {
	f, install := sifacFixture(t)
	if _, err := JapaneseContent(f.root); err != nil {
		t.Fatal(err)
	}
	before := japaneseContentSnapshot(t, f.global())
	install()
	for start := 0; start < 2; start++ {
		if report, err := JapaneseContent(f.root); err != nil || report != (JapaneseContentReport{}) {
			t.Fatalf("start %d: report=%+v err=%v", start, report, err)
		}
		assertJapaneseContentSnapshot(t, before)
	}
	fingerprint, err := jpGlobalFingerprint(f.jpMaster)
	if err != nil {
		t.Fatal(err)
	}
	db := testDatabase(t, f.glMaster)
	done, err := jpGlobalAlreadyMerged(db, f.glMaster, fingerprint)
	if err != nil || !done {
		t.Fatal("the next start would compare every row again", done, err)
	}
	// A restored GL database has another marker and is compared again.
	execTestSQL(t, db, `UPDATE elichika_jp_global_merge SET source_sha = 'older'`)
	if done, err = jpGlobalAlreadyMerged(db, f.glMaster, fingerprint); err != nil || done {
		t.Fatal("a restored database must be compared", done, err)
	}
	db.Close()
}

// The reviewed JP catalogs, which let GL leave out unused JP packs, are known beside SIFAC rows, but not
// beside any other change.
func TestReviewedJapaneseCatalogBesideASIFACInstallation(t *testing.T) {
	f, install := sifacFixture(t)
	content := map[string]string{}
	for _, path := range f.jpAssets {
		var err error
		if content[path], err = globalCatalogContentFingerprint(path); err != nil {
			t.Fatal(err)
		}
	}
	install()
	sifac, err := readJPGlobalSIFAC(f.jpMaster)
	if err != nil {
		t.Fatal(err)
	}
	check := func(path string, want bool) {
		t.Helper()
		sha, err := jpGlobalFingerprint(path)
		if err != nil {
			t.Fatal(err)
		}
		if ok, err := sifac.besideStock(path, sha, content[path]); err != nil || ok != want {
			t.Fatalf("%s: %t %v", path, ok, err)
		}
	}
	for _, path := range f.jpAssets {
		check(path, true)
		check(path, true) // from the note
		packs, err := readJPCatalogPackNames(path)
		if err != nil {
			t.Fatal(err)
		}
		for _, name := range sifac.withoutPacks(filepath.Base(path), packs) {
			if strings.HasPrefix(name, "mvstudio_") {
				t.Fatal(name)
			}
		}
		none := jpGlobalSIFAC{} // The record is gone, but not the rows.
		if ok, err := none.besideStock(path, "x", content[path]); err != nil || ok {
			t.Fatal(path, ok, err)
		}
		db := testDatabase(t, path)
		execTestSQL(t, db, `UPDATE m_asset_pack SET auto_delete = 5 WHERE pack_name = 'base'`)
		db.Close()
		check(path, false)
		check(path, false)
		// The songs are removed: the rows are the reviewed ones, the file is not.
		pack := `'` + sifacJacket + `', '` + sifacPack + `', '` + sifacPack + `_i'`
		db = testDatabase(t, path)
		execTestSQL(t, db, `UPDATE m_asset_pack SET auto_delete = (SELECT 1) WHERE pack_name = 'base'`,
			`DELETE FROM m_asset_pack WHERE pack_name IN (`+pack+`)`, `DELETE FROM live_timeline WHERE asset_path = 'T0220'`,
			`DELETE FROM m_asset_package WHERE package_key LIKE 'live:%'`,
			`DELETE FROM m_asset_package_mapping WHERE package_key LIKE 'live:%' OR pack_name IN (`+pack+`)`,
			`UPDATE m_asset_package SET version = 'stock main', pack_num = 1 WHERE package_key = 'main'`)
		db.Close()
		if ok, err := none.besideStock(path, "removed", content[path]); err != nil || !ok {
			t.Fatal(path, ok, err)
		}
	}
}

// The pinned content must be the one of the pinned files. A new globalCatalogProof needs new values.
func TestReviewedJapaneseCatalogContentMatchesItsFiles(t *testing.T) {
	root := os.Getenv("ELICHIKA_STOCK_STARTUP_MASTERDATA")
	if root == "" {
		t.Skip("set ELICHIKA_STOCK_STARTUP_MASTERDATA for initialized stock asset catalogs")
	}
	reader, err := gzip.NewReader(bytes.NewReader(globalCatalogProof))
	if err != nil {
		t.Fatal(err)
	}
	var evidence globalCatalogEvidence
	if err = json.NewDecoder(reader).Decode(&evidence); err != nil {
		t.Fatal(err)
	}
	for platform, expected := range evidence.SourceSHA256 {
		path := filepath.Join(root, "jp", "asset_"+platform+"_ja.db")
		if sha, err := jpGlobalFingerprint(path); err != nil || sha != expected {
			t.Fatal(path, sha, err)
		}
		if content, err := globalCatalogContentFingerprint(path); err != nil || content != globalCatalogSourceContent[platform] {
			t.Fatalf("globalCatalogSourceContent[%q] must be %q (%v)", platform, content, err)
		}
	}
}

// Other JP content still comes over, without the SIFAC rows beside it and without a second record.
func TestJapaneseContentBesideASIFACInstallation(t *testing.T) {
	for _, first := range []bool{true, false} { // the first start of a new server, or a later one
		f, install := sifacFixture(t)
		if !first {
			if _, err := JapaneseContent(f.root); err != nil {
				t.Fatal(err)
			}
		}
		install()
		db := testDatabase(t, f.jpMaster)
		execTestSQL(t, db, `INSERT INTO m_live VALUES (96000)`, `INSERT INTO _elichika_mv_studio_song VALUES (96000)`,
			`INSERT INTO m_live_3d_asset VALUES (9600001)`)
		db.Close()
		for _, path := range f.jpAssets {
			db = testDatabase(t, path)
			execTestSQL(t, db, `INSERT INTO m_asset_package VALUES ('live:9600001', 'v', 1)`,
				`INSERT INTO m_asset_package_mapping VALUES ('live:9600001', 'other', 7, NULL, 0, 0)`)
			db.Close()
		}
		db = testDatabase(t, f.glMaster) // GL has its own SIFAC songs.
		execTestSQL(t, db, `CREATE TABLE _elichika_sifac_bank (id TEXT PRIMARY KEY, snapshot BLOB NOT NULL)`,
			`INSERT INTO _elichika_sifac_bank VALUES ('gl', X'00')`)
		db.Close()
		if _, err := JapaneseContent(f.root); err != nil {
			t.Fatal(err)
		}
		for table, rows := range map[string][][]any{
			"m_live": {{int64(10001)}, {int64(96000)}}, "_elichika_mv_studio_song": {{int64(96000)}},
			"m_live_3d_asset": {{int64(1000101)}, {int64(9600001)}}, "m_live_difficulty": {{int64(10001301)}},
			"m_live_difficulty_gimmick": {{int64(1000649)}}, "m_live_stage": {{int64(1000101)}},
		} {
			assertJapaneseContentRows(t, f.glMaster, "SELECT * FROM "+table+" ORDER BY 1", rows)
		}
		assertJapaneseContentRows(t, f.glMaster, `SELECT id FROM _elichika_sifac_bank`, [][]any{{"gl"}})
		for _, path := range f.glAssets {
			assertJapaneseContentRows(t, path, `SELECT package_key FROM m_asset_package WHERE package_key LIKE 'live:%'`, [][]any{{"live:9600001"}})
			assertJapaneseContentRows(t, path, `SELECT package_key, pack_name FROM m_asset_package_mapping WHERE package_key LIKE 'live:%' OR package_key = 'main' ORDER BY 1, 2`,
				[][]any{{"live:9600001", "other"}, {"main", "mainpack"}})
			assertJapaneseContentRows(t, path, `SELECT version FROM m_asset_package WHERE package_key = 'main'`, [][]any{{"stock main"}})
			assertJapaneseContentRows(t, path, `SELECT count(*) FROM m_asset_pack WHERE pack_name LIKE 'mvstudio%'`, [][]any{{int64(0)}})
			assertJapaneseContentRows(t, path, `SELECT asset_path FROM live_timeline`, [][]any{{"stock"}})
		}
		for _, path := range f.glDictionaries {
			assertJapaneseContentRows(t, path, `SELECT count(*) FROM m_dictionary WHERE id LIKE 'elichika%'`, [][]any{{int64(0)}})
		}
	}
}

// A record that cannot be read refuses the merge before any write.
func TestJapaneseContentRefusesAnUnreadableSIFACRecord(t *testing.T) {
	f, _ := sifacFixture(t)
	db := testDatabase(t, f.jpMaster)
	execTestSQL(t, db, `CREATE TABLE _elichika_sifac_bank (id TEXT PRIMARY KEY, snapshot BLOB NOT NULL)`,
		`INSERT INTO _elichika_sifac_bank VALUES ('x', X'0102')`)
	db.Close()
	before := japaneseContentSnapshot(t, f.global())
	if _, err := JapaneseContent(f.root); err == nil {
		t.Fatal("an unreadable record must refuse the merge")
	}
	assertJapaneseContentSnapshot(t, before)
	if _, err := os.Stat(filepath.Join(filepath.Dir(f.glMaster), jpGlobalCheckedFile)); !os.IsNotExist(err) {
		t.Fatal(err)
	}
}
