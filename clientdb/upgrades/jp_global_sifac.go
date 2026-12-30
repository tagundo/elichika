package upgrades

import (
	"bytes"
	"compress/zlib"
	"database/sql"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"strings"
)

// SIFAC songs and stages are region-local.
//
// sifac_install.py installs them for GL and JP separately, and both regions use the same ids. Copied
// into GL, a JP installation would put songs into GL that nobody installed there, with JP's names for
// the packs of the game, and a second record beside GL's own. So the merge leaves out the tables that
// record an installation, every row of the installed part of the catalog (kept in _elichika_sifac_bank
// and, for the iOS catalog, in _elichika_sifac_ios) and what belongs to its songs: difficulty aliases,
// an added chart, and the 3D assets of stage slots with their packages.
const jpGlobalSIFACTables = "_elichika_sifac_"

// maxSIFACRecord bounds what a record unpacks to (the whole catalog has about 3 MB).
const maxSIFACRecord = 64 << 20

type jpGlobalSIFACTable struct {
	Columns []string
	Rows    [][]any
}

// UnmarshalJSON reads [columns, rows].
func (table *jpGlobalSIFACTable) UnmarshalJSON(data []byte) error {
	return json.Unmarshal(data, &[]any{&table.Columns, &table.Rows})
}

// jpGlobalSIFAC is what a JP installation owns: database file, table, rows.
type jpGlobalSIFAC struct {
	id        string // of the installed part of the catalog, "" without an installation
	databases map[string]map[string]jpGlobalSIFACTable
	songs     []any            // live ids
	mains     map[string][]any // asset catalog: version and pack_num its package "main" had before
}

func readJPGlobalSIFACRecord(db *sql.DB, table, column string, result any) (bool, error) {
	var exists bool
	if err := db.QueryRow("SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?)", table).Scan(&exists); err != nil || !exists {
		return false, err
	}
	var packed []byte
	if err := db.QueryRow("SELECT " + column + " FROM " + quoteJPGlobalIdentifier(table)).Scan(&packed); err == sql.ErrNoRows {
		return false, nil
	} else if err != nil {
		return false, fmt.Errorf("%s: %w", table, err)
	}
	reader, err := zlib.NewReader(bytes.NewReader(packed))
	if err != nil {
		return false, fmt.Errorf("%s: %w", table, err)
	}
	defer reader.Close()
	if err = json.NewDecoder(io.LimitReader(reader, maxSIFACRecord)).Decode(result); err != nil {
		return false, fmt.Errorf("%s: %w", table, err)
	}
	return true, nil
}

// readJPGlobalSIFAC reads the installation from a JP masterdata. Without one, nothing is left out.
func readJPGlobalSIFAC(path string) (jpGlobalSIFAC, error) {
	var result jpGlobalSIFAC
	if _, err := os.Stat(path); os.IsNotExist(err) {
		return result, nil
	} else if err != nil {
		return result, err
	}
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		return result, err
	}
	defer db.Close()
	var bank struct {
		Tables map[string]map[string]jpGlobalSIFACTable `json:"tables"`
	}
	if found, err := readJPGlobalSIFACRecord(db, jpGlobalSIFACTables+"bank", "snapshot", &bank); err != nil || !found {
		return result, err
	}
	if err = db.QueryRow("SELECT id FROM " + jpGlobalSIFACTables + "bank").Scan(&result.id); err != nil {
		return result, err
	}
	var record struct {
		IOS  map[string]map[string]jpGlobalSIFACTable `json:"ios"`
		Main map[string]struct {
			Before []any `json:"before"`
		} `json:"main"`
	}
	if _, err = readJPGlobalSIFACRecord(db, jpGlobalSIFACTables+"ios", "record", &record); err != nil {
		return result, err
	}
	result.databases = bank.Tables
	for name, tables := range record.IOS {
		result.databases[name] = tables
	}
	result.mains = map[string][]any{}
	for schema, version := range record.Main {
		if len(version.Before) == 2 {
			_, values := jpGlobalSIFACIn("", version.Before)
			result.mains[schema+".db"] = values
		}
	}
	for _, row := range result.databases["masterdata.db"]["m_live"].Rows {
		if len(row) != 0 {
			result.songs = append(result.songs, row[0])
		}
	}
	return result, nil
}

