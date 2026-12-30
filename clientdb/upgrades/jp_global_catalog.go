package upgrades

import (
	"bytes"
	"compress/gzip"
	"crypto/sha256"
	"database/sql"
	_ "embed"
	"encoding/binary"
	"encoding/hex"
	"encoding/json"
	"fmt"
	"io"
	"log"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strings"
)

// The audited names were absent from the original GL pack catalog. Every JP
// lookup into these packs was covered by a surviving GL lookup. The generator
// is bin/build_jp_global_catalog.py.
//
//go:embed jp_global_catalog.json.gz
var globalCatalogProof []byte

type globalCatalogEvidence struct {
	SourceSHA256 map[string]string   `json:"source_sha256"`
	Catalogs     map[string][]string `json:"catalogs"`
	// The rows of the same sources, whatever file they are in (catalogContentFingerprint).
	SourceContentSHA256 map[string]string `json:"-"`
}

// The content of the two reviewed JP catalogs named by SourceSHA256.
var globalCatalogSourceContent = map[string]string{
	"a": "64dafeeb5960ddb8dbb74cbcd3927a34e18fc90a1658830703d8a6dfd6d53ed2",
	"i": "4347ea268520d337d8a6f198d92325cd80e5edf513b7fe40d8f21d5c5fd1a371",
}

// GlobalDownloadCatalogPolicy prepares smaller, client-facing asset databases.
// The installed databases remain the authority for pack routing and mod tools.
type GlobalDownloadCatalogPolicy struct {
	evidence         globalCatalogEvidence
	sources          map[string]string
	observedSHA      map[string]string
	masterReferences map[string]bool
	selection        map[string]globalCatalogDelta
	// jpPacks holds the pack names of each matched JP source, read once.
	jpPacks map[string][]string
	// temporary lists the reference copies that Close removes.
	temporary []string
}

// Close removes the reference copies. Call it when every catalog is prepared, or
// when preparing them failed; calling it again does nothing.
func (p *GlobalDownloadCatalogPolicy) Close() {
	if p == nil {
		return
	}
	for _, path := range p.temporary {
		if err := os.Remove(path); err != nil && !os.IsNotExist(err) {
			log.Printf("Global catalog: a temporary JP reference could not be removed: %v", err)
		}
	}
	p.temporary = nil
}

func GlobalDownloadCatalogs(assetRoot string, packRoots ...string) (*GlobalDownloadCatalogPolicy, error) {
	reader, err := gzip.NewReader(bytes.NewReader(globalCatalogProof))
	if err != nil {
		return nil, err
	}
	defer reader.Close()
	var evidence globalCatalogEvidence
	if err := json.NewDecoder(reader).Decode(&evidence); err != nil {
		return nil, err
	}
	evidence.SourceContentSHA256 = globalCatalogSourceContent
	policy, err := newGlobalDownloadCatalogs(assetRoot, evidence)
	if err != nil {
		return nil, err
	}
	if policy == nil {
		policy = &GlobalDownloadCatalogPolicy{}
	}
	policy.selection, err = eligibleGlobalCatalogSelection(filepath.Join(assetRoot, "db", "gl", "masterdata.db"), packRoots)
	if err != nil {
		policy.Close()
		return nil, err
	}
	if len(policy.selection) == 0 && len(policy.sources) == 0 {
		return nil, nil
	}
	return policy, nil
}

