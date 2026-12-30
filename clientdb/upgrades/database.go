package upgrades

import (
	"elichika/runtimeinit"

	"database/sql"
	"net/url"
	"path/filepath"
	"runtime"
	"strings"

	_ "modernc.org/sqlite"
)

// MemoryTempStore keeps SQLite temporary files out of inaccessible Unix
// temp directories (SQLITE_IOERR_GETTEMPPATH). The Mac app launches a
// separate Darwin server, while unified iOS apps run the server in-process.
const MemoryTempStore = runtimeinit.InProcess || runtime.GOOS == "darwin"

func openUpgradeDatabase(path string, options url.Values) (*sql.DB, error) {
	absPath, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	// Apply this per connection, including replacements opened by database/sql.
	// Durable databases and rollback journals still use their normal files.
	if MemoryTempStore {
		options.Add("_pragma", "temp_store(MEMORY)")
	}
	uri := databaseFileURL(filepath.ToSlash(absPath))
	uri.RawQuery = options.Encode()
	database, err := sql.Open("sqlite", uri.String())
	if err == nil {
		database.SetMaxOpenConns(1)
	}
	return database, err
}

func openExisting(path string) (*sql.DB, error) {
	// Never create an empty DB when an asset file is missing. Serialize competing
	// writers before checking their guards again inside the transaction.
	return openUpgradeDatabase(path, url.Values{
		"mode":    {"rw"},
		"_txlock": {"immediate"},
		// Clients compare the bytes of a database, not its rows. All connections of
		// this SQLite build share one page cache, so what a freed page still holds
		// depends on the work beside it. Clearing freed pages keeps the bytes, and
		// with them the data version, the same at every start.
		"_pragma": {"busy_timeout(5000)", "secure_delete(1)"},
	})
}

// databaseFileURL takes an absolute path with slash separators. A Windows drive
// must be a URI path, not an authority. SQLite accepts only an empty authority or
// localhost; keep a UNC server/share in the path behind that allowed authority.
func databaseFileURL(path string) *url.URL {
	// Normalize Windows extended drive/UNC prefixes before encoding the URI.
	if len(path) >= 8 && strings.EqualFold(path[:8], "//?/UNC/") {
		path = "//" + path[8:]
	} else if len(path) >= 7 && strings.HasPrefix(path, "//?/") && path[5] == ':' && path[6] == '/' {
		path = strings.TrimPrefix(path, "//?/")
	}
	uri := &url.URL{Scheme: "file", Path: path}
	if strings.HasPrefix(path, "//") {
		uri.Host = "localhost"
	} else if !strings.HasPrefix(path, "/") {
		uri.Path = "/" + path
	}
	return uri
}
