package upgrades

import (
	"bytes"
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"testing"
)

// The same change must give the same file however much of it stayed in the page
// cache, which other connections shrink and grow while several catalogs are prepared.
func TestChangedDatabaseHasTheSameBytesWithAnyCache(t *testing.T) {
	folder := t.TempDir()
	source := filepath.Join(folder, "source.db")
	db, err := sql.Open("sqlite", source)
	if err != nil {
		t.Fatal(err)
	}
	for _, statement := range []string{
		"PRAGMA page_size = 1024",
		"CREATE TABLE packs (name TEXT PRIMARY KEY, package TEXT, size INTEGER)",
		"CREATE INDEX packs_package ON packs (package)",
		"WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 20000) " +
			"INSERT INTO packs SELECT printf('%06x', i * 7919 % 1000003), 'package:' || (i % 97), i FROM n",
	} {
		if _, err := db.Exec(statement); err != nil {
			t.Fatal(err)
		}
	}
	if err := db.Close(); err != nil {
		t.Fatal(err)
	}
	original, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}

	var first []byte
	for _, pages := range []int{2000, 10, 200} {
		path := filepath.Join(folder, fmt.Sprintf("changed-%d.db", pages))
		if err := os.WriteFile(path, original, 0o600); err != nil {
			t.Fatal(err)
		}
		db, err := openExisting(path)
		if err != nil {
			t.Fatal(err)
		}
		if _, err := db.Exec(fmt.Sprintf("PRAGMA cache_size = %d", pages)); err != nil {
			t.Fatal(err)
		}
		tx, err := db.Begin()
		if err != nil {
			t.Fatal(err)
		}
		for _, statement := range []string{
			"DELETE FROM packs WHERE size % 3 <> 0",
			"UPDATE packs SET package = package || ':kept' WHERE size % 5 = 0",
			"DELETE FROM packs WHERE package LIKE 'package:1%'",
		} {
			if _, err := tx.Exec(statement); err != nil {
				t.Fatal(err)
			}
		}
		if err := tx.Commit(); err != nil {
			t.Fatal(err)
		}
		if err := db.Close(); err != nil {
			t.Fatal(err)
		}
		changed, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		if first == nil {
			first = changed
		} else if !bytes.Equal(first, changed) {
			t.Errorf("a cache of %d pages gives other bytes for the same rows", pages)
		}
	}
}