func newGlobalDownloadCatalogs(assetRoot string, evidence globalCatalogEvidence) (result *GlobalDownloadCatalogPolicy, err error) {
	policy := &GlobalDownloadCatalogPolicy{evidence: evidence, sources: make(map[string]string), observedSHA: make(map[string]string), jpPacks: make(map[string][]string)}
	defer func() {
		if result == nil {
			policy.Close()
		}
	}()
	knownNames := make(map[string]bool)
	sifac, err := readJPGlobalSIFAC(filepath.Join(assetRoot, "db", "jp", "masterdata.db"))
	if err != nil {
		log.Printf("Global catalog: the record of the JP SIFAC songs cannot be read: %v", err)
		sifac = jpGlobalSIFAC{}
	}
	for _, platform := range []string{"a", "i"} {
		if evidence.SourceSHA256[platform] == "" {
			continue
		}
		path := filepath.Join(assetRoot, "db", "jp", "asset_"+platform+"_ja.db")
		quiet, err := quietCatalogFile(path)
		if err != nil {
			return nil, err
		}
		if !quiet {
			continue
		}
		sha, err := jpGlobalFingerprint(path)
		if err != nil {
			return nil, err
		}
		expected := evidence.SourceSHA256[platform]
		if sha != expected {
			ok, err := catalogBackupMatches(path, expected)
			if err != nil {
				return nil, err
			}
			if ok {
				log.Printf("Global catalog: verified JP %s SQLite backup against the reviewed source", platform)
			} else {
				// The installed content itself changed, as any song or mod installed into JP does.
				reference, err := bundledJPCatalog(platform, expected, filepath.Dir(filepath.Clean(assetRoot)))
				if err != nil {
					log.Printf("Global catalog: the app's JP %s reference cannot be used: %v", platform, err)
				}
				if reference != nil {
					if reference.temporary {
						policy.temporary = append(policy.temporary, reference.path)
					}
					path, sha = reference.path, expected
					log.Printf("Global catalog: JP %s has local changes; using verified %s reference for GL downloads", platform, reference.origin)
				} else if ok, err = sifac.besideStock(path, sha, evidence.SourceContentSHA256[platform]); err != nil {
					return nil, err
				} else if ok {
					// A server without an app has no reference, but a SIFAC installation tells its own rows.
					log.Printf("Global catalog: verified the content of JP %s against the reviewed source", platform)
				} else {
					log.Printf("Global catalog: JP %s differs from the reviewed source beyond SQLite backup metadata; keeping compatibility mappings", platform)
					continue
				}
			}
		}
		policy.observedSHA[platform] = sha
		policy.sources[platform] = path
		for _, language := range []string{"en", "ko", "zh"} {
			for _, name := range evidence.Catalogs["asset_"+platform+"_"+language+".db"] {
				knownNames[name] = true
			}
		}
		// Every JP pack may turn out unused by Global (see pruneCatalog), so the
		// master references must cover all of them, not only the audited list.
		packs, err := readJPCatalogPackNames(path)
		if err != nil {
			return nil, err
		}
		// GL may have installed the same songs: their packs are not JP's.
		packs = sifac.withoutPacks(filepath.Base(path), packs)
		policy.jpPacks[path] = packs
		for _, name := range packs {
			knownNames[name] = true
		}
	}
	if len(knownNames) == 0 {
		return nil, nil
	}

	master := filepath.Join(assetRoot, "db", "gl", "masterdata.db")
	quiet, err := quietCatalogFile(master)
	if err != nil || !quiet {
		return nil, err
	}
	db, err := openJPGlobalReadOnly(master)
	if err != nil {
		return nil, err
	}
	defer db.Close()
	policy.masterReferences, err = globalCatalogReferences(db, knownNames, nil)
	return policy, err
}

// sqlite3_backup refreshes the destination change counter, schema cookie,
// version-valid-for and SQLite writer version. Both reviewed JP databases
// were published with the same values. Reconstruct only these header fields
// in memory for comparison with the existing full-file SHA-256. Page counts,
// user version, schema, rows and every other byte must still match. Never
// write to the installed source or use the adjusted hash as the merge marker.
func catalogBackupMatches(path, expected string) (bool, error) {
	f, err := os.Open(path)
	if err != nil {
		return false, err
	}
	defer f.Close()
	var header [100]byte
	if _, err := io.ReadFull(f, header[:]); err != nil {
		if err == io.EOF || err == io.ErrUnexpectedEOF {
			return false, nil
		}
		return false, err
	}
	if string(header[:16]) != "SQLite format 3\x00" || !bytes.Equal(header[24:28], header[92:96]) {
		return false, nil
	}
	binary.BigEndian.PutUint32(header[24:28], 42)
	binary.BigEndian.PutUint32(header[40:44], 39)
	binary.BigEndian.PutUint32(header[92:96], 42)
	binary.BigEndian.PutUint32(header[96:100], 0x2e66ea)
	hash := sha256.New()
	hash.Write(header[:])
	if _, err = io.Copy(hash, f); err != nil {
		return false, err
	}
	return hex.EncodeToString(hash.Sum(nil)) == expected, nil
}

