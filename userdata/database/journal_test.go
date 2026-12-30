package database

import (
	"elichika/utils"

	"os"
	"path/filepath"
	"testing"

	"xorm.io/xorm"
)

func openTestDatabase(t *testing.T, path string) *xorm.Engine {
	t.Helper()
	engine, err := xorm.NewEngine("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	engine.SetMaxOpenConns(1)
	t.Cleanup(func() { engine.Close() })
	return engine
}

func execute(t *testing.T, session *xorm.Session, query string) {
	t.Helper()
	if _, err := session.Exec(query); err != nil {
		t.Fatal(query, err)
	}
}

// Copy the files of a database as a killed server leaves them: in the middle of a big write.
func killedDuringWrite(t *testing.T, path string) {
	t.Helper()
	original := filepath.Join(t.TempDir(), "running.db")
	engine := openTestDatabase(t, original)
	session := engine.NewSession()
	defer session.Close()
	execute(t, session, "CREATE TABLE u_test (id INTEGER PRIMARY KEY, value TEXT)")
	execute(t, session, "CREATE INDEX i_test ON u_test (value)")
	execute(t, session, "WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 5000) INSERT INTO u_test SELECT i, 'saved' || i FROM n")
	// a small cache makes SQLite write to the database before the commit, like a big import does
	execute(t, session, "PRAGMA cache_size = 10")
	if err := session.Begin(); err != nil {
		t.Fatal(err)
	}
	execute(t, session, "UPDATE u_test SET value = 'unfinished' || id")
	execute(t, session, "DELETE FROM u_test WHERE id % 3 = 0")
	utils.CopyFile(original, path)
	utils.CopyFile(original+"-journal", path+"-journal")
}

func TestUnfinishedWriteIsUndoneAtStartup(t *testing.T) {
	path := filepath.Join(t.TempDir(), "userdata.db")
	killedDuringWrite(t, path)
	prepareUserdata(path, "")
	engine := openTestDatabase(t, path)
	check, err := engine.QueryString("PRAGMA integrity_check")
	if err != nil || len(check) != 1 || check[0]["integrity_check"] != "ok" {
		t.Fatal("the database is damaged: ", err, check)
	}
	count, err := engine.Table("u_test").Where("value LIKE 'saved%'").Count()
	if err != nil || count != 5000 {
		t.Fatalf("%d of 5000 saved rows are left: %v", count, err)
	}
}

func TestNewDatabaseIgnoresTheJournalOfTheOldOne(t *testing.T) {
	directory := t.TempDir()
	bundled := filepath.Join(directory, "bundled.db")
	session := openTestDatabase(t, bundled).NewSession()
	execute(t, session, "CREATE TABLE u_test (id INTEGER PRIMARY KEY)")
	session.Close()
	path := filepath.Join(directory, "userdata.db")
	killedDuringWrite(t, path)
	if err := os.Remove(path); err != nil {
		t.Fatal(err)
	}
	prepareUserdata(path, bundled)
	exist, err := openTestDatabase(t, path).IsTableExist("u_test")
	if err != nil || !exist {
		t.Fatal("the bundled database was not used: ", err)
	}
	for _, leftover := range []string{path + "-journal", path + ".new"} {
		if utils.PathExists(leftover) {
			t.Fatal("left behind: ", leftover)
		}
	}
}
