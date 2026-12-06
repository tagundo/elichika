// Package nativepreview admits the app-owned original MV server before any
// package initializes a database or writes to disk.
package nativepreview

import (
	"crypto/rand"
	"elichika/managementmode"
	"elichika/readiness"
	"encoding/binary"
	"encoding/hex"
	"errors"
	"fmt"
	"math/big"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"time"
)

const (
	Command           = "native-mv-preview"
	RootEnvironment   = "ELICHIKA_MV_PREVIEW_ROOT"
	SourceEnvironment = "ELICHIKA_MV_PREVIEW_SOURCE"
	ParentEnvironment = "ELICHIKA_MV_PREVIEW_PARENT_PID"
	profileFile       = "native-mv-profile.bin"
	HandoffFile       = "native-mv-handoff.bin"
	profileMagic      = "ELMVPR01"
	handoffMagic      = "ELMV0001"
)

type Runtime struct {
	Root            string
	Source          string
	StockCatalog    string
	UserID          int32
	Lineup          *Lineup
	stockLease      *os.File
	parentGone      <-chan struct{}
	startupComplete chan struct{}
}

func Requested() bool { return len(os.Args) > 1 && os.Args[1] == Command }

func Prepare() (Runtime, error) {
	if len(os.Args) != 2 {
		return Runtime{}, errors.New("native MV preview accepts no arguments")
	}
	lineup, err := parseLineup(os.Getenv(LineupEnvironment))
	if err != nil {
		return Runtime{}, err
	}
	token := os.Getenv(readiness.Environment)
	if _, err := hex.DecodeString(token); len(token) != 32 || token != strings.ToLower(token) || err != nil {
		return Runtime{}, errors.New("native MV preview requires a launcher readiness token")
	}
	parent, err := strconv.Atoi(os.Getenv(ParentEnvironment))
	if err != nil || parent <= 1 || parent != os.Getppid() {
		return Runtime{}, errors.New("native MV preview requires an owning process")
	}
	cwd, err := os.Getwd()
	if err != nil {
		return Runtime{}, err
	}
	root, err := canonicalDirectory(os.Getenv(RootEnvironment))
	if err != nil || root != cwd {
		return Runtime{}, errors.New("native MV preview root must be its working directory")
	}
	source, err := canonicalDirectory(os.Getenv(SourceEnvironment))
	if err != nil || filepath.Dir(root) != source {
		return Runtime{}, errors.New("native MV preview root must be a dedicated child of the install data directory")
	}
	info, err := os.Stat(root)
	if err != nil || info.Mode().Perm() != 0700 || !owns(info) {
		return Runtime{}, errors.New("native MV preview working directory must be private and owned by the launcher")
	}
	stock, lease, err := openStockCatalog(source, os.Getenv(StockTokenEnvironment))
	if err != nil {
		return Runtime{}, err
	}
	retainLease := false
	defer func() {
		if lease != nil && !retainLease {
			lease.Close()
		}
	}()
	if err := acquirePreviewLock(root, parent); err != nil {
		return Runtime{}, err
	}
	uid, err := prepareProfile(root)
	if err != nil {
		managementmode.Release()
		return Runtime{}, err
	}
	if err := os.Remove(filepath.Join(root, HandoffFile)); err != nil && !os.IsNotExist(err) {
		managementmode.Release()
		return Runtime{}, err
	}
	parentGone := make(chan struct{})
	startupComplete := make(chan struct{})
	go watchParent(parent, parentGone, startupComplete)
	retainLease = true
	return Runtime{Root: root, Source: source, StockCatalog: stock, UserID: uid, Lineup: lineup, stockLease: lease,
		parentGone: parentGone, startupComplete: startupComplete}, nil
}

func acquirePreviewLock(root string, parent int) error {
	// A dying worker's child may still be draining game requests when a
	// replacement Unity worker opens immediately. Only its live lease is
	// retryable, and only for slightly longer than the server shutdown bound.
	deadline := time.Now().Add(6 * time.Second)
	for {
		if os.Getppid() != parent {
			return errors.New("native MV preview owner exited during startup")
		}
		err := managementmode.Acquire(root)
		if !errors.Is(err, managementmode.ErrBusy) || !time.Now().Before(deadline) {
			return err
		}
		time.Sleep(50 * time.Millisecond)
	}
}