func readJPCatalogPackNames(path string) ([]string, error) {
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		return nil, err
	}
	defer db.Close()
	return catalogPackNames(db, "main", nil)
}

// catalogPackNames lists the distinct mapped pack names of a schema, sorted,
// keeping only names in keep when keep is not nil. Go removes the duplicates:
// SQLite would sort the whole unindexed column first, which is slow on phones.
func catalogPackNames(db jpGlobalQueryer, schema string, keep map[string]bool) ([]string, error) {
	rows, err := db.Query("SELECT pack_name FROM " + schema + ".m_asset_package_mapping")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	seen := make(map[string]bool)
	var names []string
	for rows.Next() {
		var name string
		if err := rows.Scan(&name); err != nil {
			return nil, err
		}
		if !seen[name] && (keep == nil || keep[name]) {
			seen[name] = true
			names = append(names, name)
		}
	}
	if err := rows.Err(); err != nil {
		return nil, err
	}
	sort.Strings(names)
	return names, nil
}

// quietCatalogFile excludes missing catalogs and those with an unresolved journal.
func quietCatalogFile(path string) (bool, error) {
	info, err := os.Stat(path)
	if os.IsNotExist(err) {
		return false, nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return false, err
	}
	for _, suffix := range []string{"-wal", "-journal"} {
		info, err := os.Stat(path + suffix)
		if os.IsNotExist(err) {
			continue
		}
		if err != nil || info.Size() != 0 {
			return false, err
		}
	}
	return true, nil
}

func (p *GlobalDownloadCatalogPolicy) Prepare(sourcePath, destinationPath string) (int64, error) {
	name := filepath.Base(sourcePath)
	if selection, known := p.selection[name]; known {
		count, err := prepareSelectedGlobalCatalog(sourcePath, destinationPath, selection)
		if count != 0 || err != nil {
			return count, err
		}
	}
	parts := strings.Split(name, "_")
	if len(parts) != 3 || len(p.evidence.Catalogs[name]) == 0 || p.sources[parts[1]] == "" {
		return 0, nil
	}
	quiet, err := quietCatalogFile(sourcePath)
	if err != nil || !quiet {
		return 0, err
	}
	source, err := openJPGlobalReadOnly(sourcePath)
	if err != nil {
		return 0, err
	}
	merged, err := jpGlobalAlreadyMerged(source, sourcePath, p.evidence.SourceSHA256[parts[1]])
	source.Close()
	if err != nil || !merged {
		return 0, err
	}

	if err := copyGlobalCatalog(sourcePath, destinationPath); err != nil {
		return 0, err
	}
	keep := false
	defer func() {
		if !keep {
			os.Remove(destinationPath)
		}
	}()
	official := p.sources[parts[1]]
	removed, err := p.pruneCatalog(destinationPath, official, p.evidence.Catalogs[name])
	if removed == 0 || err != nil {
		return 0, err
	}
	quiet, err = quietCatalogFile(official)
	if err != nil || !quiet {
		return 0, err
	}
	currentSHA, err := jpGlobalFingerprint(official)
	if err != nil || currentSHA != p.observedSHA[parts[1]] {
		return 0, err
	}
	keep = true
	return removed, nil
}

// PreparedGlobalDownloadFiles resolves the whole files referenced by a served
// catalog, including metapacks that the installed catalog lists independently.
func PreparedGlobalDownloadFiles(sourcePath, servedPath string) (map[string]struct{}, error) {
	names := make(map[string]struct{})
	if err := readGlobalDownloadFiles(servedPath, `SELECT DISTINCT COALESCE(metapack_name, pack_name) FROM m_asset_package_mapping`, names); err != nil {
		return nil, err
	}
	independent := make(map[string]struct{})
	if err := readGlobalDownloadFiles(sourcePath, `SELECT metapack_name FROM metapack WHERE metapack_name NOT IN (
		SELECT DISTINCT metapack_name FROM m_asset_package_mapping WHERE metapack_name IS NOT NULL
	)`, independent); err != nil {
		return nil, err
	}
	if len(independent) != 0 {
		registered := make(map[string]struct{})
		if err := readGlobalDownloadFiles(servedPath, "SELECT metapack_name FROM metapack", registered); err != nil {
			return nil, err
		}
		for name := range independent {
			if _, kept := registered[name]; kept {
				names[name] = struct{}{}
			}
		}
	}
	return names, nil
}

