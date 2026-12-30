package upgrades

import (
	"os"
	"path/filepath"
	"testing"
)

func TestMasterVariantMatch(t *testing.T) {
	path := filepath.Join(t.TempDir(), "masterdata.db")
	db := testDatabase(t, path)
	execTestSQL(t, db, "CREATE TABLE stage (id INTEGER PRIMARY KEY, name TEXT)", "INSERT INTO stage VALUES(1,'a')")
	db.Close()
	raw, err := jpGlobalFingerprint(path)
	if err != nil {
		t.Fatal(err)
	}
	content, err := globalCatalogContentFingerprint(path)
	if err != nil {
		t.Fatal(err)
	}
	selection, err := loadGlobalCatalogSelection()
	if err != nil {
		t.Fatal(err)
	}
	check := func(want bool) {
		t.Helper()
		got, err := matchesGlobalMaster(path, selection)
		if err != nil || got != want {
			t.Fatalf("match = %v, %v, want %v", got, err, want)
		}
	}
	check(false)
	last := &selection.CompatibleMasters[len(selection.CompatibleMasters)-1]
	last.SHA256 = raw
	check(true)
	last.SHA256 = ""
	last.ContentSHA256 = content
	check(true)
	for _, suffix := range []string{"-wal", "-journal"} {
		if err := os.WriteFile(path+suffix, []byte("busy"), 0600); err != nil {
			t.Fatal(err)
		}
		check(false)
		if err := os.Remove(path + suffix); err != nil {
			t.Fatal(err)
		}
	}
	db = testDatabase(t, path)
	execTestSQL(t, db, "UPDATE stage SET name='b' WHERE id=1")
	db.Close()
	check(false)
	selection.CompatibleMasters = nil
	selection.MasterSHA256, err = jpGlobalFingerprint(path)
	if err != nil {
		t.Fatal(err)
	}
	check(true)
}
