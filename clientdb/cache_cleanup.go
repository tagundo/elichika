package clientdb

import (
	"crypto/sha1"
	"elichika/config"
	"elichika/log"
	"encoding/hex"
	"io"
	"os"
	"path/filepath"
)

// PruneClientDBCache runs after the game server has bound its listener.
// Publication and cleanup share a lock, including across command-line tools.
func PruneClientDBCache() {
	root := config.StaticDataPath
	lock := lockClientCache(root)
	if lock == nil {
		return
	}
	defer lock.Close()

	keep := map[string]bool{config.MasterVersionGl: true, config.MasterVersionJp: true}
	manifestLocales := map[string]string{}
	for dir, languages := range map[string][]string{config.GlMasterdataPath: config.GlLanguages, config.JpMasterdataPath: config.JpLanguages} {
		for _, platform := range config.Platforms {
			for _, language := range languages {
				name := "masterdata_" + platform + "_" + language
				m := readCacheManifest(filepath.Join(dir, name))
				if m == nil || m.Lang != language {
					return
				}
				keep[m.Version] = true
				manifestLocales[name] = language
			}
		}
	}
	if count, reclaimed := pruneClientDBCache(root, keep, manifestLocales); count > 0 {
		log.Printf("Removed %d superseded client database cache files (%d bytes)\n", count, reclaimed)
	}
}

func readCacheManifest(path string) *manifest {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() > 256*1024 {
		return nil
	}
	input, err := os.Open(path)
	if err != nil {
		return nil
	}
	defer input.Close()
	data, err := io.ReadAll(io.LimitReader(input, 256*1024+1))
	if err != nil {
		return nil
	}
	m, _ := parseManifest(data)
	return m
}

func pruneClientDBCache(root string, keep map[string]bool, manifestLocales map[string]string) (int, int64) {
	root = filepath.Clean(root)
	info, err := os.Lstat(root)
	if err != nil || !info.IsDir() {
		return 0, 0
	}
	dirs, err := os.ReadDir(root)
	if err != nil {
		return 0, 0
	}
	count, reclaimed := 0, int64(0)
	for _, dir := range dirs {
		version := dir.Name()
		if !dir.IsDir() || !manifestVersion.MatchString(version) || keep[version] {
			continue
		}
		path := filepath.Join(root, version)
		files, err := os.ReadDir(path)
		if err != nil {
			continue
		}
		refs, manifests := map[string]FileReference{}, []string{}
		for _, file := range files {
			language, expected := manifestLocales[file.Name()]
			if !expected {
				continue
			}
			manifestPath := filepath.Join(path, file.Name())
			m := readCacheManifest(manifestPath)
			if m == nil || m.Version != version || m.Lang != language {
				continue
			}
			manifests = append(manifests, manifestPath)
			for _, ref := range m.Files {
				refs[ref.Name] = ref
			}
		}
		if len(manifests) == 0 {
			continue
		}
		others := false
		for _, file := range files {
			if _, isManifest := manifestLocales[file.Name()]; isManifest && file.Type().IsRegular() {
				continue
			}
			ref, owned := refs[file.Name()]
			cacheFile := filepath.Join(path, file.Name())
			if !owned || !matchesEncryptedCache(cacheFile, ref) {
				others = true
				continue
			}
			if err := os.Remove(cacheFile); err != nil {
				others = true
				continue
			}
			count++
			reclaimed += int64(ref.Size)
		}
		if !others {
			for _, manifestPath := range manifests {
				os.Remove(manifestPath)
			}
			os.Remove(path) // Remove only a now-empty directory.
		}
	}
	return count, reclaimed
}

func matchesEncryptedCache(path string, ref FileReference) bool {
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() != int64(ref.Size) {
		return false
	}
	file, err := os.Open(path)
	if err != nil {
		return false
	}
	defer file.Close()
	digest := sha1.New()
	size, err := io.Copy(digest, io.LimitReader(file, info.Size()+1))
	current, statErr := os.Lstat(path)
	return err == nil && statErr == nil && os.SameFile(info, current) && info.ModTime().Equal(current.ModTime()) &&
		size == info.Size() && hex.EncodeToString(digest.Sum(nil)) == ref.EncryptedSHA
}
