package upgrades

import (
	"fmt"
	"os"
	"path/filepath"
)

// The audited catalogs are about 64 MB each.
const maxBundledJPCatalog = 128 << 20

// bundledPayload is the payload folder inside the installed app, where the host
// knows it (iosbridge). The other apps are recognized by the server's own path.
var bundledPayload string

var serverExecutable = os.Executable

// SetBundledPayload names the read-only payload folder of the app that contains
// this server. It is not the data folder that the payload was installed to.
func SetBundledPayload(root string) { bundledPayload = root }

type bundledCatalog struct {
	path, origin string
	temporary    bool
}

// bundledJPCatalog returns the untouched JP catalog that the installed app
// carries, or nil where there is none. A song, costume or mod installed into JP
// changes the installed catalog, which then no longer says what JP itself maps.
// The copy is only a reference to compare with: the installed catalog keeps its
// content. platform is the client's ("a" or "i"), whatever the server runs on.
func bundledJPCatalog(platform, expected, workspace string) (*bundledCatalog, error) {
	name := "asset_" + platform + "_ja.db"
	if bundledPayload != "" {
		return reviewedBundleFile(bundledPayload, name, expected)
	}
	executable, err := serverExecutable()
	if err != nil {
		return nil, nil
	}
	if resolved, err := filepath.EvalSymlinks(executable); err == nil {
		executable = resolved
	}
	folder := filepath.Dir(executable)
	if filepath.Base(executable) == "libelichika.so" {
		// <install>/lib/<abi>/libelichika.so beside <install>/base.apk
		return extractReviewedJP(filepath.Join(folder, "..", "..", "base.apk"), name, expected, workspace)
	}
	// Elichika.app/Contents/Resources/runtime/<arch>/bin/elichika
	runtime := filepath.Dir(filepath.Dir(folder))
	resources := filepath.Dir(runtime)
	if filepath.Base(folder) == "bin" && filepath.Base(runtime) == "runtime" && filepath.Base(resources) == "Resources" {
		return reviewedBundleFile(filepath.Join(resources, "payload"), name, expected)
	}
	return nil, nil
}

// reviewedBundleFile checks a plain file of the app bundle; it is read in place.
func reviewedBundleFile(payload, name, expected string) (*bundledCatalog, error) {
	path := filepath.Join(payload, "assets", "db", "jp", name)
	info, err := os.Lstat(path)
	if os.IsNotExist(err) {
		return nil, nil
	}
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || info.Size() < 1 || info.Size() > maxBundledJPCatalog {
		return nil, fmt.Errorf("%s in the app is not a catalog file", name)
	}
	if quiet, err := quietCatalogFile(path); err != nil || !quiet {
		return nil, err
	}
	sha, err := jpGlobalFingerprint(path)
	if err != nil {
		return nil, err
	}
	if sha != expected {
		return nil, fmt.Errorf("%s in the app is not the reviewed source", name)
	}
	return &bundledCatalog{path: path, origin: "app bundle"}, nil
}