// jpGlobalSIFACIn is "column IN (values)", with whole numbers as integers.
func jpGlobalSIFACIn(expression string, values []any) (string, []any) {
	args := make([]any, len(values))
	for index, value := range values {
		if number, ok := value.(float64); ok {
			value = int64(number)
		}
		args[index] = value
	}
	return expression + " IN (" + strings.TrimSuffix(strings.Repeat("?, ", len(values)), ", ") + ")", args
}

// exclusion is the extra WHERE condition that keeps the installation's rows of one table in JP. The
// first column of a catalog table says what a row belongs to.
func (s jpGlobalSIFAC) exclusion(database string, table jpGlobalTable) (string, []any) {
	owned, ok := s.databases[database][strings.ToLower(table.name)]
	if !ok || len(owned.Columns) == 0 {
		return "", nil
	}
	column := jpGlobalColumnName(table, owned.Columns[0])
	if column == "" {
		return "", nil
	}
	var conditions []string
	var args []any
	add := func(expression string, values []any) {
		if len(values) != 0 {
			condition, more := jpGlobalSIFACIn(expression, values)
			conditions, args = append(conditions, condition), append(args, more...)
		}
	}
	keys, shared := []any{}, []any{}
	pack := -1
	for index, name := range owned.Columns {
		if name == "pack_name" {
			pack = index
		}
	}
	for _, row := range owned.Rows {
		if len(row) != len(owned.Columns) {
			continue
		}
		if row[0] == "main" && pack > 0 {
			shared = append(shared, row[pack]) // one pack in the package every client has
		} else if row[0] != "main" {
			keys = append(keys, row[0])
		}
	}
	for _, song := range s.songs {
		if number, ok := song.(float64); ok && owned.Columns[0] == "package_key" {
			keys = append(keys, fmt.Sprintf("live:%d", int64(number)*100+2), fmt.Sprintf("live:%d", int64(number)*100+3))
		}
	}
	add(column, keys)
	if database == "masterdata.db" && !strings.EqualFold(table.name, "m_live_stage") {
		// 3D assets are live*100+n, charts live*1000+n, and their gimmicks live*10000+n.
		for _, digits := range []string{"100", "1000", "10000"} {
			add(column+" / "+digits, s.songs)
		}
	}
	if len(shared) != 0 {
		condition, more := jpGlobalSIFACIn(jpGlobalColumnName(table, "pack_name"), shared)
		conditions, args = append(conditions, column+" = 'main' AND "+condition), append(args, more...)
	}
	if len(conditions) == 0 {
		return "", nil
	}
	return " AND NOT (" + strings.Join(conditions, " OR ") + ")", args
}

// withoutSIFACText drops the song titles of a JP installation from a dictionary's rows.
func (s jpGlobalSIFAC) withoutSIFACText(database string, rows []jpGlobalDictionaryRow) []jpGlobalDictionaryRow {
	owned := map[string]bool{}
	for _, row := range s.databases[database]["m_dictionary"].Rows {
		if len(row) != 0 {
			if key, ok := row[0].(string); ok {
				owned[key] = true
			}
		}
	}
	if len(owned) == 0 {
		return rows
	}
	kept := make([]jpGlobalDictionaryRow, 0, len(rows))
	for _, row := range rows {
		if !owned[row.id] {
			kept = append(kept, row)
		}
	}
	return kept
}

// withoutPacks drops the packs of a JP installation from the names of a JP asset catalog.
func (s jpGlobalSIFAC) withoutPacks(database string, names []string) []string {
	owned := map[any]bool{}
	for _, row := range s.databases[database]["m_asset_pack"].Rows {
		if len(row) != 0 {
			owned[row[0]] = true
		}
	}
	if len(owned) == 0 {
		return names
	}
	kept := make([]string, 0, len(names))
	for _, name := range names {
		if !owned[name] {
			kept = append(kept, name)
		}
	}
	return kept
}