// Compare a single quiet snapshot against all approved master variants.
// Modified masters (including installed songs) often match none. Walking every
// typed row once per candidate dominated startup on those installations.
// Do not persist the result: the master can change between server starts.
func matchesGlobalMaster(path string, selection *globalCatalogSelection) (bool, error) {
	quiet, err := quietCatalogFile(path)
	if err != nil || !quiet {
		return false, err
	}
	raw, err := jpGlobalFingerprint(path)
	if err != nil {
		return false, err
	}
	if raw == selection.MasterSHA256 {
		return true, nil
	}
	hasContent := selection.MasterContentSHA256 != ""
	for _, candidate := range selection.CompatibleMasters {
		if raw == candidate.SHA256 {
			return true, nil
		}
		hasContent = hasContent || candidate.ContentSHA256 != ""
	}
	if !hasContent {
		return false, nil
	}
	content, err := globalCatalogContentFingerprint(path)
	if err != nil {
		return false, err
	}
	if content == selection.MasterContentSHA256 {
		return true, nil
	}
	for _, candidate := range selection.CompatibleMasters {
		if content == candidate.ContentSHA256 {
			return true, nil
		}
	}
	return false, nil
}

func eligibleGlobalCatalogSelection(master string, packRoots []string) (map[string]globalCatalogDelta, error) {
	selection, err := loadGlobalCatalogSelection()
	if err != nil {
		return nil, err
	}
	stock, err := matchesGlobalMaster(master, selection)
	if err != nil {
		log.Printf("Using the compatibility GL catalog policy: %v", err)
	}
	if !stock {
		return nil, nil
	}
	names := make(map[string]bool)
	for _, catalog := range selection.Catalogs {
		for _, name := range catalog.ProtectedFiles {
			names[name] = true
		}
	}
	found, err := localGlobalCatalogOverrides(packRoots, names, globalStockPacks)
	if err != nil {
		log.Printf("Using the compatibility GL catalog policy: %v", err)
		return nil, nil
	}
	for profile, catalog := range selection.Catalogs {
		for _, name := range catalog.ProtectedFiles {
			if found[name] {
				delete(selection.Catalogs, profile)
				break
			}
		}
	}
	return selection.Catalogs, nil
}

func prepareSelectedGlobalCatalog(sourcePath, destinationPath string, selection globalCatalogDelta) (int64, error) {
	stock, err := matchesGlobalCatalog(sourcePath, selection.SourceSHA256, selection.SourceContentSHA256)
	if err != nil {
		log.Printf("Using the compatibility GL catalog policy for %s: %v", filepath.Base(sourcePath), err)
	}
	if !stock {
		return 0, nil
	}
	if err = copyGlobalCatalog(sourcePath, destinationPath); err != nil {
		return 0, err
	}
	count, err := applyGlobalCatalogSelection(destinationPath, selection)
	if count == 0 || err != nil {
		os.Remove(destinationPath)
	}
	return count, err
}

func readGlobalDownloadFiles(path, query string, names map[string]struct{}) error {
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		return err
	}
	defer db.Close()
	rows, err := db.Query(query)
	if err != nil {
		return err
	}
	defer rows.Close()
	for rows.Next() {
		var name sql.NullString
		if err := rows.Scan(&name); err != nil {
			return err
		}
		if name.Valid && name.String != "" {
			names[name.String] = struct{}{}
		}
	}
	return rows.Err()
}

func copyGlobalCatalog(sourcePath, destinationPath string) error {
	source, err := os.Open(sourcePath)
	if err != nil {
		return err
	}
	defer source.Close()
	destination, err := os.OpenFile(destinationPath, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0600)
	if err != nil {
		return err
	}
	_, copyErr := io.Copy(destination, source)
	closeErr := destination.Close()
	if copyErr != nil {
		return copyErr
	}
	return closeErr
}

