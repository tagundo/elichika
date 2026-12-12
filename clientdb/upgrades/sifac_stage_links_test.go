package upgrades

import (
	"crypto/sha1"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"sort"
	"strings"
	"testing"

	"elichika/assetdata"
)

// A small GL install with one SIFAC MV (93580, the 0580 port's keys and packs) and a stock song
// that shares nothing with it, plus a stage library where st004 and st019 have gate-passing builds
// of 93580 and st001 has none.

const (
	linkTestLive     = 93580
	linkTestStageKey = "mvstage_c3846dfc4003c049"
	linkTestTimeline = "12bffe66"
	linkTestBody     = "ac04dffe"
	linkTestStage    = "mvstudio_6d4e4505ec0d48f1_2b5576671960"
	linkTestLine     = "mvstudio_a6cd98219c25264e_33d61e34a347"
	linkTestBodyPack = "mvstudio_351983d5d0988c4e_abbd050e0ebd"
)

var linkTestReceipt = sifacTestSHA("own stage catalog 93580")

func sifacTestSHA(text string) string {
	sum := sha256.Sum256([]byte(text))
	return hex.EncodeToString(sum[:])
}

func sifacTestVersion(entries map[string]int64) string {
	names := make([]string, 0, len(entries))
	for name := range entries {
		names = append(names, name)
	}
	sort.Strings(names)
	digest := sha1.New()
	for _, name := range names {
		fmt.Fprintf(digest, "%s\x00%d\n", name, entries[name])
	}
	return hex.EncodeToString(digest.Sum(nil))
}

func sifacTestExec(t *testing.T, path string, statements ...string) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for _, statement := range statements {
		if _, err := db.Exec(statement); err != nil {
			t.Fatalf("%s: %v", statement, err)
		}
	}
}

var sifacTestLive9358001 = map[string]int64{"delkx5": 1401125, linkTestStage: 34451786, linkTestBodyPack: 7926101, linkTestLine: 2351883}
var sifacTestLive1900093580 = map[string]int64{"20xv34": 468999, "2l3f4e": 9192924, "5dr8om": 1104736, linkTestStage: 34451786}

