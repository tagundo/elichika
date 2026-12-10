package clientdb

import (
	"database/sql"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"elichika/config"
	_ "modernc.org/sqlite"
)

// A server start repairs MV-only songs installed before their chartless Beginner and Intermediate
// aliases existed, before the client masterdata is published.
func TestDatabaseInitAddsMVOnlyDifficultyAliases(t *testing.T) {
	root := t.TempDir()
	oldAssetPath := config.AssetPath
	config.AssetPath = root + string(os.PathSeparator)
	t.Cleanup(func() { config.AssetPath = oldAssetPath })
	gl := filepath.Join(root, "db", "gl")
	if err := os.MkdirAll(gl, 0o700); err != nil {
		t.Fatal(err)
	}
	database, err := sql.Open("sqlite", filepath.Join(gl, "masterdata.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer database.Close()
	for _, statement := range []string{
		`CREATE TABLE m_live_difficulty (live_difficulty_id INTEGER PRIMARY KEY, live_id INTEGER, live_difficulty_type INTEGER,
			autoplay_requirement_id INTEGER, skip_master_id INTEGER, difficulty_const_master_id INTEGER, is_count_target INTEGER)`,
		"CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY, source_live_id INTEGER NOT NULL, asset_3d_id INTEGER NOT NULL, title TEXT NOT NULL)",
		"INSERT INTO _elichika_mv_studio_song VALUES (93002, 10340, 9300201, 'Susume')",
		"INSERT INTO m_live_difficulty VALUES (93002301, 93002, 30, NULL, 16001, 93002301, 1)",
	} {
		if _, err = database.Exec(statement); err != nil {
			t.Fatal(err)
		}
	}

	databaseInit()

	rows, err := database.Query("SELECT live_difficulty_id, live_difficulty_type, skip_master_id IS NULL, is_count_target FROM m_live_difficulty ORDER BY live_difficulty_id")
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	var got [][4]int64
	for rows.Next() {
		var row [4]int64
		if err = rows.Scan(&row[0], &row[1], &row[2], &row[3]); err != nil {
			t.Fatal(err)
		}
		got = append(got, row)
	}
	want := [][4]int64{{93002101, 10, 1, 0}, {93002201, 20, 1, 0}, {93002301, 30, 0, 1}}
	if err = rows.Err(); err != nil || !reflect.DeepEqual(got, want) {
		t.Fatalf("difficulties %v, %v; want %v", got, err, want)
	}
}
