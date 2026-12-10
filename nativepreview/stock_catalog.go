package nativepreview

import (
	"encoding/hex"
	"errors"
	"os"
	"path/filepath"
	"strings"
)

const StockTokenEnvironment = "ELICHIKA_MV_PREVIEW_STOCK_TOKEN"

var stockCatalogFiles = map[string]bool{
	"masterdata.db": true, "masterdata_a_en": true,
	"asset_a_en.db": true, "asset_i_en.db": true,
	"dictionary_en_k.db": true, "dictionary_en_inline_image.db": true,
	"dictionary_en_m.db": true, "dictionary_en_v.db": true,
	"dictionary_en_dummy.db": true, "dictionary_en_petag.db": true,
	"dictionary_en_android.db": true, "dictionary_en_ios.db": true, "dictionary_en_s.db": true,
}

func openStockCatalog(source, token string) (string, *os.File, error) {
	if token == "" {
		return "", nil, nil
	}
	invalid := errors.New("invalid private stock MV catalog")
	if _, err := hex.DecodeString(token); err != nil || len(token) != 32 || token != strings.ToLower(token) {
		return "", nil, invalid
	}
	parent := filepath.Join(source, "native-mv-preview-stock")
	generation := filepath.Join(parent, token)
	catalog := filepath.Join(generation, "gl")
	for _, directory := range []string{parent, generation, catalog} {
		canonical, err := canonicalDirectory(directory)
		if err != nil || canonical != directory {
			return "", nil, invalid
		}
		info, err := os.Stat(directory)
		if err != nil || info.Mode().Perm() != 0700 || !owns(info) {
			return "", nil, invalid
		}
	}
	lease, err := lockStockCatalog(filepath.Join(generation, ".lease"))
	if err != nil {
		return "", nil, invalid
	}
	entries, err := os.ReadDir(catalog)
	if err != nil || len(entries) != len(stockCatalogFiles) {
		lease.Close()
		return "", nil, invalid
	}
	for _, entry := range entries {
		info, err := entry.Info()
		if err != nil || !stockCatalogFiles[entry.Name()] || !info.Mode().IsRegular() ||
			info.Mode().Perm() != 0600 || !ownedSingleLink(info) || info.Size() <= 0 {
			lease.Close()
			return "", nil, invalid
		}
	}
	return catalog, lease, nil
}
