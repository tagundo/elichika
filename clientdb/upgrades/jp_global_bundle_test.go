package upgrades

import (
	"archive/zip"
	"os"
	"path/filepath"
	"testing"
)

// catalogInstallation is a small GL and JP installation whose GL catalog keeps a
// JP pack that nothing in GL reads. JP and the GL master have local changes.
type catalogInstallation struct {
	root, gl, jp, reference, sha string
}

func newCatalogInstallation(t *testing.T, platform string) catalogInstallation {
	t.Helper()
	base := t.TempDir()
	c := catalogInstallation{root: filepath.Join(base, "data", "assets"), reference: filepath.Join(base, "reviewed.db")}
	c.gl = filepath.Join(c.root, "db", "gl", "asset_"+platform+"_en.db")
	c.jp = filepath.Join(c.root, "db", "jp", "asset_"+platform+"_ja.db")
	for _, path := range []string{c.gl, c.jp} {
		if err := os.MkdirAll(filepath.Dir(path), 0700); err != nil {
			t.Fatal(err)
		}
	}
	for _, path := range []string{c.gl, c.reference} {
		db := testDatabase(t, path)
		execTestSQL(t, db,
			`CREATE TABLE m_asset_package (package_key TEXT PRIMARY KEY, version TEXT, pack_num INTEGER)`,
			`CREATE TABLE m_asset_package_mapping (package_key TEXT, pack_name TEXT, file_size INTEGER, metapack_name TEXT, metapack_offset INTEGER, category INTEGER, PRIMARY KEY (package_key, pack_name))`,
			`CREATE TABLE m_asset_pack (pack_name TEXT PRIMARY KEY, auto_delete INTEGER)`,
			`CREATE TABLE metapack (metapack_name TEXT PRIMARY KEY, file_size INTEGER, category INTEGER)`,
			`CREATE TABLE texture (asset_path TEXT PRIMARY KEY, pack_name TEXT, head INTEGER, size INTEGER, key1 INTEGER, key2 INTEGER)`,
			`INSERT INTO m_asset_package VALUES ('main','merged',2)`,
			`INSERT INTO m_asset_package_mapping VALUES ('main','unused',100,NULL,0,8),('main','needed',100,NULL,0,8)`,
			`INSERT INTO m_asset_pack VALUES ('unused',1),('needed',1)`,
			`INSERT INTO texture VALUES ('banner','unused',0,100,1,2),('suit','needed',0,100,1,2)`)
		db.Close()
	}
	var err error
	if c.sha, err = jpGlobalFingerprint(c.reference); err != nil {
		t.Fatal(err)
	}
	copyTestFile(t, c.reference, c.jp)
	db := testDatabase(t, c.gl)
	execTestSQL(t, db,
		`CREATE TABLE elichika_jp_global_merge (id INTEGER PRIMARY KEY, source_sha TEXT, algorithm_version TEXT)`,
		`INSERT INTO m_asset_package_mapping VALUES ('main','gl0001',100,NULL,0,8)`,
		`UPDATE m_asset_package SET pack_num = 3`,
		`INSERT INTO m_asset_pack VALUES ('gl0001',1)`,
		`UPDATE texture SET pack_name = 'gl0001' WHERE asset_path = 'banner'`)
	if _, err := db.Exec("INSERT INTO elichika_jp_global_merge VALUES (1,?,?)", c.sha, jpGlobalAlgorithm); err != nil {
		t.Fatal(err)
	}
	db.Close()
	master := testDatabase(t, filepath.Join(c.root, "db", "gl", "masterdata.db"))
	execTestSQL(t, master, "CREATE TABLE local_edit (x TEXT)")
	master.Close()
	// What installing a song into JP does to its catalog.
	jp := testDatabase(t, c.jp)
	execTestSQL(t, jp, `INSERT INTO m_asset_package_mapping VALUES ('main','owner',100,NULL,0,8)`)
	jp.Close()
	return c
}

