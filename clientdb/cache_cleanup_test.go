package clientdb

import (
	"bytes"
	"os"
	"path/filepath"
	"testing"
)

func TestPruneSupersededClientDBCache(t *testing.T) {
	_, root, obsolete, _, cipher, ref := rekeyTestFixture(t)
	const global = "1111111111111111"
	const japan = "2222222222222222"
	const mixed = "3333333333333333"
	const unknown = "4444444444444444"
	const corrupt = "5555555555555555"
	for _, version := range []string{global, japan, obsolete, mixed, unknown, corrupt} {
		dir := filepath.Join(root, version)
		rekeyTestWrite(t, filepath.Join(dir, ref.Name), cipher)
		if version == unknown {
			continue
		}
		m := manifest{Version: version, Lang: "en", Files: []FileReference{ref}}
		rekeyTestWrite(t, filepath.Join(dir, "masterdata_a_en"), m.serialize())
	}
	// Keep a genuine cached pack next to the generated files.
	pack := filepath.Join(root, mixed, "downloaded.pack")
	rekeyTestWrite(t, pack, []byte("pack"))
	// A manual replacement under a generated filename is not owned by the cache.
	replacement := bytes.Repeat([]byte{42}, len(cipher))
	rekeyTestWrite(t, filepath.Join(root, corrupt, ref.Name), replacement)

	count, size := pruneClientDBCache(root, map[string]bool{global: true, japan: true}, map[string]string{"masterdata_a_en": "en"})
	if count != 2 || size != 2*int64(len(cipher)) {
		t.Fatalf("expected two generated DB copies removed, got %d files, %d bytes", count, size)
	}
	if _, err := os.Stat(filepath.Join(root, obsolete)); !os.IsNotExist(err) {
		t.Fatalf("obsolete generation should be gone: %v", err)
	}
	if _, err := os.Stat(filepath.Join(root, mixed, ref.Name)); !os.IsNotExist(err) {
		t.Fatalf("obsolete DB next to a pack should be gone: %v", err)
	}
	for _, version := range []string{global, japan, unknown} {
		if !bytes.Equal(rekeyTestRead(t, filepath.Join(root, version, ref.Name)), cipher) {
			t.Fatalf("database for %s changed", version)
		}
	}
	if !bytes.Equal(rekeyTestRead(t, filepath.Join(root, corrupt, ref.Name)), replacement) ||
		string(rekeyTestRead(t, pack)) != "pack" {
		t.Fatal("cleanup removed unrelated data")
	}
	if count, _ := pruneClientDBCache(root, map[string]bool{global: true, japan: true}, map[string]string{"masterdata_a_en": "en"}); count != 0 {
		t.Fatalf("retry removed %d additional files", count)
	}
}