func sifacTestCatalog(t *testing.T, path string, android bool) {
	t.Helper()
	statements := []string{
		"CREATE TABLE stage (asset_path TEXT PRIMARY KEY, pack_name TEXT NOT NULL, head INTEGER NOT NULL, size INTEGER NOT NULL, key1 INTEGER NOT NULL, key2 INTEGER NOT NULL)",
		"CREATE TABLE stage_dependency (asset_path TEXT NOT NULL, dependency TEXT NOT NULL, PRIMARY KEY (asset_path, dependency))",
		"CREATE TABLE live_timeline (asset_path TEXT PRIMARY KEY, pack_name TEXT NOT NULL, head INTEGER NOT NULL, size INTEGER NOT NULL, key1 INTEGER NOT NULL, key2 INTEGER NOT NULL)",
		"CREATE TABLE live_timeline_dependency (asset_path TEXT NOT NULL, dependency TEXT NOT NULL, PRIMARY KEY (asset_path, dependency))",
		"CREATE TABLE m_asset_pack (pack_name TEXT PRIMARY KEY, auto_delete INTEGER NOT NULL)",
		"CREATE TABLE m_asset_package (package_key TEXT PRIMARY KEY, version TEXT NOT NULL, pack_num INTEGER NOT NULL)",
		"CREATE TABLE m_asset_package_mapping (package_key TEXT NOT NULL, pack_name TEXT NOT NULL, file_size INTEGER NOT NULL, metapack_name TEXT, metapack_offset INTEGER NOT NULL, category INTEGER NOT NULL, PRIMARY KEY (package_key, pack_name))",
		"CREATE TABLE m_asset_sound (sheet_name TEXT PRIMARY KEY, acb_pack_name TEXT, awb_pack_name TEXT)",
		// A stock song that shares nothing with the MV.
		"INSERT INTO stage VALUES ('§a1', 'stk001', 0, 100, 5, 6)",
		"INSERT INTO stage_dependency VALUES ('§a1', '§?D#')",
		"INSERT INTO live_timeline VALUES ('4xjg', 'stk002', 10, 200, 7, 8)",
		"INSERT INTO m_asset_pack VALUES ('stk001', 1), ('stk002', 1)",
		"INSERT INTO m_asset_package VALUES ('live:10001', '" + sifacTestVersion(map[string]int64{"stk001": 100, "stk002": 200}) + "', 2)",
		"INSERT INTO m_asset_package_mapping VALUES ('live:10001', 'stk001', 100, NULL, 0, 0), ('live:10001', 'stk002', 200, NULL, 0, 0)",
		"INSERT INTO m_asset_sound VALUES ('music_90580', 'mvstudio_146f0f9fcdd00bc9_6987d718da61', 'mvstudio_020cd8833b53c964_379e617813d4')",
	}
	if android {
		statements = append(statements,
			"INSERT INTO stage VALUES ('"+linkTestStageKey+"', '"+linkTestStage+"', 0, 34451786, 0, 0)",
			"INSERT INTO stage_dependency VALUES ('"+linkTestStageKey+"', '§?D#'), ('"+linkTestStageKey+"', '§_3'), ('"+linkTestStageKey+"', '§gn')",
			"INSERT INTO live_timeline VALUES ('"+linkTestTimeline+"', '"+linkTestLine+"', 0, 2351883, 0, 0), ('"+linkTestBody+"', '"+linkTestBodyPack+"', 0, 7926101, 0, 0)",
			"INSERT INTO live_timeline_dependency VALUES ('"+linkTestTimeline+"', '"+linkTestBody+"'), ('"+linkTestTimeline+"', '§Vr')",
			"INSERT INTO m_asset_pack VALUES ('"+linkTestStage+"', 0), ('"+linkTestLine+"', 0), ('"+linkTestBodyPack+"', 0)",
			"INSERT INTO m_asset_package VALUES ('live:9358001', '"+sifacTestVersion(sifacTestLive9358001)+"', 4), ('live:1900093580', '"+sifacTestVersion(sifacTestLive1900093580)+"', 4)",
		)
		for _, pkg := range []struct {
			key   string
			packs map[string]int64
		}{{"live:9358001", sifacTestLive9358001}, {"live:1900093580", sifacTestLive1900093580}} {
			for name, size := range pkg.packs {
				statements = append(statements, fmt.Sprintf("INSERT INTO m_asset_package_mapping VALUES ('%s', '%s', %d, NULL, 0, 0)", pkg.key, name, size))
			}
		}
	} else {
		// iOS keeps the donor's stock stage and Timeline under the same keys.
		statements = append(statements,
			"INSERT INTO stage VALUES ('"+linkTestStageKey+"', '8r35o2', 1000, 2000, -11, 22)",
			"INSERT INTO live_timeline VALUES ('"+linkTestTimeline+"', '4xjg4s', 1102071, 300601, -1835199623, -1640293824)")
	}
	sifacTestExec(t, path, statements...)
}