func copyTestFile(t *testing.T, source, target string) {
	t.Helper()
	data, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	if err = os.MkdirAll(filepath.Dir(target), 0700); err != nil {
		t.Fatal(err)
	}
	if err = os.WriteFile(target, data, 0400); err != nil {
		t.Fatal(err)
	}
	if err = os.Chmod(target, 0600); err != nil {
		t.Fatal(err)
	}
}

func setServer(t *testing.T, executable, payload string) {
	t.Helper()
	before, beforePayload := serverExecutable, bundledPayload
	serverExecutable = func() (string, error) { return executable, nil }
	bundledPayload = payload
	t.Cleanup(func() { serverExecutable, bundledPayload = before, beforePayload })
}

// prepare serves the GL catalog and reports how many mappings it left out. The
// installed databases and the app's reference must come out unchanged.
func (c catalogInstallation) prepare(t *testing.T, platform string, unchanged ...string) int64 {
	t.Helper()
	unchanged = append(unchanged, c.gl, c.jp, filepath.Join(c.root, "db", "gl", "masterdata.db"))
	before := map[string]string{}
	for _, path := range unchanged {
		sha, err := jpGlobalFingerprint(path)
		if err != nil {
			t.Fatal(err)
		}
		before[path] = sha
	}
	name := "asset_" + platform + "_en.db"
	policy, err := newGlobalDownloadCatalogs(c.root, globalCatalogEvidence{
		SourceSHA256: map[string]string{platform: c.sha},
		Catalogs:     map[string][]string{name: {"audited"}},
	})
	if err != nil {
		t.Fatal(err)
	}
	var removed int64
	if policy != nil {
		served := filepath.Join(t.TempDir(), name)
		if removed, err = policy.Prepare(c.gl, served); err != nil {
			t.Fatal(err)
		}
		if removed != 0 {
			db, err := openJPGlobalReadOnly(served)
			if err != nil {
				t.Fatal(err)
			}
			names, err := catalogPackNames(db, "main", nil)
			db.Close()
			if err != nil || len(names) != 2 || names[0] != "gl0001" || names[1] != "needed" {
				t.Fatalf("served packs %v, %v", names, err)
			}
		}
	}
	policy.Close()
	policy.Close()
	if left, _ := filepath.Glob(filepath.Join(filepath.Dir(c.root), reviewedJPPrefix+"*")); len(left) != 0 {
		t.Fatalf("temporary references were left: %v", left)
	}
	for path, sha := range before {
		if now, err := jpGlobalFingerprint(path); err != nil || now != sha {
			t.Fatalf("%s changed: %v", path, err)
		}
	}
	return removed
}

func TestGlobalCatalogUsesTheAppsReferenceForChangedJP(t *testing.T) {
	for _, platform := range []string{"a", "i"} {
		// The client's platform is independent of what the server runs on.
		t.Run("Mac app serving "+platform, func(t *testing.T) {
			c := newCatalogInstallation(t, platform)
			resources := filepath.Join(t.TempDir(), "Elichika.app", "Contents", "Resources")
			reference := filepath.Join(resources, "payload", "assets", "db", "jp", "asset_"+platform+"_ja.db")
			copyTestFile(t, c.reference, reference)
			setServer(t, filepath.Join(resources, "runtime", "arm64", "bin", "elichika"), "")
			for start := 0; start < 2; start++ {
				if removed := c.prepare(t, platform, reference); removed != 1 {
					t.Fatalf("start %d left out %d mappings", start, removed)
				}
			}
		})
		t.Run("iPhone app serving "+platform, func(t *testing.T) {
			c := newCatalogInstallation(t, platform)
			payload := filepath.Join(t.TempDir(), "global.app", "ElichikaResources", "payload")
			reference := filepath.Join(payload, "assets", "db", "jp", "asset_"+platform+"_ja.db")
			copyTestFile(t, c.reference, reference)
			setServer(t, "/unused", payload)
			if removed := c.prepare(t, platform, reference); removed != 1 {
				t.Fatalf("left out %d mappings", removed)
			}
		})
		t.Run("APK serving "+platform, func(t *testing.T) {
			c := newCatalogInstallation(t, platform)
			install := t.TempDir()
			writeTestAPK(t, filepath.Join(install, "base.apk"), "asset_"+platform+"_ja.db", c.reference)
			setServer(t, filepath.Join(install, "lib", "arm64", "libelichika.so"), "")
			if removed := c.prepare(t, platform); removed != 1 {
				t.Fatalf("left out %d mappings", removed)
			}
		})
	}
}

