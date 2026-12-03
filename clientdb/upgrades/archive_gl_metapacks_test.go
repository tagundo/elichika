package upgrades

import (
	"os"
	"path/filepath"
	"testing"

	"elichika/assetdata"
)

func TestPruneLegacyGLArchiveMetapacks(t *testing.T) {
	const reviewed, second, unknown = "03dqi0", "1c4yrs", "test42"
	scope := assetdata.DownloadSelection{Region: assetdata.RegionGL, Platform: assetdata.PlatformAndroid, Language: assetdata.LanguageKO}
	for _, tc := range []struct {
		name          string
		editAsset     string
		editMaster    string
		localOverride bool
		missingFile   bool
		wantKept      bool
		wantError     bool
	}{
		{name: "omit reviewed names when only labels remain"},
		{name: "preserve restored metapack mapping", editAsset: "INSERT INTO m_asset_package_mapping VALUES ('piece1', '03dqi0')", wantKept: true},
		{name: "preserve restored standalone mapping", editAsset: "INSERT INTO m_asset_package_mapping VALUES ('03dqi0', NULL)", wantKept: true},
		{name: "preserve restored texture lookup", editAsset: "INSERT INTO texture VALUES ('banner', '03dqi0')", wantKept: true},
		{name: "preserve a path in masterdata", editMaster: "INSERT INTO m_live VALUES (1, 'archive/03dqi0.bundle')", wantKept: true},
		{name: "preserve a local override", localOverride: true, wantKept: true},
		{name: "keep the original plan if a selected catalog is missing", missingFile: true, wantKept: true, wantError: true},
	} {
		t.Run(tc.name, func(t *testing.T) {
			root := t.TempDir()
			catalogPath := filepath.Join(root, "db", "gl")
			if err := os.MkdirAll(catalogPath, 0700); err != nil {
				t.Fatal(err)
			}
			master := testDatabase(t, filepath.Join(catalogPath, "masterdata.db"))
			execTestSQL(t, master, "CREATE TABLE m_live (live_id INTEGER PRIMARY KEY, owner_path TEXT)")
			if tc.editMaster != "" {
				execTestSQL(t, master, tc.editMaster)
			}
			if err := master.Close(); err != nil {
				t.Fatal(err)
			}
			if !tc.missingFile {
				db := testDatabase(t, filepath.Join(catalogPath, "asset_a_ko.db"))
				execTestSQL(t, db,
					"CREATE TABLE m_asset_package_mapping (pack_name TEXT, metapack_name TEXT)",
					"CREATE TABLE metapack (metapack_name TEXT PRIMARY KEY)",
					"CREATE TABLE pack_category (pack_name TEXT PRIMARY KEY)",
					"CREATE TABLE texture (asset_path TEXT PRIMARY KEY, pack_name TEXT)",
					"INSERT INTO metapack VALUES ('03dqi0'), ('1c4yrs'), ('test42')",
					"INSERT INTO pack_category VALUES ('03dqi0')")
				if tc.editAsset != "" {
					execTestSQL(t, db, tc.editAsset)
				}
				if err := db.Close(); err != nil {
					t.Fatal(err)
				}
			}
			packRoot := filepath.Join(root, "packs")
			if tc.localOverride {
				if err := os.MkdirAll(filepath.Join(packRoot, "03"), 0700); err != nil {
					t.Fatal(err)
				}
				if err := os.WriteFile(filepath.Join(packRoot, "03", reviewed), []byte("owner pack"), 0600); err != nil {
					t.Fatal(err)
				}
			}
			plan := map[string]struct{}{reviewed: {}, second: {}, unknown: {}}
			wantRemoved := 2
			if tc.wantKept {
				wantRemoved--
			}
			if tc.wantError {
				wantRemoved = 0
			}
			removed, err := PruneLegacyGLArchiveMetapacks(root, scope, plan, packRoot)
			_, kept := plan[reviewed]
			_, keptUnknown := plan[unknown]
			if (err != nil) != tc.wantError || removed != wantRemoved || kept != tc.wantKept ||
				!keptUnknown || len(plan) != 3-wantRemoved {
				t.Fatalf("removed %d, err=%v, retained %v", removed, err, plan)
			}
		})
	}
}

func TestPruneLegacyGLArchiveMetapacksLeavesJPAndCombinedScopes(t *testing.T) {
	for _, region := range []assetdata.Region{assetdata.RegionJP, assetdata.RegionBoth} {
		plan := map[string]struct{}{"03dqi0": {}}
		scope := assetdata.DownloadSelection{Region: region, Platform: assetdata.PlatformBoth, Language: assetdata.LanguageAll}
		if removed, err := PruneLegacyGLArchiveMetapacks(t.TempDir(), scope, plan); removed != 0 || err != nil || len(plan) != 1 {
			t.Fatalf("%s removed %d, err=%v, retained %v", region, removed, err, plan)
		}
	}
}