func sifacTestInstall(t *testing.T) string {
	t.Helper()
	dir := t.TempDir()
	sifacTestExec(t, filepath.Join(dir, "masterdata.db"),
		"CREATE TABLE _elichika_mv_song_pack_receipt (live_id INTEGER PRIMARY KEY, digest TEXT NOT NULL)",
		"CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY, source_live_id INTEGER NOT NULL, asset_3d_id INTEGER NOT NULL, title TEXT NOT NULL)",
		"CREATE TABLE m_live_mv (live_id INTEGER, live_stage_master_id INTEGER, position INTEGER, live_3d_asset_master_id INTEGER, PRIMARY KEY (live_id, live_stage_master_id))",
		"CREATE TABLE m_live_3d_asset (id INTEGER PRIMARY KEY, timeline TEXT, live_stage_master_id INTEGER, stage_effect_asset_path TEXT)",
		"CREATE TABLE m_live_stage (id INTEGER PRIMARY KEY, stage_model_asset_path TEXT, scene_name TEXT)",
		"INSERT INTO _elichika_mv_song_pack_receipt VALUES (93580, '"+linkTestReceipt+"')",
		"INSERT INTO _elichika_mv_studio_song VALUES (93580, 12035, 9358001, 'Koi no Signal Rin Rin Rin! (SIFAC 0580)')",
		"INSERT INTO m_live_mv VALUES (93580, 1000601, 1, 9358001), (10001, 1000601, 1, 1000101)",
		"INSERT INTO m_live_3d_asset VALUES (9358001, '12bffe66', 1900093580, '`fg'), (1000101, '4xjg', 1000601, '`fg')",
		"INSERT INTO m_live_stage VALUES (1900093580, '"+linkTestStageKey+"', 'bg0006_01_s1'), (1000601, '§a1', 'bg0006_01_s1')",
	)
	sifacTestCatalog(t, filepath.Join(dir, "asset_a_en.db"), true)
	sifacTestCatalog(t, filepath.Join(dir, "asset_a_ko.db"), true)
	sifacTestCatalog(t, filepath.Join(dir, "asset_i_en.db"), false)
	return dir
}

type sifacTestSong struct {
	live   int64
	base   string
	assets [][]any
}

func sifacTestStage(t *testing.T, id string, songs []sifacTestSong, stale bool) assetdata.SIFACStage {
	t.Helper()
	sha := sifacTestSHA("stage " + id)
	stage := assetdata.SIFACStage{ID: id, Source: id + "_test", Version: 1, Platform: "android",
		PackName: assetdata.SIFACStagePackName(id, 1, sha), Size: 1000, SHA256: sha}
	stage.File = stage.PackName + ".bin"
	if songs == nil {
		return stage
	}
	built := sha
	if stale {
		built = sifacTestSHA("older " + id)
	}
	var entries []map[string]any
	for _, song := range songs {
		entries = append(entries, map[string]any{"live_id": song.live, "base": song.base,
			"gates": sifacTestSHA("gates " + id), "assets": song.assets})
	}
	link, err := json.Marshal(map[string]any{"format": assetdata.SIFACStageLinkFormat, "stage_sha256": built, "songs": entries})
	if err != nil {
		t.Fatal(err)
	}
	stage.Link = link
	if _, ok, _, err := assetdata.ParseSIFACStageLink(stage); !ok || err != nil {
		t.Fatalf("test link for %s: %v %v", id, ok, err)
	}
	return stage
}

func sifacTestPair(id string, base string, bodyToo bool) sifacTestSong {
	assets := [][]any{
		{"live_timeline", linkTestTimeline, linkTestLine, 2351883, sifacTestSHA(id + " timeline"), 2400000 + len(id), []string{linkTestBody, "§Vr", "§" + id}},
		{"stage", linkTestStageKey, linkTestStage, 34451786, sifacTestSHA(id + " stage"), 33000000 + len(id), []string{"§?D#", "§" + id + "x"}},
	}
	if bodyToo {
		assets = [][]any{assets[0], {"live_timeline", linkTestBody, linkTestBodyPack, 7926101, sifacTestSHA(id + " body"), 7900000, []string{}}, assets[1]}
	}
	return sifacTestSong{live: linkTestLive, base: base, assets: assets}
}

func sifacTestLibrary(t *testing.T, stages ...assetdata.SIFACStage) assetdata.SIFACStageLibrary {
	return assetdata.SIFACStageLibrary{Schema: 1, GitHubReleaseTag: "sifac-stages", Stages: stages}
}

func sifacTestDefaultLibrary(t *testing.T) assetdata.SIFACStageLibrary {
	return sifacTestLibrary(t,
		sifacTestStage(t, "st001", nil, false),
		sifacTestStage(t, "st004", []sifacTestSong{sifacTestPair("st004", linkTestReceipt, false)}, false),
		sifacTestStage(t, "st019", []sifacTestSong{sifacTestPair("st019", linkTestReceipt, true)}, false))
}