func TestGlobalCatalogKeepsEverythingWithoutAVerifiedReference(t *testing.T) {
	for _, tc := range []struct {
		name    string
		prepare func(t *testing.T, c catalogInstallation, reference string)
	}{
		{"no reference in the app", func(*testing.T, catalogInstallation, string) {}},
		{"the file of the other platform", func(t *testing.T, c catalogInstallation, reference string) {
			copyTestFile(t, c.reference, filepath.Join(filepath.Dir(reference), "asset_i_ja.db"))
		}},
		{"the installed catalog instead of the original", func(t *testing.T, c catalogInstallation, reference string) {
			copyTestFile(t, c.jp, reference)
		}},
		{"an empty file", func(t *testing.T, c catalogInstallation, reference string) {
			copyTestFile(t, c.reference, reference)
			if err := os.Truncate(reference, 0); err != nil {
				t.Fatal(err)
			}
		}},
		{"a link", func(t *testing.T, c catalogInstallation, reference string) {
			if err := os.MkdirAll(filepath.Dir(reference), 0700); err != nil {
				t.Fatal(err)
			}
			if err := os.Symlink(c.reference, reference); err != nil {
				t.Fatal(err)
			}
		}},
		{"another merge record in GL", func(t *testing.T, c catalogInstallation, reference string) {
			copyTestFile(t, c.reference, reference)
			db := testDatabase(t, c.gl)
			execTestSQL(t, db, "UPDATE elichika_jp_global_merge SET source_sha = 'other'")
			db.Close()
		}},
		{"no merge record in GL", func(t *testing.T, c catalogInstallation, reference string) {
			copyTestFile(t, c.reference, reference)
			db := testDatabase(t, c.gl)
			execTestSQL(t, db, "DROP TABLE elichika_jp_global_merge")
			db.Close()
		}},
	} {
		t.Run(tc.name, func(t *testing.T) {
			c := newCatalogInstallation(t, "a")
			payload := filepath.Join(t.TempDir(), "payload")
			setServer(t, "/unused", payload)
			tc.prepare(t, c, filepath.Join(payload, "assets", "db", "jp", "asset_a_ja.db"))
			if removed := c.prepare(t, "a"); removed != 0 {
				t.Fatalf("left out %d mappings", removed)
			}
		})
	}
}

func TestGlobalCatalogRejectsWrongAPKs(t *testing.T) {
	c := newCatalogInstallation(t, "a")
	for _, tc := range []struct{ name, entry, source string }{
		{"other platform only", "asset_i_ja.db", c.reference},
		{"changed file", "asset_a_ja.db", c.jp},
	} {
		t.Run(tc.name, func(t *testing.T) {
			install := t.TempDir()
			writeTestAPK(t, filepath.Join(install, "base.apk"), tc.entry, tc.source)
			setServer(t, filepath.Join(install, "lib", "arm64", "libelichika.so"), "")
			if removed := c.prepare(t, "a"); removed != 0 {
				t.Fatalf("left out %d mappings", removed)
			}
		})
	}
}

func writeTestAPK(t *testing.T, path, name, source string) {
	t.Helper()
	data, err := os.ReadFile(source)
	if err != nil {
		t.Fatal(err)
	}
	file, err := os.Create(path)
	if err != nil {
		t.Fatal(err)
	}
	defer file.Close()
	writer := zip.NewWriter(file)
	entry, err := writer.Create("assets/payload/assets/db/jp/" + name)
	if err != nil {
		t.Fatal(err)
	}
	if _, err = entry.Write(data); err != nil {
		t.Fatal(err)
	}
	if err = writer.Close(); err != nil {
		t.Fatal(err)
	}
}