// Fields which label catalog records, rather than refer to a pack's contents.
var globalCatalogLabels = map[string]map[string]bool{
	"m_asset_package_mapping": {"pack_name": true, "package_key": true},
	"m_asset_package":         {"package_key": true, "version": true},
	"m_asset_pack":            {"pack_name": true},
	"pack_category":           {"pack_name": true},
}

func globalCatalogReferences(db jpGlobalQueryer, names map[string]bool, labels map[string]map[string]bool) (map[string]bool, error) {
	tables, err := jpGlobalTables(db, "main")
	if err != nil {
		return nil, err
	}
	found := make(map[string]bool)
	for table, name := range tables {
		columns, err := jpGlobalColumns(db, "main", name)
		if err != nil {
			return nil, err
		}
		var fields []string
		for _, column := range columns {
			if labels[table][strings.ToLower(column.name)] {
				continue
			}
			kind := column.kind
			if kind != "" && !strings.Contains(kind, "TEXT") && !strings.Contains(kind, "CHAR") &&
				!strings.Contains(kind, "CLOB") && !strings.Contains(kind, "BLOB") {
				continue
			}
			fields = append(fields, quoteJPGlobalIdentifier(column.name))
		}
		if len(fields) == 0 {
			continue
		}
		rows, err := db.Query("SELECT " + strings.Join(fields, ", ") + " FROM main." + quoteJPGlobalIdentifier(name))
		if err != nil {
			return nil, err
		}
		values := make([]sql.RawBytes, len(fields))
		destinations := make([]any, len(fields))
		for index := range values {
			destinations[index] = &values[index]
		}
		for rows.Next() {
			if err := rows.Scan(destinations...); err != nil {
				rows.Close()
				return nil, err
			}
			for _, value := range values {
				markCatalogPackTokens(value, names, found)
			}
		}
		err = rows.Err()
		rows.Close()
		if err != nil {
			return nil, err
		}
	}
	return found, nil
}

// Some owner references store a path or a token in a larger field.
func markCatalogPackTokens(value []byte, names, found map[string]bool) {
	start := 0
	for end, char := range value {
		if char >= '0' && char <= '9' || char >= 'A' && char <= 'Z' || char >= 'a' && char <= 'z' {
			continue
		}
		if end-start == 6 && names[string(value[start:end])] {
			found[string(value[start:end])] = true
		}
		start = end + 1
	}
	if len(value)-start == 6 && names[string(value[start:])] {
		found[string(value[start:])] = true
	}
}