func sifacTestChoose(t *testing.T, dir string, choices SIFACStageChoices) string {
	t.Helper()
	path := filepath.Join(dir, "choices", SIFACStageChoicesFile)
	if err := os.MkdirAll(filepath.Dir(path), 0o700); err != nil {
		t.Fatal(err)
	}
	if err := WriteSIFACStageChoices(path, choices); err != nil {
		t.Fatal(err)
	}
	return path
}

func sifacTestHashes(t *testing.T, dir string) map[string]string {
	t.Helper()
	hashes := map[string]string{}
	entries, err := os.ReadDir(dir)
	if err != nil {
		t.Fatal(err)
	}
	for _, entry := range entries {
		if entry.IsDir() {
			continue
		}
		data, err := os.ReadFile(filepath.Join(dir, entry.Name()))
		if err != nil {
			t.Fatal(err)
		}
		hashes[entry.Name()] = sifacTestSHA(string(data))
	}
	return hashes
}

// sifacTestDump is every row of every table, sorted: the logical content of a catalog.
func sifacTestDump(t *testing.T, path string, skip ...string) map[string][]string {
	t.Helper()
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	tables, err := jpGlobalTables(db, "main")
	if err != nil {
		t.Fatal(err)
	}
	dump := map[string][]string{}
	for table := range tables {
		if strings.HasPrefix(table, "sqlite_") || sifacTestContains(skip, table) {
			continue
		}
		rows, err := db.Query("SELECT * FROM " + quoteJPGlobalIdentifier(table))
		if err != nil {
			t.Fatal(err)
		}
		columns, _ := rows.Columns()
		var lines []string
		for rows.Next() {
			values := make([]any, len(columns))
			pointers := make([]any, len(columns))
			for index := range values {
				pointers[index] = &values[index]
			}
			if err := rows.Scan(pointers...); err != nil {
				t.Fatal(err)
			}
			lines = append(lines, fmt.Sprintf("%#v", values))
		}
		rows.Close()
		sort.Strings(lines)
		dump[table] = lines
	}
	return dump
}

func sifacTestContains(values []string, value string) bool {
	for _, item := range values {
		if item == value {
			return true
		}
	}
	return false
}

func sifacTestRow(t *testing.T, path, query string, args ...any) []any {
	t.Helper()
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	rows, err := db.Query(query, args...)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	columns, _ := rows.Columns()
	var out []any
	for rows.Next() {
		values := make([]any, len(columns))
		pointers := make([]any, len(columns))
		for index := range values {
			pointers[index] = &values[index]
		}
		if err := rows.Scan(pointers...); err != nil {
			t.Fatal(err)
		}
		out = append(out, values...)
	}
	return out
}

func sifacTestDependencies(t *testing.T, path, table, key string) []string {
	t.Helper()
	var out []string
	for _, value := range sifacTestRow(t, path, "SELECT dependency FROM "+table+" WHERE asset_path = ? ORDER BY dependency", key) {
		out = append(out, value.(string))
	}
	return out
}

