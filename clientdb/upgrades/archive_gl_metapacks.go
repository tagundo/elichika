package upgrades

import (
	"fmt"
	"os"
	"path/filepath"

	"elichika/assetdata"
)

// These 55 metapacks are referenced by the stock JP main package. The old
// broad migration copied their metadata into GL without any GL mappings.
// Restrict the optimization to these reviewed names and recheck the live
// catalogs, because an owner can later add a GL reference or a replacement.
var auditedLegacyGLArchiveMetapacks = [...]string{
	"03dqi0", "1c4yrs", "1ivuwa", "1v4vyx", "2zj0qx", "38qgqt", "3v9vjc",
	"4jhan6", "4qazsn", "4waxt3", "57blh7", "5fxxs5", "5hayzd", "6hjgf6",
	"6s5uj9", "7gh1xn", "7tpd8n", "8xve6w", "a219gb", "a73t1q", "a92pid",
	"abhv0b", "b17quu", "c3eit8", "cj56rx", "cxucj3", "d3ngbw", "e0gaak",
	"fnm00f", "fpbu7x", "gt9drn", "h6im1r", "hw51yn", "hz0jdi", "jgpm37",
	"m39a6v", "n1turx", "not26c", "nr854l", "qs0p7q", "qxutqp", "r5lzn4",
	"r95kp9", "rbjaw0", "sbqvwo", "sgrpqf", "t56gqf", "t5kgr8", "tksqf1",
	"wwig7s", "xduf0m", "y4afcu", "z78bic", "zrhgs4", "zyr3fm",
}

var archiveMetapackLabels = map[string]map[string]bool{
	"metapack":      {"metapack_name": true},
	"pack_category": {"pack_name": true},
}

// PruneLegacyGLArchiveMetapacks removes only unreferenced audited names from
// the Archive repair plan. A failed check leaves the plan untouched.
func PruneLegacyGLArchiveMetapacks(assetRoot string, scope assetdata.DownloadSelection, names map[string]struct{}, packRoots ...string) (int, error) {
	if scope.Region != assetdata.RegionGL {
		return 0, nil
	}
	candidates := make(map[string]bool)
	for _, name := range auditedLegacyGLArchiveMetapacks {
		if _, present := names[name]; present {
			candidates[name] = true
		}
	}
	if len(candidates) == 0 {
		return 0, nil
	}

	overrides, err := localGlobalCatalogOverrides(packRoots, candidates, nil)
	if err != nil {
		return 0, err
	}
	for name := range overrides {
		delete(candidates, name)
	}

	type catalog struct {
		path         string
		required     string
		labelColumns map[string]map[string]bool
	}
	root := filepath.Join(assetRoot, "db", "gl")
	catalogs := []catalog{{filepath.Join(root, "masterdata.db"), "SELECT live_id FROM m_live LIMIT 0", nil}}
	for _, platform := range []assetdata.Platform{assetdata.PlatformAndroid, assetdata.PlatformIOS} {
		if scope.Platform != "" && scope.Platform != assetdata.PlatformBoth && scope.Platform != platform {
			continue
		}
		platformCode := string(platform[0])
		for _, language := range []assetdata.Language{assetdata.LanguageEN, assetdata.LanguageKO, assetdata.LanguageZH} {
			if scope.Language != "" && scope.Language != assetdata.LanguageAll && scope.Language != language {
				continue
			}
			path := filepath.Join(root, "asset_"+platformCode+"_"+string(language)+".db")
			catalogs = append(catalogs, catalog{path, "SELECT pack_name, metapack_name FROM m_asset_package_mapping LIMIT 0", archiveMetapackLabels})
		}
	}
	if len(catalogs) < 2 {
		return 0, fmt.Errorf("no GL asset catalog matches %s", scope)
	}

	originals := make(map[string]os.FileInfo, len(catalogs))
	for _, file := range catalogs {
		if len(candidates) == 0 {
			return 0, nil
		}
		info, err := statQuietArchiveCatalog(file.path)
		if err != nil {
			return 0, err
		}
		originals[file.path] = info
		references, err := readArchiveCatalogReferences(file.path, file.required, candidates, file.labelColumns)
		if err != nil {
			return 0, err
		}
		for name := range references {
			delete(candidates, name)
		}
	}
	for path, prior := range originals {
		current, err := statQuietArchiveCatalog(path)
		if err != nil {
			return 0, err
		}
		if !os.SameFile(prior, current) || current.Size() != prior.Size() || !current.ModTime().Equal(prior.ModTime()) {
			return 0, fmt.Errorf("%s changed while checking Archive references", path)
		}
	}
	for name := range candidates {
		delete(names, name)
	}
	return len(candidates), nil
}

func statQuietArchiveCatalog(path string) (os.FileInfo, error) {
	quiet, err := quietCatalogFile(path)
	if err != nil {
		return nil, err
	}
	if !quiet {
		return nil, fmt.Errorf("%s is missing or has pending database changes", path)
	}
	return os.Stat(path)
}

func readArchiveCatalogReferences(path, required string, candidates map[string]bool, labels map[string]map[string]bool) (map[string]bool, error) {
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		return nil, err
	}
	defer db.Close()
	rows, err := db.Query(required)
	if err != nil {
		return nil, fmt.Errorf("read %s: %w", path, err)
	}
	if err := rows.Close(); err != nil {
		return nil, err
	}
	found, err := globalCatalogReferences(db, candidates, labels)
	if err != nil {
		return nil, fmt.Errorf("check Archive references in %s: %w", path, err)
	}
	return found, nil
}
