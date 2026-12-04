package config

import (
	"elichika/nativepreview"
	"encoding/json"
	"errors"
	"net/url"
	"os"
	"path/filepath"
	"strings"
)

var NativePreview nativepreview.Runtime
var PreviewSharedPackDirectories []string

func prepareNativePreview() error {
	if RootPath != "" {
		return errors.New("native MV preview requires the standalone server")
	}
	preview, err := nativepreview.Prepare()
	if err != nil {
		return err
	}
	NativePreview = preview
	AssetPath = filepath.Join(preview.Source, "assets") + "/"
	GlMasterdataPath = AssetPath + "db/gl/"
	if preview.StockCatalog != "" {
		GlMasterdataPath = preview.StockCatalog + "/"
		// Stock-only rekeyed client files expire with the same leased generation.
		StaticDataPath = filepath.Join(filepath.Dir(preview.StockCatalog), "static") + "/"
	}
	JpMasterdataPath = AssetPath + "db/jp/"
	ServerInitJsons = filepath.Join(preview.Source, "server init jsons") + "/"
	Conf = defaultConfigs()
	*Conf.ServerAddress = "127.0.0.1:0"
	*Conf.Locales = "en"
	*Conf.CdnCache = true
	*Conf.CdnCacheDir = filepath.Join(preview.Root, "packs")

	// Reuse only configured asset inputs. Ordinary account and admin settings
	// stay outside the preview, and misses are written to the private cache.
	var cdn struct {
		Server string `json:"cdn_server"`
		Cache  string `json:"cdn_cache_dir"`
	}
	if data, err := os.ReadFile(filepath.Join(preview.Source, "config.json")); err == nil && json.Unmarshal(data, &cdn) == nil {
		if parsed, err := url.Parse(cdn.Server); err == nil && parsed.Host != "" && parsed.User == nil && (parsed.Scheme == "https" || parsed.Scheme == "http") {
			*Conf.CdnServer = cdn.Server
		}
	}
	if cdn.Cache == "" && isAndroid() {
		cdn.Cache = DefaultCdnCacheDir
	}
	if strings.HasPrefix(cdn.Cache, "~/") {
		cdn.Cache = filepath.Join(preview.Source, cdn.Cache[2:])
	} else if cdn.Cache != "" && !filepath.IsAbs(cdn.Cache) {
		cdn.Cache = filepath.Join(preview.Source, cdn.Cache)
	}
	if cdn.Cache != "" {
		PreviewSharedPackDirectories = append(PreviewSharedPackDirectories, cdn.Cache)
	}
	PreviewSharedPackDirectories = append(PreviewSharedPackDirectories, filepath.Join(preview.Source, "static"))
	if err := os.MkdirAll(*Conf.CdnCacheDir, 0700); err != nil {
		return err
	}
	return os.MkdirAll(UserDataBackupPath, 0700)
}

// AssetDatabasePath keeps installed SQLite inputs read-only even if a caller
// attempts to create, migrate or update a table through an existing reader.
func AssetDatabasePath(path string) string {
	if NativePreview.Root == "" {
		return path
	}
	return (&url.URL{Scheme: "file", Path: path, RawQuery: "mode=ro"}).String()
}

func LoginPrivateKeyPath() string {
	if NativePreview.Source != "" {
		return filepath.Join(NativePreview.Source, "privatekey.pem")
	}
	return RootPath + "privatekey.pem"
}