// sifacTestExpectSwapped checks one Android catalog against the link of one stage.
func sifacTestExpectSwapped(t *testing.T, path string, song sifacTestSong, stageID string) {
	t.Helper()
	live9358001 := map[string]int64{"delkx5": 1401125}
	live1900093580 := map[string]int64{"20xv34": 468999, "2l3f4e": 9192924, "5dr8om": 1104736}
	swapped := map[string]bool{}
	for _, asset := range song.assets {
		table, key, from := asset[0].(string), asset[1].(string), asset[2].(string)
		sha, size := asset[4].(string), int64(asset[5].(int))
		name := assetdata.SIFACStageLinkPackName(stageID, song.live, sha)
		swapped[from] = true
		got := sifacTestRow(t, path, "SELECT pack_name, head, size, key1, key2 FROM "+table+" WHERE asset_path = ?", key)
		if want := []any{name, int64(0), size, int64(0), int64(0)}; !reflect.DeepEqual(got, want) {
			t.Fatalf("%s %s %s = %v, want %v", filepath.Base(path), table, key, got, want)
		}
		if deps := sifacTestDependencies(t, path, table+"_dependency", key); !reflect.DeepEqual(deps, asset[6]) && !(len(deps) == 0 && len(asset[6].([]string)) == 0) {
			t.Fatalf("%s %s dependencies %v, want %v", filepath.Base(path), key, deps, asset[6])
		}
		if got := sifacTestRow(t, path, "SELECT auto_delete FROM m_asset_pack WHERE pack_name = ?", name); !reflect.DeepEqual(got, []any{int64(0)}) {
			t.Fatalf("m_asset_pack %s = %v", name, got)
		}
		if got := sifacTestRow(t, path, "SELECT 1 FROM m_asset_pack WHERE pack_name = ?", from); len(got) != 0 {
			t.Fatalf("m_asset_pack still names %s", from)
		}
		live9358001[name] = size
		if table == "stage" {
			live1900093580[name] = size
		}
	}
	for name, size := range sifacTestLive9358001 {
		if !swapped[name] {
			live9358001[name] = size
		}
	}
	for key, packs := range map[string]map[string]int64{"live:9358001": live9358001, "live:1900093580": live1900093580} {
		got := sifacTestRow(t, path, "SELECT version, pack_num FROM m_asset_package WHERE package_key = ?", key)
		if want := []any{sifacTestVersion(packs), int64(len(packs))}; !reflect.DeepEqual(got, want) {
			t.Fatalf("%s %s header %v, want %v", filepath.Base(path), key, got, want)
		}
		rows := sifacTestRow(t, path, "SELECT pack_name, file_size, metapack_name, metapack_offset FROM m_asset_package_mapping WHERE package_key = ? ORDER BY pack_name", key)
		if len(rows) != 4*len(packs) {
			t.Fatalf("%s %s mappings %v", filepath.Base(path), key, rows)
		}
		for index := 0; index < len(rows); index += 4 {
			if packs[rows[index].(string)] != rows[index+1].(int64) || rows[index+2] != nil || rows[index+3] != int64(0) {
				t.Fatalf("%s %s mapping %v", filepath.Base(path), key, rows[index:index+4])
			}
		}
	}
}

func TestSIFACStageLinksNothingToDoWritesNothing(t *testing.T) {
	dir := sifacTestInstall(t)
	before := sifacTestHashes(t, dir)
	library := sifacTestDefaultLibrary(t)
	// No choice file at all, then an empty one: nothing is opened for writing.
	for _, path := range []string{filepath.Join(dir, "missing", SIFACStageChoicesFile), sifacTestChoose(t, dir, SIFACStageChoices{})} {
		report, err := SIFACStageLinks(dir, path, library)
		if err != nil || !reflect.DeepEqual(report, SIFACStageLinkReport{}) {
			t.Fatalf("report %+v, %v", report, err)
		}
		if after := sifacTestHashes(t, dir); !reflect.DeepEqual(after, before) {
			t.Fatal("a start without choices changed a database file")
		}
	}
	// A missing masterdata is no error.
	if report, err := SIFACStageLinks(t.TempDir(), "", library); err != nil || report.Applied != 0 {
		t.Fatalf("empty GL folder: %+v %v", report, err)
	}
}