// besideStock tells whether a JP asset catalog holds the reviewed content and, beside it, only the rows
// of a SIFAC installation. After its removal the rows are the reviewed ones again, but not the file. The
// content takes seconds to read, so it is noted beside the file, whose SHA-256 is sha.
func (s jpGlobalSIFAC) besideStock(path, sha, content string) (bool, error) {
	database := filepath.Base(path)
	if content == "" {
		return false, nil
	}
	if note := readJPGlobalChecked(path)[database]; note[0] != "" && note[1] == sha+" "+s.id {
		return note[0] == content, nil
	}
	found, err := catalogContentFingerprint(path, func(name string, columns []jpGlobalColumn) (string, []any) {
		exclusion, more := s.exclusion(database, jpGlobalTable{name: name, columns: columns})
		var fields []string
		var args []any
		for _, column := range columns {
			field := quoteJPGlobalIdentifier(column.name)
			if name == "m_asset_package" && s.mains[database] != nil && (column.name == "version" || column.name == "pack_num") {
				// The installation counted the package every client has again.
				args = append(args, s.mains[database][map[string]int{"version": 0, "pack_num": 1}[column.name]])
				field = "CASE package_key WHEN 'main' THEN ? ELSE " + field + " END AS " + field
			}
			fields = append(fields, field)
		}
		return "SELECT " + strings.Join(fields, ", ") + " FROM main." + quoteJPGlobalIdentifier(name) + " WHERE true" + exclusion, append(args, more...)
	})
	if err != nil {
		return false, err
	}
	writeJPGlobalChecked(path, found, sha+" "+s.id)
	return found == content, nil
}

// A changed JP database that has nothing new for GL leaves the GL databases as they are, marker
// included: clients would download every rewritten database again. What was checked is noted beside
// them instead. An entry names the marker the GL database had, so a restored database is checked anew.
const jpGlobalCheckedFile = ".jp-global-checked.json"

type jpGlobalChecked map[string][2]string // GL database: its marker, the JP fingerprint; for a JP one see besideStock

func jpGlobalCheckedPath(target string) string {
	return filepath.Join(filepath.Dir(target), jpGlobalCheckedFile)
}

func readJPGlobalChecked(target string) jpGlobalChecked {
	checked := jpGlobalChecked{}
	if data, err := os.ReadFile(jpGlobalCheckedPath(target)); err == nil && json.Unmarshal(data, &checked) != nil {
		return jpGlobalChecked{}
	}
	return checked
}

// writeJPGlobalChecked is best effort: without the note the next start only checks again.
func writeJPGlobalChecked(target, marker, fingerprint string) {
	checked := readJPGlobalChecked(target)
	checked[filepath.Base(target)] = [2]string{marker, fingerprint}
	data, err := json.Marshal(checked)
	if err != nil {
		return
	}
	file, err := os.CreateTemp(filepath.Dir(target), jpGlobalCheckedFile+"-*")
	if err != nil {
		return
	}
	defer os.Remove(file.Name())
	_, err = file.Write(data)
	if closed := file.Close(); err == nil && closed == nil {
		os.Rename(file.Name(), jpGlobalCheckedPath(target))
	}
}

// jpGlobalMarkerOf is the JP fingerprint in a GL database's marker, "" without one of this algorithm.
func jpGlobalMarkerOf(query jpGlobalQueryer) (string, error) {
	var exists bool
	if err := query.QueryRow("SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?)", jpGlobalMarker).Scan(&exists); err != nil || !exists {
		return "", err
	}
	var marker string
	err := query.QueryRow("SELECT source_sha FROM "+quoteJPGlobalIdentifier(jpGlobalMarker)+" WHERE id = 1 AND algorithm_version = ?", jpGlobalAlgorithm).Scan(&marker)
	if err == sql.ErrNoRows {
		return "", nil
	}
	return marker, err
}