func (p *GlobalDownloadCatalogPolicy) pruneCatalog(path, officialPath string, approved []string) (int64, error) {
	db, err := openExisting(path)
	if err != nil {
		return 0, err
	}
	defer db.Close()
	absolute, err := filepath.Abs(officialPath)
	if err != nil {
		return 0, err
	}
	uri := databaseFileURL(filepath.ToSlash(absolute))
	uri.RawQuery = url.Values{"mode": {"ro"}, "immutable": {"1"}}.Encode()
	if _, err = db.Exec("ATTACH DATABASE ? AS official", uri.String()); err != nil {
		return 0, err
	}
	tx, err := db.Begin()
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()

	plan, err := jpGlobalPlan(tx, "main", tx, "official", true)
	if err != nil {
		// A custom catalog with different columns is outside the audited schema.
		return 0, nil
	}
	officialTables, err := jpGlobalTables(tx, "official")
	if err != nil {
		return 0, err
	}
	if len(plan) != len(officialTables) {
		// A missing source lookup table would make the replacement proof incomplete.
		return 0, nil
	}
	var hasTriggers bool
	if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM main.sqlite_master WHERE type = 'trigger')").Scan(&hasTriggers); err != nil || hasTriggers {
		return 0, err
	}
	names := make(map[string]bool, len(approved))
	approvedNames := make(map[string]bool, len(approved))
	for _, name := range approved {
		names[name] = true
		approvedNames[name] = true
	}
	// A JP row that lost to a Global row for the same asset leaves its pack in the
	// download lists although nothing in this catalog reads it. Those packs grew
	// the Light ("main") and full downloads by about 1 GB.
	jpPacks, err := globalCatalogJPPacks(tx, p.jpPacks[officialPath])
	if err != nil {
		return 0, err
	}
	for _, name := range jpPacks {
		names[name] = true
	}
	references, err := globalCatalogReferences(tx, names, globalCatalogLabels)
	if err != nil {
		return 0, err
	}
	for _, statement := range []string{
		"CREATE TEMP TABLE candidates (pack_name TEXT PRIMARY KEY)",
		"CREATE TEMP TABLE alternatives (pack_name TEXT NOT NULL, replacement TEXT, head INTEGER, size INTEGER)",
		"CREATE TEMP TABLE removals (package_key TEXT NOT NULL, pack_name TEXT NOT NULL, PRIMARY KEY (package_key, pack_name))",
	} {
		if _, err := tx.Exec(statement); err != nil {
			return 0, err
		}
	}
	insert, err := tx.Prepare("INSERT INTO temp.candidates VALUES (?)")
	if err != nil {
		return 0, err
	}
	for _, name := range approved {
		if p.masterReferences[name] || references[name] {
			continue
		}
		if _, err := insert.Exec(name); err != nil {
			insert.Close()
			return 0, err
		}
	}
	if err := insert.Close(); err != nil {
		return 0, err
	}
	if _, err := tx.Exec("CREATE TEMP TABLE unused (pack_name TEXT PRIMARY KEY)"); err != nil {
		return 0, err
	}
	insert, err = tx.Prepare("INSERT INTO temp.unused VALUES (?)")
	if err != nil {
		return 0, err
	}
	for _, name := range jpPacks {
		if approvedNames[name] || p.masterReferences[name] || references[name] {
			continue
		}
		if _, err := insert.Exec(name); err != nil {
			insert.Close()
			return 0, err
		}
	}
	if err := insert.Close(); err != nil {
		return 0, err
	}

	for _, table := range plan {
		if !isGlobalCatalogRangeTable(table) {
			continue
		}
		_, err := tx.Exec("INSERT INTO temp.alternatives " +
			"SELECT j.pack_name, g.pack_name, g.head, g.size FROM official." + quoteJPGlobalIdentifier(table.sourceName) +
			" AS j JOIN temp.candidates AS names ON names.pack_name = j.pack_name LEFT JOIN main." +
			quoteJPGlobalIdentifier(table.name) + " AS g ON g.asset_path = j.asset_path")
		if err != nil {
			return 0, fmt.Errorf("%s: %w", table.name, err)
		}
	}
	for _, statement := range globalCatalogRemovalStatements {
		if _, err := tx.Exec(statement); err != nil {
			return 0, err
		}
	}
	changed, err := globalCatalogPackageChanges(tx)
	if err != nil || len(changed) == 0 {
		return 0, err
	}
	result, err := tx.Exec(`DELETE FROM main.m_asset_package_mapping
		WHERE (package_key, pack_name) IN (SELECT package_key, pack_name FROM temp.removals)`)
	if err != nil {
		return 0, err
	}
	count, err := result.RowsAffected()
	if err != nil {
		return 0, err
	}
	columns := jpGlobalMappingColumns(plan)
	for _, packageKey := range changed {
		var remaining int64
		if err = tx.QueryRow("SELECT COUNT(*) FROM main.m_asset_package_mapping WHERE package_key = ?", packageKey).Scan(&remaining); err != nil {
			return 0, err
		}
		if err = writeJPGlobalPackage(tx, columns, packageKey, remaining); err != nil {
			return 0, err
		}
	}
	return count, tx.Commit()
}

// globalCatalogJPPacks lists the packs of the JP source that this catalog maps.
// official holds the JP source's pack names when the policy already read them.
func globalCatalogJPPacks(tx *sql.Tx, official []string) ([]string, error) {
	if official == nil {
		var err error
		if official, err = catalogPackNames(tx, "official", nil); err != nil {
			return nil, err
		}
	}
	keep := make(map[string]bool, len(official))
	for _, name := range official {
		keep[name] = true
	}
	return catalogPackNames(tx, "main", keep)
}

func isGlobalCatalogRangeTable(table jpGlobalTable) bool {
	columns := make(map[string]bool, len(table.columns))
	for _, column := range table.columns {
		columns[strings.ToLower(column.name)] = true
	}
	return columns["asset_path"] && columns["pack_name"] && columns["head"] && columns["size"]
}