// The swap between two stages: own -> st004 -> st019 -> own.
func TestSIFACStageLinksSwapBetweenTwoStagesAndBack(t *testing.T) {
	dir := sifacTestInstall(t)
	library := sifacTestDefaultLibrary(t)
	en, ko, ios, master := filepath.Join(dir, "asset_a_en.db"), filepath.Join(dir, "asset_a_ko.db"), filepath.Join(dir, "asset_i_en.db"), filepath.Join(dir, "masterdata.db")
	original := map[string]map[string][]string{}
	for _, path := range []string{en, ko, ios, master} {
		original[path] = sifacTestDump(t, path)
	}
	iosHash := sifacTestHashes(t, dir)["asset_i_en.db"]

	choices := sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"})
	report, err := SIFACStageLinks(dir, choices, library)
	if err != nil || report.Applied != 1 || report.Restored != 0 || len(report.Notes) != 0 {
		t.Fatalf("st004: %+v %v", report, err)
	}
	st004 := sifacTestPair("st004", linkTestReceipt, false)
	for _, path := range []string{en, ko} {
		sifacTestExpectSwapped(t, path, st004, "st004")
		// The body Timeline is not in the st004 link: it keeps the song's own pack.
		if got := sifacTestRow(t, path, "SELECT pack_name FROM live_timeline WHERE asset_path = ?", linkTestBody); !reflect.DeepEqual(got, []any{linkTestBodyPack}) {
			t.Fatalf("body Timeline %v", got)
		}
	}
	if sifacTestHashes(t, dir)["asset_i_en.db"] != iosHash {
		t.Fatal("the iOS catalog changed")
	}
	if !reflect.DeepEqual(sifacTestDump(t, master, sifacStageAppliedTable), original[master]) {
		t.Fatal("masterdata game rows changed")
	}
	if got := sifacTestRow(t, master, "SELECT stage_id FROM "+sifacStageAppliedTable+" WHERE live_id = ?", linkTestLive); !reflect.DeepEqual(got, []any{"st004"}) {
		t.Fatalf("applied %v", got)
	}

	// The same choice again: already in place, nothing is written.
	settled := sifacTestHashes(t, dir)
	if report, err := SIFACStageLinks(dir, choices, library); err != nil || report.Applied+report.Restored != 0 {
		t.Fatalf("second start: %+v %v", report, err)
	}
	if !reflect.DeepEqual(sifacTestHashes(t, dir), settled) {
		t.Fatal("a start with the choice already applied changed a database file")
	}

	// st004 -> st019 in one start: the st004 rows go back, then st019's (with the body Timeline).
	choices = sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st019"})
	report, err = SIFACStageLinks(dir, choices, library)
	if err != nil || report.Applied != 1 || report.Restored != 1 {
		t.Fatalf("st019: %+v %v", report, err)
	}
	for _, path := range []string{en, ko} {
		sifacTestExpectSwapped(t, path, sifacTestPair("st019", linkTestReceipt, true), "st019")
		for _, asset := range st004.assets {
			name := assetdata.SIFACStageLinkPackName("st004", linkTestLive, asset[4].(string))
			if got := sifacTestRow(t, path, "SELECT 1 FROM m_asset_package_mapping WHERE pack_name = ? UNION ALL SELECT 1 FROM m_asset_pack WHERE pack_name = ?", name, name); len(got) != 0 {
				t.Fatalf("st004 file %s is still named", name)
			}
		}
	}

	// Back to the song's own stage: every row is exactly as installed.
	choices = sifacTestChoose(t, dir, SIFACStageChoices{})
	report, err = SIFACStageLinks(dir, choices, library)
	if err != nil || report.Applied != 0 || report.Restored != 1 {
		t.Fatalf("own stage: %+v %v", report, err)
	}
	for _, path := range []string{en, ko, ios} {
		if !reflect.DeepEqual(sifacTestDump(t, path), original[path]) {
			t.Fatalf("%s differs from the install after the swaps", filepath.Base(path))
		}
	}
	if !reflect.DeepEqual(sifacTestDump(t, master, sifacStageAppliedTable), original[master]) ||
		len(sifacTestRow(t, master, "SELECT * FROM "+sifacStageAppliedTable)) != 0 {
		t.Fatal("masterdata is not back to the install")
	}
}

