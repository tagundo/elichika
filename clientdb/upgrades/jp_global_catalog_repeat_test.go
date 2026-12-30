package upgrades

import (
	"bytes"
	"encoding/binary"
	"fmt"
	"os"
	"path/filepath"
	"sync"
	"testing"
)

// freedPages returns what a database file still holds in the pages its free list names.
func freedPages(t *testing.T, data []byte) [][]byte {
	t.Helper()
	size := int(binary.BigEndian.Uint16(data[16:]))
	page := func(number uint32) []byte { return data[(int(number)-1)*size : int(number)*size] }
	var freed [][]byte
	for trunk := binary.BigEndian.Uint32(data[32:]); trunk != 0; trunk = binary.BigEndian.Uint32(page(trunk)) {
		leaves := int(binary.BigEndian.Uint32(page(trunk)[4:]))
		for leaf := 0; leaf < leaves; leaf++ {
			freed = append(freed, page(binary.BigEndian.Uint32(page(trunk)[8+4*leaf:])))
		}
	}
	if want := int(binary.BigEndian.Uint32(data[36:])); len(freed) == 0 || len(freed) >= want {
		t.Fatalf("free list has %d leaves of %d pages", len(freed), want)
	}
	return freed
}

// The version that clients compare is a hash of the served bytes. The page cache decides
// which pages reach the file before SQLite frees them, so a freed page may keep nothing.
func TestGlobalCatalogIsTheSameOnEveryStart(t *testing.T) {
	c := newCatalogInstallation(t, "a")
	// Like the real catalogs: small pages, and more changed ones than SQLite caches (2 MB).
	const packs = 40000
	fill := []string{
		"PRAGMA page_size = 1024", "VACUUM",
		fmt.Sprintf(`WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < %d)
			INSERT INTO m_asset_package_mapping SELECT 'main', printf('jp-only-pack-%%08d', i), i, NULL, 0, 8 FROM n`, packs),
		"INSERT INTO m_asset_pack SELECT pack_name, 1 FROM m_asset_package_mapping WHERE pack_name LIKE 'jp-only-%'",
	}
	for _, path := range []string{c.jp, c.gl} {
		db := testDatabase(t, path)
		execTestSQL(t, db, fill...)
		db.Close()
	}
	sha, err := jpGlobalFingerprint(c.jp)
	if err != nil {
		t.Fatal(err)
	}
	gl := testDatabase(t, c.gl)
	execTestSQL(t, gl, fmt.Sprintf("UPDATE elichika_jp_global_merge SET source_sha = '%s'", sha),
		"UPDATE m_asset_package SET pack_num = (SELECT count(*) FROM m_asset_package_mapping)")
	gl.Close()

	folder := t.TempDir()
	const starts, workers = 3, 4
	served := make([][]byte, starts*workers)
	for start := 0; start < starts; start++ {
		policy, err := newGlobalDownloadCatalogs(c.root, globalCatalogEvidence{
			SourceSHA256: map[string]string{"a": sha}, Catalogs: map[string][]string{"asset_a_en.db": {"audited"}},
		})
		if err != nil || policy == nil {
			t.Fatalf("prepare policy: %v", err)
		}
		var wait sync.WaitGroup
		for index := start * workers; index < (start+1)*workers; index++ {
			wait.Add(1)
			go func(index int) {
				defer wait.Done()
				path := filepath.Join(folder, fmt.Sprint(index))
				removed, err := policy.Prepare(c.gl, path)
				if err != nil || removed != packs+1 {
					t.Errorf("removed %d mappings, want %d: %v", removed, packs+1, err)
					return
				}
				if served[index], err = os.ReadFile(path); err != nil {
					t.Error(err)
				}
			}(index)
		}
		wait.Wait()
		policy.Close()
	}
	if t.Failed() {
		return
	}
	for index, data := range served {
		if !bytes.Equal(data, served[0]) {
			t.Fatalf("catalog %d differs from the first one", index)
		}
	}
	size := int(binary.BigEndian.Uint16(served[0][16:]))
	for _, page := range freedPages(t, served[0]) {
		if !bytes.Equal(page, make([]byte, size)) {
			t.Fatal("a freed page keeps what it held")
		}
	}
}
