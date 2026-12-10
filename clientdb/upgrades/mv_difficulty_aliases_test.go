package upgrades

import (
	"crypto/sha256"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"testing"
)

// The stock layout's leading columns, in its order, plus a gameplay column that the alias copies.
const mvAliasDifficultyTable = `CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY, live_id INTEGER,
	live_3d_asset_master_id INTEGER, live_difficulty_type INTEGER, unlock_pattern INTEGER, note_emit_msec INTEGER,
	autoplay_requirement_id INTEGER, skip_master_id INTEGER, difficulty_const_master_id INTEGER, is_count_target INTEGER)`

type mvAliasRow struct {
	id, live, asset, kind, unlock, emit int64
	autoplay, skip                      sql.NullInt64
	constant, counted                   int64
}

func newMVAliasFixture(t *testing.T) (string, string, *sql.DB) {
	t.Helper()
	dir := t.TempDir()
	stages := filepath.Join(dir, "stages")
	if err := os.Mkdir(stages, 0o700); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(dir, "masterdata.db")
	database := testDatabase(t, path)
	execTestSQL(t, database, mvAliasDifficultyTable,
		"CREATE TABLE m_live_difficulty_const (id INTEGER PRIMARY KEY, sp_gauge_length INTEGER)",
		"CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY, source_live_id INTEGER NOT NULL, asset_3d_id INTEGER NOT NULL, title TEXT NOT NULL)",
		// A stock song with only an Advanced chart is not an MV-only song.
		"INSERT INTO m_live_difficulty VALUES (10001301, 10001, 1000101, 30, 1, 2000, 7, 8, 10001301, 1)",
		// Susume: an old pack, only its Advanced chart.
		"INSERT INTO _elichika_mv_studio_song VALUES (93002, 10340, 9300201, 'Susume')",
		"INSERT INTO m_live_difficulty VALUES (93002301, 93002, 9300201, 30, 1, 2534, NULL, 16001, 93002301, 1)",
		"INSERT INTO m_live_difficulty_const VALUES (93002301, 6000)",
		// 0540 already carries its exact aliases.
		"INSERT INTO _elichika_mv_studio_song VALUES (93000, 10540, 9300001, '0540')",
		"INSERT INTO m_live_difficulty VALUES (93000301, 93000, 9300001, 30, 1, 2400, 5, 6, 93000301, 1)",
		"INSERT INTO m_live_difficulty VALUES (93000101, 93000, 9300001, 10, 1, 2400, NULL, NULL, 93000301, 0)",
		"INSERT INTO m_live_difficulty VALUES (93000201, 93000, 9300001, 20, 1, 2400, NULL, NULL, 93000301, 0)",
		// An MV Studio song with a real Beginner chart: its own constant and chart file.
		"INSERT INTO _elichika_mv_studio_song VALUES (93005, 10001, 9300501, 'Charted')",
		"INSERT INTO m_live_difficulty VALUES (93005301, 93005, 9300501, 30, 1, 2100, NULL, 9, 93005301, 1)",
		"INSERT INTO m_live_difficulty VALUES (93005102, 93005, 9300501, 10, 1, 2100, NULL, 9, 93005102, 1)",
		"INSERT INTO m_live_difficulty_const VALUES (93005102, 4000)",
		// A song whose Intermediate alias id already has a chart file.
		"INSERT INTO _elichika_mv_studio_song VALUES (93006, 10001, 9300601, 'Blocked')",
		"INSERT INTO m_live_difficulty VALUES (93006301, 93006, 9300601, 30, 1, 2200, NULL, 3, 93006301, 1)",
		// A registered song without its Advanced row is incomplete and left alone.
		"INSERT INTO _elichika_mv_studio_song VALUES (93007, 10001, 9300701, 'Incomplete')",
	)
	for _, chart := range []int64{93005102, 93006201} {
		if err := os.WriteFile(filepath.Join(stages, fmt.Sprintf("%d.json", chart)), []byte(fmt.Sprintf(`{"live_difficulty_id":%d}`, chart)), 0o600); err != nil {
			t.Fatal(err)
		}
	}
	return path, stages, database
}

func mvAliasRows(t *testing.T, database *sql.DB, live int64) []mvAliasRow {
	t.Helper()
	rows, err := database.Query("SELECT live_difficulty_id, live_id, live_3d_asset_master_id, live_difficulty_type, unlock_pattern, note_emit_msec, autoplay_requirement_id, skip_master_id, difficulty_const_master_id, is_count_target FROM m_live_difficulty WHERE live_id = ? ORDER BY live_difficulty_id", live)
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	result := []mvAliasRow{}
	for rows.Next() {
		var row mvAliasRow
		if err = rows.Scan(&row.id, &row.live, &row.asset, &row.kind, &row.unlock, &row.emit, &row.autoplay, &row.skip, &row.constant, &row.counted); err != nil {
			t.Fatal(err)
		}
		result = append(result, row)
	}
	if err = rows.Err(); err != nil {
		t.Fatal(err)
	}
	return result
}

func mvAliasDigest(t *testing.T, path string) [32]byte {
	t.Helper()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return sha256.Sum256(data)
}

