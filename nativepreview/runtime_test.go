//go:build unix

package nativepreview

import (
	"bytes"
	"elichika/managementmode"
	"encoding/binary"
	"os"
	"path/filepath"
	"testing"
	"time"

	"golang.org/x/sys/unix"
)

func TestProfileAndHandoffKeepOneAccountWithPrivateFiles(t *testing.T) {
	root := t.TempDir()
	profile := filepath.Join(root, profileFile)
	uid, err := prepareProfile(root)
	if err != nil || uid <= 0 {
		t.Fatalf("first profile: %d, %v", uid, err)
	}
	profileBytes, err := os.ReadFile(profile)
	if err != nil || len(profileBytes) != 12 || string(profileBytes[:8]) != "ELMVPR01" || int32(binary.BigEndian.Uint32(profileBytes[8:])) != uid {
		t.Fatal("profile has incorrect wire format")
	}
	if got, err := prepareProfile(root); err != nil || got != uid {
		t.Fatalf("reopened profile: %d, %v", got, err)
	}

	preview := Runtime{Root: root, UserID: uid}
	key := bytes.Repeat([]byte{5}, 32)
	if err := preview.WriteHandoff(18463, 7, key); err != nil {
		t.Fatal(err)
	}
	handoff := filepath.Join(root, HandoffFile)
	data, err := os.ReadFile(handoff)
	if err != nil || len(data) != 52 || string(data[:8]) != "ELMV0001" || binary.BigEndian.Uint32(data[8:12]) != 18463 ||
		int32(binary.BigEndian.Uint32(data[12:16])) != uid || binary.BigEndian.Uint32(data[16:20]) != 7 || !bytes.Equal(data[20:], key) {
		t.Fatal("handoff has incorrect wire format")
	}
	for _, path := range []string{profile, handoff} {
		info, err := os.Stat(path)
		if err != nil || info.Mode().Perm() != 0600 {
			t.Fatalf("%s is not private", filepath.Base(path))
		}
	}
}

func TestProfileRefusesUnownedDatabasesAndLinkedData(t *testing.T) {
	owner := filepath.Join(t.TempDir(), "userdata.db")
	if err := os.WriteFile(owner, []byte("owner data"), 0600); err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct {
		name     string
		existing bool
		setup    func(string) error
	}{
		{"unexpected database", false, func(path string) error { return os.WriteFile(path, []byte("private data"), 0600) }},
		{"symbolic link", true, func(path string) error { return os.Symlink(owner, path) }},
		{"hard link", true, func(path string) error { return os.Link(owner, path) }},
	} {
		t.Run(test.name, func(t *testing.T) {
			root := t.TempDir()
			if test.existing {
				if _, err := prepareProfile(root); err != nil {
					t.Fatal(err)
				}
			}
			if err := test.setup(filepath.Join(root, "userdata.db")); err != nil {
				t.Fatal(err)
			}
			if _, err := prepareProfile(root); err == nil {
				t.Fatal("unsafe database was accepted")
			}
			if data, err := os.ReadFile(owner); err != nil || string(data) != "owner data" {
				t.Fatal("ordinary account data changed")
			}
		})
	}
}

func TestPreviewReopenWaitsForDrainingLease(t *testing.T) {
	root := t.TempDir()
	previous, err := os.OpenFile(filepath.Join(root, ".database-maintenance.lock"), os.O_CREATE|os.O_EXCL|os.O_RDWR, 0600)
	if err != nil {
		t.Fatal(err)
	}
	defer previous.Close()
	if err := unix.Flock(int(previous.Fd()), unix.LOCK_EX|unix.LOCK_NB); err != nil {
		t.Fatal(err)
	}
	result := make(chan error, 1)
	go func() { result <- acquirePreviewLock(root, os.Getppid()) }()
	select {
	case err := <-result:
		t.Fatalf("preview acquired or rejected an active lease immediately: %v", err)
	case <-time.After(75 * time.Millisecond):
	}
	if err := unix.Flock(int(previous.Fd()), unix.LOCK_UN); err != nil {
		t.Fatal(err)
	}
	if err := <-result; err != nil {
		t.Fatalf("preview could not acquire the released lease: %v", err)
	}
	managementmode.Release()
}

func TestStockCatalogUsesOnlyItsOwnedGeneration(t *testing.T) {
	const token = "79ef98d7bb5744f8bda49b599a26d469"
	source, err := filepath.EvalSymlinks(t.TempDir())
	if err != nil {
		t.Fatal(err)
	}
	generation := filepath.Join(source, "native-mv-preview-stock", token)
	catalog := filepath.Join(generation, "gl")
	if err := os.MkdirAll(catalog, 0700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(generation, ".lease"), nil, 0600); err != nil {
		t.Fatal(err)
	}
	for name := range stockCatalogFiles {
		if err := os.WriteFile(filepath.Join(catalog, name), []byte("snapshot"), 0600); err != nil {
			t.Fatal(err)
		}
	}
	opened, lease, err := openStockCatalog(source, token)
	if err != nil || opened != catalog || lease == nil {
		t.Fatalf("expected owned preview catalog, got %q, %v", opened, err)
	}
	lease.Close()
	if original, unused, err := openStockCatalog(source, ""); err != nil || original != "" || unused != nil {
		t.Fatal("normal preview unexpectedly requires a snapshot")
	}
	for _, invalid := range []string{"../assets", token + "/gl", "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345"} {
		if _, lease, err := openStockCatalog(source, invalid); err == nil {
			lease.Close()
			t.Fatal("invalid stock catalog generation was accepted")
		}
	}
	installed := filepath.Join(source, "installed.db")
	if err := os.WriteFile(installed, []byte("installed"), 0600); err != nil {
		t.Fatal(err)
	}
	stockMaster := filepath.Join(catalog, "masterdata.db")
	if err := os.Remove(stockMaster); err != nil {
		t.Fatal(err)
	}
	for _, link := range []func(string, string) error{os.Link, os.Symlink} {
		if err := link(installed, stockMaster); err != nil {
			t.Fatal(err)
		}
		if _, lease, err := openStockCatalog(source, token); err == nil {
			lease.Close()
			t.Fatal("installed database link was accepted into the private stock catalog")
		}
		if err := os.Remove(stockMaster); err != nil {
			t.Fatal(err)
		}
	}
}
