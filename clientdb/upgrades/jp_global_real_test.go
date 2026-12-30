package upgrades

import (
	"os"
	"path/filepath"
	"testing"
)

// TestGlobalCatalogWithAnAppsPayload runs on the payload folder of a built app
// (ELICHIKA_APP_PAYLOAD), which is only read. It prints the mapping rows of the
// six served GL catalogs before and after a local change of JP and of the GL master.
func TestGlobalCatalogWithAnAppsPayload(t *testing.T) {
	payload := os.Getenv("ELICHIKA_APP_PAYLOAD")
	if payload == "" {
		t.Skip("ELICHIKA_APP_PAYLOAD names no payload")
	}
	root := filepath.Join(t.TempDir(), "assets")
	var names []string
	link := func(relative string) string {
		target := filepath.Join(root, relative)
		if err := os.MkdirAll(filepath.Dir(target), 0700); err != nil {
			t.Fatal(err)
		}
		source, err := filepath.Abs(filepath.Join(payload, "assets", relative))
		if err != nil {
			t.Fatal(err)
		}
		if err = os.Symlink(source, target); err != nil {
			t.Fatal(err)
		}
		return target
	}
	for _, platform := range []string{"a", "i"} {
		for _, language := range []string{"en", "ko", "zh"} {
			name := "asset_" + platform + "_" + language + ".db"
			link(filepath.Join("db", "gl", name))
			names = append(names, name)
		}
	}
	changed := []string{"db/gl/masterdata.db", "db/jp/asset_a_ja.db", "db/jp/asset_i_ja.db"}
	for _, relative := range changed {
		link(relative)
	}
	serve := func(label string) map[string]int64 {
		policy, err := GlobalDownloadCatalogs(root)
		if err != nil {
			t.Fatal(err)
		}
		defer policy.Close()
		result := map[string]int64{}
		for _, name := range names {
			source, served := filepath.Join(root, "db", "gl", name), filepath.Join(t.TempDir(), name)
			var removed int64
			if policy != nil {
				if removed, err = policy.Prepare(source, served); err != nil {
					t.Fatal(err)
				}
			}
			result[name] = removed
			if removed == 0 {
				t.Logf("%s %s: nothing left out", label, name)
				continue
			}
			db, err := openJPGlobalReadOnly(served)
			if err != nil {
				t.Fatal(err)
			}
			packs, err := catalogPackNames(db, "main", nil)
			if err != nil {
				t.Fatal(err)
			}
			mapped := make(map[string]bool, len(packs))
			for _, pack := range packs {
				mapped[pack] = true
			}
			installed, err := openJPGlobalReadOnly(source)
			if err != nil {
				t.Fatal(err)
			}
			all, err := catalogPackNames(installed, "main", nil)
			installed.Close()
			if err != nil {
				t.Fatal(err)
			}
			left := map[string]bool{}
			for _, pack := range all {
				if !mapped[pack] {
					left[pack] = true
				}
			}
			references, err := globalCatalogReferences(db, left, globalCatalogLabels)
			db.Close()
			if err != nil {
				t.Fatal(err)
			}
			t.Logf("%s %s: %d rows left out, %d of %d packs gone, %d of them still named by a lookup", label, name, removed, len(left), len(all), len(references))
			os.Remove(served)
		}
		return result
	}
	stock := serve("stock")
	for _, relative := range changed {
		path := filepath.Join(root, relative)
		data, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		os.Remove(path)
		if err = os.WriteFile(path, data, 0600); err != nil {
			t.Fatal(err)
		}
		db := testDatabase(t, path)
		execTestSQL(t, db, "CREATE TABLE local_edit (x TEXT)")
		db.Close()
	}
	setServer(t, "/unused", "")
	for name, removed := range serve("changed, no reference") {
		if removed != 0 {
			t.Errorf("%s was reduced without a reference", name)
		}
	}
	setServer(t, "/unused", payload)
	for name, removed := range serve("changed, reference of the app") {
		if removed == 0 {
			t.Errorf("%s was not reduced (stock %d)", name, stock[name])
		}
	}
}