// A pair without a gate pass is never listed in a link: choosing it changes nothing.
func TestSIFACStageLinksRefusesAPairWithoutGatePass(t *testing.T) {
	dir := sifacTestInstall(t)
	before := sifacTestHashes(t, dir)
	library := sifacTestDefaultLibrary(t)
	stale := sifacTestLibrary(t, sifacTestStage(t, "st004", []sifacTestSong{sifacTestPair("st004", linkTestReceipt, false)}, true))
	for name, test := range map[string]struct {
		library assetdata.SIFACStageLibrary
		stage   string
	}{"no link": {library, "st001"}, "unknown stage": {library, "st099"}, "stale link": {stale, "st004"}} {
		report, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: test.stage}), test.library)
		if err != nil || report.Applied != 0 || len(report.Notes) != 1 || !strings.Contains(report.Notes[0], "no gate-passing build") {
			t.Fatalf("%s: %+v %v", name, report, err)
		}
		after := sifacTestHashes(t, dir)
		delete(after, "choices")
		if !reflect.DeepEqual(after, before) {
			t.Fatalf("%s: a choice without a gate-passing build changed a database file", name)
		}
	}
	// The admin page does not offer it either.
	offers, _, err := SIFACStageOffers(dir, library)
	if err != nil || len(offers) != 1 || !reflect.DeepEqual(offers[0].Stages, []string{"st004", "st019"}) || offers[0].Title == "" {
		t.Fatalf("offers %+v %v", offers, err)
	}
}

func TestSIFACStageLinksRefusesAnotherInstalledVersion(t *testing.T) {
	dir := sifacTestInstall(t)
	en := filepath.Join(dir, "asset_a_en.db")
	original := sifacTestDump(t, en)
	library := sifacTestLibrary(t, sifacTestStage(t, "st004", []sifacTestSong{sifacTestPair("st004", sifacTestSHA("older install"), false)}, false))
	report, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"}), library)
	if err != nil || report.Applied != 0 || len(report.Notes) != 1 || !strings.Contains(report.Notes[0], "another version") {
		t.Fatalf("%+v %v", report, err)
	}
	if !reflect.DeepEqual(sifacTestDump(t, en), original) {
		t.Fatal("a refused swap changed the catalog")
	}
	offers, _, err := SIFACStageOffers(dir, library)
	if err != nil || len(offers) != 1 || len(offers[0].Stages) != 0 || !reflect.DeepEqual(offers[0].Other, []string{"st004"}) {
		t.Fatalf("offers %+v %v", offers, err)
	}
}

func TestSIFACStageLinksRefusesAPackSharedOutsideTheSong(t *testing.T) {
	dir := sifacTestInstall(t)
	sifacTestExec(t, filepath.Join(dir, "asset_a_ko.db"),
		"INSERT INTO m_asset_package_mapping VALUES ('main', '"+linkTestStage+"', 34451786, NULL, 0, 0)")
	en, ko := filepath.Join(dir, "asset_a_en.db"), filepath.Join(dir, "asset_a_ko.db")
	originalEN, originalKO := sifacTestDump(t, en), sifacTestDump(t, ko)
	report, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"}), sifacTestDefaultLibrary(t))
	if err != nil || report.Applied != 0 || len(report.Notes) != 1 || !strings.Contains(report.Notes[0], "also used by m_asset_package_mapping main") {
		t.Fatalf("%+v %v", report, err)
	}
	// One catalog refused: neither catalog changed.
	if !reflect.DeepEqual(sifacTestDump(t, en), originalEN) || !reflect.DeepEqual(sifacTestDump(t, ko), originalKO) {
		t.Fatal("a refused swap changed a catalog")
	}
}

func TestSIFACStageLinksKeepsRowsThatChangedAfterTheSwap(t *testing.T) {
	dir := sifacTestInstall(t)
	library := sifacTestDefaultLibrary(t)
	if _, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"}), library); err != nil {
		t.Fatal(err)
	}
	en := filepath.Join(dir, "asset_a_en.db")
	sifacTestExec(t, en, "UPDATE stage SET size = size + 1 WHERE asset_path = '"+linkTestStageKey+"'")
	changed := sifacTestDump(t, en)
	report, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{}), library)
	if err != nil || report.Restored != 0 || len(report.Notes) != 1 || !strings.Contains(report.Notes[0], "keeps st004") {
		t.Fatalf("%+v %v", report, err)
	}
	if !reflect.DeepEqual(sifacTestDump(t, en), changed) {
		t.Fatal("rows that changed after the swap were overwritten")
	}
	if got := sifacTestRow(t, filepath.Join(dir, "masterdata.db"), "SELECT stage_id FROM "+sifacStageAppliedTable); !reflect.DeepEqual(got, []any{"st004"}) {
		t.Fatalf("the swap record was dropped: %v", got)
	}
}