var globalCatalogRemovalStatements = []string{
	"CREATE INDEX temp.alternatives_pack ON alternatives(pack_name)",
	// An owner may have changed a mapping, retained a new membership, or set a
	// different local pack policy. Preserve the pack in every package in that case.
	`DELETE FROM temp.candidates WHERE pack_name IN (
		SELECT g.pack_name FROM main.m_asset_package_mapping AS g
		JOIN temp.candidates AS c ON c.pack_name = g.pack_name
		LEFT JOIN official.m_asset_package_mapping AS j
			ON j.package_key = g.package_key AND j.pack_name = g.pack_name
			AND j.file_size = g.file_size AND j.metapack_name IS g.metapack_name
			AND j.metapack_offset = g.metapack_offset AND j.category = g.category
		WHERE j.pack_name IS NULL
		UNION ALL
		SELECT c.pack_name FROM temp.candidates AS c
		LEFT JOIN main.m_asset_pack AS g ON g.pack_name = c.pack_name
		LEFT JOIN official.m_asset_pack AS j ON j.pack_name = c.pack_name
		WHERE g.auto_delete IS NOT j.auto_delete OR g.pack_name IS NULL
	)`,
	// Every translated lookup must resolve to a distinct, complete file range
	// already selected by this same package. Keep the JP edge on any ambiguity.
	`INSERT INTO temp.removals
		SELECT g.package_key, g.pack_name FROM main.m_asset_package_mapping AS g
		JOIN temp.candidates AS c ON c.pack_name = g.pack_name
		WHERE EXISTS (SELECT 1 FROM temp.alternatives AS a WHERE a.pack_name = g.pack_name)
		AND NOT EXISTS (
			SELECT 1 FROM temp.alternatives AS a
			LEFT JOIN main.m_asset_package_mapping AS keep
				ON keep.package_key = g.package_key AND keep.pack_name = a.replacement
			LEFT JOIN main.metapack AS meta ON meta.metapack_name = keep.metapack_name
			WHERE a.pack_name = g.pack_name AND (
				keep.pack_name IS NULL OR keep.pack_name = g.pack_name
				OR a.head IS NULL OR a.size IS NULL OR a.head < 0 OR a.size <= 0
				OR a.head > keep.file_size - a.size
				OR (keep.metapack_name IS NOT NULL AND (
					meta.metapack_name IS NULL OR keep.metapack_offset < 0
					OR keep.metapack_offset > meta.file_size - keep.file_size
				))
			)
		)`,
	// An unused JP pack leaves only where every mapping of it is still the JP
	// row, outside a metapack, with the JP keep policy; anything else is an
	// owner's choice and stays.
	`DELETE FROM temp.unused WHERE pack_name IN (
		SELECT g.pack_name FROM main.m_asset_package_mapping AS g
		JOIN temp.unused AS u ON u.pack_name = g.pack_name
		LEFT JOIN official.m_asset_package_mapping AS j
			ON j.package_key = g.package_key AND j.pack_name = g.pack_name
			AND j.file_size = g.file_size AND j.metapack_name IS g.metapack_name
			AND j.metapack_offset = g.metapack_offset AND j.category = g.category
		WHERE j.pack_name IS NULL OR g.metapack_name IS NOT NULL
		UNION ALL
		SELECT u.pack_name FROM temp.unused AS u
		LEFT JOIN main.m_asset_pack AS g ON g.pack_name = u.pack_name
		LEFT JOIN official.m_asset_pack AS j ON j.pack_name = u.pack_name
		WHERE g.auto_delete IS NOT j.auto_delete OR g.pack_name IS NULL
	)`,
	`INSERT OR IGNORE INTO temp.removals
		SELECT g.package_key, g.pack_name FROM main.m_asset_package_mapping AS g
		JOIN temp.unused AS u ON u.pack_name = g.pack_name`,
}

func globalCatalogPackageChanges(tx *sql.Tx) ([]string, error) {
	rows, err := tx.Query("SELECT DISTINCT package_key FROM temp.removals ORDER BY package_key")
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	var changed []string
	for rows.Next() {
		var key string
		if err := rows.Scan(&key); err != nil {
			return nil, err
		}
		changed = append(changed, key)
	}
	return changed, rows.Err()
}
