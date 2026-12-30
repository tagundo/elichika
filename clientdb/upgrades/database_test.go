package upgrades

import (
	"database/sql"
	"elichika/runtimeinit"
	"net/url"
	"path/filepath"
	"runtime"
	"testing"
)

func TestDatabaseFileURLAcceptsAbsolutePaths(t *testing.T) {
	for _, tc := range []struct {
		name, path, host, uriPath string
	}{
		{"Unix", "/tmp/server 漢字 # ? %.db", "", "/tmp/server 漢字 # ? %.db"},
		{"Unix literal backslash", `/tmp/literal\name.db`, "", `/tmp/literal\name.db`},
		{"Windows drive", "C:/Users/owner/server 漢字 # %.db", "", "/C:/Users/owner/server 漢字 # %.db"},
		{"Windows UNC", "//server/share/server 漢字 # %.db", "localhost", "//server/share/server 漢字 # %.db"},
		{"Windows extended drive", "//?/C:/server 漢字 # %.db", "", "/C:/server 漢字 # %.db"},
		{"Windows extended UNC", "//?/UNC/server/share/server 漢字 # %.db", "localhost", "//server/share/server 漢字 # %.db"},
		{"Windows lowercase extended UNC", "//?/unc/server/share/server 漢字 # %.db", "localhost", "//server/share/server 漢字 # %.db"},
	} {
		t.Run(tc.name, func(t *testing.T) {
			uri := databaseFileURL(tc.path)
			parsed, err := url.Parse(uri.String())
			if err != nil || parsed.Scheme != "file" || parsed.Host != tc.host || parsed.Path != tc.uriPath || parsed.RawQuery != "" || parsed.Fragment != "" {
				t.Fatalf("path was not preserved as a file URI: uri=%s parsed=%#v err=%v", uri, parsed, err)
			}
			// Exercise SQLite's real URI parser on every host without requiring a
			// remote UNC share. Native on-disk upgrades run separately on Windows CI.
			uri.RawQuery = "mode=memory"
			database, err := sql.Open("sqlite", uri.String())
			if err != nil {
				t.Fatal(err)
			}
			defer database.Close()
			var got int
			if err = database.QueryRow("SELECT 1").Scan(&got); err != nil || got != 1 {
				t.Fatalf("SQLite rejected the file URI: uri=%s value=%d err=%v", uri, got, err)
			}
		})
	}
}

func TestUpgradeConnectionTempStore(t *testing.T) {
	path := filepath.Join(t.TempDir(), "catalog #1.db")
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = db.Exec("CREATE TABLE original (id INTEGER)"); err != nil {
		t.Fatal(err)
	}
	if err = db.Close(); err != nil {
		t.Fatal(err)
	}
	for name, open := range map[string]func(string) (*sql.DB, error){
		"write": openExisting, "read": openJPGlobalReadOnly, "dictionary": openJPDictionaryReadOnly,
	} {
		t.Run(name, func(t *testing.T) {
			db, err := open(path)
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()
			db.SetMaxIdleConns(0)
			for i := 0; i < 2; i++ {
				var mode int
				if err := db.QueryRow("PRAGMA temp_store").Scan(&mode); err != nil {
					t.Fatal(err)
				}
				wantMemory := runtimeinit.InProcess || runtime.GOOS == "darwin"
				if (mode == 2) != wantMemory {
					t.Fatalf("temp_store = %d, want memory = %t", mode, wantMemory)
				}
			}
			if name != "write" {
				if _, err := db.Exec("INSERT INTO original VALUES (1)"); err == nil {
					t.Fatal("read-only connection allowed a write")
				}
			}
		})
	}
}