// A new link version (other files for the same pair) is rebound at the next start.
func TestSIFACStageLinksRebindsChangedLinkFiles(t *testing.T) {
	dir := sifacTestInstall(t)
	choices := sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"})
	if _, err := SIFACStageLinks(dir, choices, sifacTestDefaultLibrary(t)); err != nil {
		t.Fatal(err)
	}
	rebuilt := sifacTestPair("st004 v2", linkTestReceipt, false)
	stage := sifacTestStage(t, "st004", []sifacTestSong{rebuilt}, false)
	report, err := SIFACStageLinks(dir, choices, sifacTestLibrary(t, stage))
	if err != nil || report.Applied != 1 || report.Restored != 1 {
		t.Fatalf("%+v %v", report, err)
	}
	sifacTestExpectSwapped(t, filepath.Join(dir, "asset_a_en.db"), rebuilt, "st004")
}

func TestSIFACStageLinksRefusesWithoutRollbackJournal(t *testing.T) {
	dir := sifacTestInstall(t)
	sifacTestExec(t, filepath.Join(dir, "asset_a_en.db"), "PRAGMA journal_mode=WAL")
	original := sifacTestDump(t, filepath.Join(dir, "asset_a_ko.db"))
	_, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"}), sifacTestDefaultLibrary(t))
	if err == nil || !strings.Contains(err.Error(), "rollback journal") {
		t.Fatalf("WAL catalog: %v", err)
	}
	if !reflect.DeepEqual(sifacTestDump(t, filepath.Join(dir, "asset_a_ko.db")), original) {
		t.Fatal("a refused start changed a catalog")
	}
}

func TestSIFACStageChoicesFile(t *testing.T) {
	dir := t.TempDir()
	path := filepath.Join(dir, SIFACStageChoicesFile)
	want := SIFACStageChoices{93580: "st004", 93220: "st1010"}
	if err := WriteSIFACStageChoices(path, want); err != nil {
		t.Fatal(err)
	}
	if got, err := ReadSIFACStageChoices(path); err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("round trip %v %v", got, err)
	}
	if err := WriteSIFACStageChoices(path, SIFACStageChoices{1: "st004"}); err == nil {
		t.Fatal("a stock song id was saved")
	}
	for name, text := range map[string]string{
		"schema":       `{"schema":"x","songs":{}}`,
		"unknown":      `{"schema":"elichika.sifac-stage-choices/1","songs":{},"extra":1}`,
		"live":         `{"schema":"elichika.sifac-stage-choices/1","songs":{"093580":"st004"}}`,
		"stage":        `{"schema":"elichika.sifac-stage-choices/1","songs":{"93580":"sifacstage_st004"}}`,
		"not json":     `{`,
		"stage number": `{"schema":"elichika.sifac-stage-choices/1","songs":{"93580":4}}`,
	} {
		if err := os.WriteFile(path, []byte(text), 0o600); err != nil {
			t.Fatal(err)
		}
		if _, err := ReadSIFACStageChoices(path); err == nil {
			t.Fatalf("%s: accepted %s", name, text)
		}
	}
	// A damaged choice file changes nothing, so it never undoes a swap by itself.
	install := sifacTestInstall(t)
	before := sifacTestHashes(t, install)
	if _, err := SIFACStageLinks(install, path, sifacTestDefaultLibrary(t)); err == nil {
		t.Fatal("a damaged choice file was accepted")
	}
	if !reflect.DeepEqual(sifacTestHashes(t, install), before) {
		t.Fatal("a damaged choice file changed a database")
	}
}
