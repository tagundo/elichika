package upgrades

import (
	"archive/zip"
	"crypto/sha256"
	"encoding/hex"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"time"
)

const reviewedJPPrefix = ".jp-reference-"

// extractReviewedJP copies a JP catalog out of the installed APK. SQLite needs a
// file, so the copy lives in workspace until GlobalDownloadCatalogPolicy.Close.
func extractReviewedJP(apk, name, expected, workspace string) (result *bundledCatalog, err error) {
	archive, err := zip.OpenReader(apk)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	defer archive.Close()
	var entry *zip.File
	for _, file := range archive.File {
		if file.Name != "assets/payload/assets/db/jp/"+name {
			continue
		}
		if entry != nil {
			return nil, fmt.Errorf("the APK lists %s twice", name)
		}
		entry = file
	}
	if entry == nil {
		return nil, nil
	}
	size := entry.UncompressedSize64
	if size < 1 || size > maxBundledJPCatalog {
		return nil, fmt.Errorf("%s in the APK is not a catalog file", name)
	}
	removeStaleReferences(workspace)
	source, err := entry.Open()
	if err != nil {
		return nil, err
	}
	defer source.Close()
	target, err := os.CreateTemp(workspace, reviewedJPPrefix+"*.db")
	if err != nil {
		return nil, err
	}
	defer func() {
		if closeErr := target.Close(); err == nil {
			err = closeErr
		}
		if err != nil {
			os.Remove(target.Name())
			result = nil
		}
	}()
	hash := sha256.New()
	// One byte more than announced shows an entry that is longer than it says.
	written, err := io.Copy(io.MultiWriter(target, hash), io.LimitReader(source, int64(size)+1))
	if err != nil {
		return nil, err
	}
	if uint64(written) != size || hex.EncodeToString(hash.Sum(nil)) != expected {
		return nil, fmt.Errorf("%s in the APK is not the reviewed source", name)
	}
	return &bundledCatalog{path: target.Name(), origin: "APK", temporary: true}, nil
}

// removeStaleReferences clears the copies of a server that was killed. A younger
// one may belong to another process that is still preparing its catalogs.
func removeStaleReferences(workspace string) {
	paths, _ := filepath.Glob(filepath.Join(workspace, reviewedJPPrefix+"*.db"))
	for _, path := range paths {
		if info, err := os.Lstat(path); err == nil && info.Mode().IsRegular() && time.Since(info.ModTime()) > time.Hour {
			os.Remove(path)
		}
	}
}