func watchParent(parent int, gone chan<- struct{}, startupComplete <-chan struct{}) {
	next := time.NewTicker(100 * time.Millisecond)
	defer next.Stop()
	for os.Getppid() == parent {
		<-next.C
	}
	close(gone)
	// Package initialization may still be preparing private client files.
	// If main has taken over, it drains requests before releasing the lease.
	select {
	case <-startupComplete:
	case <-time.After(time.Second):
		os.Exit(0)
	}
}

func (r Runtime) FinishStartup() <-chan struct{} {
	close(r.startupComplete)
	return r.parentGone
}

func canonicalDirectory(path string) (string, error) {
	if !filepath.IsAbs(path) || filepath.Clean(path) != path {
		return "", errors.New("expected an absolute directory path")
	}
	resolved, err := filepath.EvalSymlinks(path)
	if err != nil || resolved != path {
		return "", errors.New("expected a canonical directory path")
	}
	info, err := os.Stat(path)
	if err != nil || !info.IsDir() {
		return "", errors.New("expected an existing directory")
	}
	return path, nil
}

func prepareProfile(root string) (int32, error) {
	path := filepath.Join(root, profileFile)
	info, err := os.Lstat(path)
	first := os.IsNotExist(err)
	if err != nil && !first {
		return 0, err
	}
	// Check every file which a database, asset or backup writer could reopen.
	// The source install is reachable only through separate read-only paths.
	err = filepath.WalkDir(root, func(path string, entry os.DirEntry, walkErr error) error {
		if walkErr != nil || path == root {
			return walkErr
		}
		if entry.IsDir() {
			if first {
				return errors.New("native MV preview refuses to adopt existing directories")
			}
			return nil
		}
		info, err := entry.Info()
		if err != nil || !info.Mode().IsRegular() || !ownedSingleLink(info) {
			return fmt.Errorf("native MV preview refuses linked or non-regular data: %s", filepath.Base(path))
		}
		if first && strings.HasPrefix(entry.Name(), "."+profileFile+"-") && info.Mode().Perm() == 0600 {
			return os.Remove(path)
		}
		if first && entry.Name() != ".database-maintenance.lock" {
			return errors.New("native MV preview refuses to adopt existing files")
		}
		return nil
	})
	if err != nil {
		return 0, err
	}
	if first {
		id, err := rand.Int(rand.Reader, big.NewInt(999999999))
		if err != nil {
			return 0, err
		}
		uid := int32(id.Int64() + 1)
		data := []byte(profileMagic)
		data = binary.BigEndian.AppendUint32(data, uint32(uid))
		return uid, writePrivate(root, profileFile, data)
	}
	if info.Mode().Perm() != 0600 || info.Size() != 12 {
		return 0, errors.New("native MV preview profile marker is invalid")
	}
	data, err := os.ReadFile(path)
	if err != nil || len(data) != 12 || string(data[:8]) != profileMagic {
		return 0, errors.New("native MV preview profile marker is invalid")
	}
	uid := int32(binary.BigEndian.Uint32(data[8:]))
	if uid <= 0 || uid >= 1000000000 {
		return 0, errors.New("native MV preview profile user is invalid")
	}
	return uid, nil
}

func (r Runtime) WriteHandoff(port int, count int32, key []byte) error {
	if port <= 0 || port > 65535 || count < 0 || len(key) != 32 {
		return errors.New("native MV preview handoff values are invalid")
	}
	var data [52]byte
	defer clear(data[:])
	copy(data[:8], handoffMagic)
	binary.BigEndian.PutUint32(data[8:12], uint32(port))
	binary.BigEndian.PutUint32(data[12:16], uint32(r.UserID))
	binary.BigEndian.PutUint32(data[16:20], uint32(count))
	copy(data[20:], key)
	return writePrivate(r.Root, HandoffFile, data[:])
}

func writePrivate(root, name string, data []byte) error {
	file, err := os.CreateTemp(root, "."+name+"-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	defer file.Close()
	if _, err := file.Write(data); err != nil {
		return err
	}
	if err := file.Sync(); err != nil {
		return err
	}
	if err := file.Close(); err != nil {
		return err
	}
	return os.Rename(file.Name(), filepath.Join(root, name))
}