func mvAlias(id, live, asset, kind, emit, constant int64) mvAliasRow {
	return mvAliasRow{id: id, live: live, asset: asset, kind: kind, unlock: 1, emit: emit, constant: constant}
}

func TestMVOnlyDifficultyAliasesRepairEveryChartlessSong(t *testing.T) {
	path, stages, database := newMVAliasFixture(t)
	stock := mvAliasRows(t, database, 10001)
	written, err := MVOnlyDifficultyAliases(path, stages)
	if err != nil || written != 4 {
		t.Fatalf("written %d, %v; want both Susume aliases and one free alias each of Charted and Blocked", written, err)
	}
	advanced := mvAliasRow{id: 93002301, live: 93002, asset: 9300201, kind: 30, unlock: 1, emit: 2534,
		skip: sql.NullInt64{Int64: 16001, Valid: true}, constant: 93002301, counted: 1}
	want := map[int64][]mvAliasRow{
		93002: {mvAlias(93002101, 93002, 9300201, 10, 2534, 93002301), mvAlias(93002201, 93002, 9300201, 20, 2534, 93002301), advanced},
		93000: {mvAlias(93000101, 93000, 9300001, 10, 2400, 93000301), mvAlias(93000201, 93000, 9300001, 20, 2400, 93000301),
			{id: 93000301, live: 93000, asset: 9300001, kind: 30, unlock: 1, emit: 2400, autoplay: sql.NullInt64{Int64: 5, Valid: true},
				skip: sql.NullInt64{Int64: 6, Valid: true}, constant: 93000301, counted: 1}},
		93005: {{id: 93005102, live: 93005, asset: 9300501, kind: 10, unlock: 1, emit: 2100, skip: sql.NullInt64{Int64: 9, Valid: true}, constant: 93005102, counted: 1},
			mvAlias(93005201, 93005, 9300501, 20, 2100, 93005301),
			{id: 93005301, live: 93005, asset: 9300501, kind: 30, unlock: 1, emit: 2100, skip: sql.NullInt64{Int64: 9, Valid: true}, constant: 93005301, counted: 1}},
		93006: {mvAlias(93006101, 93006, 9300601, 10, 2200, 93006301),
			{id: 93006301, live: 93006, asset: 9300601, kind: 30, unlock: 1, emit: 2200, skip: sql.NullInt64{Int64: 3, Valid: true}, constant: 93006301, counted: 1}},
		93007: {},
		10001: stock,
	}
	for live, rows := range want {
		if got := mvAliasRows(t, database, live); !reflect.DeepEqual(got, rows) {
			t.Errorf("live %d:\n got %+v\nwant %+v", live, got, rows)
		}
	}
	var constants int
	if err = database.QueryRow("SELECT COUNT(*) FROM m_live_difficulty_const WHERE id % 1000 IN (101, 201)").Scan(&constants); err != nil || constants != 0 {
		t.Fatalf("aliases must not get chart constants: %d, %v", constants, err)
	}

	// A repeated start writes nothing, so the client catalog keeps its version.
	before := mvAliasDigest(t, path)
	if written, err = MVOnlyDifficultyAliases(path, stages); err != nil || written != 0 {
		t.Fatalf("repeat wrote %d, %v", written, err)
	}
	if mvAliasDigest(t, path) != before {
		t.Fatal("a repeated start changed the masterdata file")
	}
}

func TestMVOnlyDifficultyAliasesFollowTheAdvancedRow(t *testing.T) {
	path, stages, database := newMVAliasFixture(t)
	if _, err := MVOnlyDifficultyAliases(path, stages); err != nil {
		t.Fatal(err)
	}
	execTestSQL(t, database, "UPDATE m_live_difficulty SET note_emit_msec = 3000, unlock_pattern = 4 WHERE live_difficulty_id = 93002301")
	written, err := MVOnlyDifficultyAliases(path, stages)
	if err != nil || written != 2 {
		t.Fatalf("refresh wrote %d, %v", written, err)
	}
	for _, row := range mvAliasRows(t, database, 93002)[:2] {
		if row.emit != 3000 || row.unlock != 4 || row.skip.Valid || row.autoplay.Valid || row.counted != 0 {
			t.Fatalf("stale or gameplay-enabled alias: %+v", row)
		}
	}
}

func TestMVOnlyDifficultyAliasesLeaveDatabasesWithoutSongsAlone(t *testing.T) {
	dir := t.TempDir()
	if written, err := MVOnlyDifficultyAliases(filepath.Join(dir, "missing.db"), dir); err != nil || written != 0 {
		t.Fatalf("missing DB: %d, %v", written, err)
	}
	path := filepath.Join(dir, "masterdata.db")
	database := testDatabase(t, path)
	execTestSQL(t, database, mvAliasDifficultyTable,
		"INSERT INTO m_live_difficulty VALUES (10001301, 10001, 1000101, 30, 1, 2000, NULL, NULL, 10001301, 1)")
	before := mvAliasDigest(t, path)
	if written, err := MVOnlyDifficultyAliases(path, dir); err != nil || written != 0 {
		t.Fatalf("stock DB: %d, %v", written, err)
	}
	if mvAliasDigest(t, path) != before {
		t.Fatal("a DB without MV-only songs changed")
	}
}
