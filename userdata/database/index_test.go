package database_test

import (
	"elichika/tests/gametest"
	"elichika/userdata/database"

	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"xorm.io/xorm"
)

func openDatabase(t *testing.T) *xorm.Engine {
	t.Helper()
	engine, err := xorm.NewEngine("sqlite", filepath.Join(t.TempDir(), "userdata.db"))
	if err != nil {
		t.Fatal(err)
	}
	engine.SetMaxOpenConns(1)
	t.Cleanup(func() { engine.Close() })
	return engine
}

func query(t *testing.T, engine *xorm.Engine, sql string) []map[string]string {
	t.Helper()
	rows, err := engine.QueryString(sql)
	if err != nil {
		t.Fatal(sql, ": ", err)
	}
	return rows
}

func expectIndexesAreUsed(t *testing.T, engine *xorm.Engine) {
	t.Helper()
	for table, conditions := range map[string][]string{
		"u_content":                       {"user_id = 1", "user_id = 1 AND content_type = 2 AND content_id = 3"},
		"u_card_training_tree_cell":       {"user_id = 1", "user_id = 1 AND card_master_id = 2"},
		"u_event_mining_music_best_score": {"user_id = 1", "user_id = 1 AND live_id = 2 AND live_difficulty_id = 3 AND score = 4"},
	} {
		for _, condition := range conditions {
			plan := fmt.Sprint(query(t, engine, "EXPLAIN QUERY PLAN SELECT * FROM "+table+" WHERE "+condition))
			if !strings.Contains(plan, "USING INDEX i_"+table) {
				t.Errorf("%s WHERE %s reads the whole table: %s", table, condition, plan)
			}
		}
	}
	plan := fmt.Sprint(query(t, engine, "EXPLAIN QUERY PLAN SELECT * FROM u_content WHERE user_id = 1 AND content_type = 2 AND content_id = 3"))
	if !strings.Contains(plan, "content_id=?") {
		t.Error("the item is not found by its id: ", plan)
	}
}

func TestNewDatabaseHasIndexes(t *testing.T) {
	engine := openDatabase(t)
	database.InitTables(engine)
	expectIndexesAreUsed(t, engine)
}

func TestExistingDatabaseGetsIndexesAndKeepsItsRows(t *testing.T) {
	engine := openDatabase(t)
	rows := map[string]string{
		// twice the same item, which a unique index would refuse
		"u_content":                       "(1, 2, 3, 10), (1, 2, 3, 10), (2, 2, 3, 5)",
		"u_card_training_tree_cell":       "(1, 100011001, 7, 1000), (1, 100011001, 7, 1000), (1, 100011001, 2, 1000)",
		"u_event_mining_music_best_score": "(1, 10001, 10001101, 500), (1, 10001, 10001101, 500)",
	}
	contents := map[string][]map[string]string{}
	for table, values := range rows {
		session := engine.NewSession()
		database.InitTable(session, table, database.UserDataTableNameToInterface[table])
		session.Close()
		if _, err := engine.Exec("INSERT INTO " + table + " VALUES " + values); err != nil {
			t.Fatal(err)
		}
		contents[table] = query(t, engine, "SELECT rowid, * FROM "+table)
	}
	if count := len(query(t, engine, "SELECT name FROM sqlite_master WHERE type = 'index'")); count != 0 {
		t.Fatalf("the old database already has %d indexes", count)
	}
	for start := 0; start < 2; start++ { // the second start finds the indexes
		database.InitTables(engine)
		expectIndexesAreUsed(t, engine)
		for table := range rows {
			if after := query(t, engine, "SELECT rowid, * FROM "+table+" NOT INDEXED"); !reflect.DeepEqual(contents[table], after) {
				t.Errorf("the rows of %s changed: %v, then %v", table, contents[table], after)
			}
		}
	}
}

func TestExportedAccountStillHasItsRows(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Exec("INSERT INTO u_card_training_tree_cell (user_id, card_master_id, cell_id, activated_at) VALUES (1001, 100011001, 1, 1000)")
	session := player.Session()
	exported := session.ExportDb()
	session.Close()
	path := filepath.Join(t.TempDir(), "exported.db")
	if err := os.WriteFile(path, exported, 0o600); err != nil {
		t.Fatal(err)
	}
	engine, err := xorm.NewEngine("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	expectIndexesAreUsed(t, engine)
	if check := query(t, engine, "PRAGMA integrity_check"); check[0]["integrity_check"] != "ok" {
		t.Fatal("the exported file is damaged: ", check)
	}
	for _, table := range []string{"u_content", "u_card_training_tree_cell", "u_event_mining_music_best_score"} {
		count, err := engine.Table(table).Count()
		if err != nil || int(count) != player.Count(table, "user_id = 1001") {
			t.Errorf("%d rows of %s were exported: %v", count, table, err)
		}
	}
}
