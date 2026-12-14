package upgrades

// SIFAC song x stage links (assetdata/sifac_stage_links.go): which library stage an installed SIFAC
// MV plays.
//
// Every SIFAC MV is installed with its own ported stage, and that stays the default. The server
// admin page (webui/admin/sifac_stages.go) saves the player's choice per song in
// SIFACStageChoicesFile next to config.json. At server start, after the other catalog upgrades and
// before the client catalogs are published, SIFACStageLinks makes the GL Android catalogs follow
// the choices:
//
//   - A song set to a stage whose link lists it (a gate-passing build of that song on that stage,
//     matching receipt or a proven metadata-only revision) plays that build:
//     the song's stage row and Timeline rows name the link files (whole files, metapack NULL), with
//     the build's dependency rows, its packages' mappings, versions and m_asset_pack rows. iOS
//     catalogs, masterdata rows and the song's own pack files are not changed.
//   - A song set back to its own stage, a choice that this build does not link (no gate-passing
//     build of the pair, a stale link, a link for another installed version) and a link whose files
//     changed (a new link version: the rows are rebound) first get the exact rows back that the swap
//     replaced. The swap is checked first: rows that changed since are left alone and reported.
//
// What the server swapped is kept in GL masterdata (sifacStageAppliedTable), in the same
// transaction as the rows; Install MV and Remove MV refuse a song while it plays another stage
// (sifac_stage_links.require_own_stage). With no choices and no swapped song nothing is written.

import (
	"crypto/sha1"
	"database/sql"
	"encoding/base64"
	"encoding/hex"
	"encoding/json"
	"errors"
	"fmt"
	"net/url"
	"os"
	"path/filepath"
	"sort"
	"strconv"
	"strings"

	"elichika/assetdata"
)

const (
	// SIFACStageChoicesFile is the admin page's choice file, next to config.json (config.DataPath).
	SIFACStageChoicesFile   = "sifac_stage_choices.json"
	sifacStageChoicesSchema = "elichika.sifac-stage-choices/1"
	sifacStageAppliedTable  = "_elichika_sifac_stage_applied"
	sifacStageAppliedFormat = "elichika.sifac-stage-applied/1"
	sifacStageReceipts      = "_elichika_mv_song_pack_receipt"
	sifacStageMaxChoices    = 4096
)

// sifacStageCatalogs are the GL Android asset catalogs. A link file is an Android bundle; iOS
// catalogs keep the song's stock stage pack.
var sifacStageCatalogs = []string{"asset_a_en.db", "asset_a_ko.db", "asset_a_zh.db"}

// sifacStagePackColumns are the catalog columns that name a pack.
var sifacStagePackColumns = []string{"pack_name", "acb_pack_name", "awb_pack_name", "metapack_name"}

// SIFACStageChoices maps a live id to the chosen stage id. A song that is not listed plays its own stage.
type SIFACStageChoices map[int64]string

type sifacStageChoicesFile struct {
	Schema string            `json:"schema"`
	Songs  map[string]string `json:"songs"`
}

// ReadSIFACStageChoices reads the choice file. A missing file holds no choice.
func ReadSIFACStageChoices(path string) (SIFACStageChoices, error) {
	data, err := os.ReadFile(path)
	if os.IsNotExist(err) {
		return SIFACStageChoices{}, nil
	} else if err != nil {
		return nil, err
	}
	var file sifacStageChoicesFile
	decoder := json.NewDecoder(strings.NewReader(string(data)))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&file); err != nil {
		return nil, fmt.Errorf("%s: %w", filepath.Base(path), err)
	}
	if file.Schema != sifacStageChoicesSchema {
		return nil, fmt.Errorf("%s: unsupported schema %q", filepath.Base(path), file.Schema)
	}
	if len(file.Songs) > sifacStageMaxChoices {
		return nil, fmt.Errorf("%s: more than %d songs", filepath.Base(path), sifacStageMaxChoices)
	}
	choices := SIFACStageChoices{}
	for key, stage := range file.Songs {
		live, err := strconv.ParseInt(key, 10, 64)
		if err != nil || strconv.FormatInt(live, 10) != key || live < assetdata.SIFACStageLinkMinLiveID ||
			live > assetdata.SIFACStageLinkMaxLiveID {
			return nil, fmt.Errorf("%s: %q is not an MV song id", filepath.Base(path), key)
		}
		if !assetdata.ValidSIFACStageID(stage) {
			return nil, fmt.Errorf("%s: %q is not a stage id", filepath.Base(path), stage)
		}
		choices[live] = stage
	}
	return choices, nil
}

// WriteSIFACStageChoices replaces the choice file atomically.
func WriteSIFACStageChoices(path string, choices SIFACStageChoices) error {
	file := sifacStageChoicesFile{Schema: sifacStageChoicesSchema, Songs: map[string]string{}}
	for live, stage := range choices {
		if !assetdata.ValidSIFACStageID(stage) || live < assetdata.SIFACStageLinkMinLiveID || live > assetdata.SIFACStageLinkMaxLiveID {
			return fmt.Errorf("invalid choice %d: %q", live, stage)
		}
		file.Songs[strconv.FormatInt(live, 10)] = stage
	}
	data, err := json.MarshalIndent(file, "", "  ")
	if err != nil {
		return err
	}
	directory := filepath.Dir(path)
	temporary, err := os.CreateTemp(directory, "."+filepath.Base(path)+".*.tmp")
	if err != nil {
		return err
	}
	defer os.Remove(temporary.Name())
	if _, err = temporary.Write(append(data, '\n')); err == nil {
		err = temporary.Sync()
	}
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err != nil {
		return err
	}
	return os.Rename(temporary.Name(), path)
}

// SIFACStageLinkReport says what a server start changed.
type SIFACStageLinkReport struct {
	Applied, Restored int
	// Notes name every song whose choice was not (or no longer) applied, and why.
	Notes []string
}

// sifacStageRefusal is a song-level reason: that song is left as it is and the others go on.
type sifacStageRefusal struct{ reason string }

func (r sifacStageRefusal) Error() string { return r.reason }

func sifacStageRefuse(format string, args ...any) error {
	return sifacStageRefusal{fmt.Sprintf(format, args...)}
}

type sifacStageApplied struct {
	live  int64
	stage string
	link  string
	state string
}

type sifacStageSongPlan struct {
	live    int64
	restore *sifacStageApplied
	apply   *assetdata.SIFACStageSongLink
	// reason for a choice that falls back to the song's own stage
	fallback string
}

// SIFACStageLinks brings the GL Android catalogs in glDir in line with the choice file.
func SIFACStageLinks(glDir, choicesPath string, library assetdata.SIFACStageLibrary) (SIFACStageLinkReport, error) {
	var report SIFACStageLinkReport
	master := filepath.Join(glDir, "masterdata.db")
	if _, err := os.Stat(master); os.IsNotExist(err) {
		return report, nil
	} else if err != nil {
		return report, err
	}
	choices, err := ReadSIFACStageChoices(choicesPath)
	if err != nil {
		// Unknown intent: change nothing, so a damaged file never undoes a swap by itself.
		return report, err
	}
	db, err := openExisting(master)
	if err != nil {
		return report, err
	}
	defer db.Close()
	applied, err := readSIFACStageApplied(db)
	if err != nil {
		return report, err
	}
	plans := planSIFACStageSongs(choices, applied, library)
	for _, plan := range plans {
		if plan.fallback != "" && plan.restore == nil {
			report.Notes = append(report.Notes, plan.fallback)
		}
	}
	work := plans[:0]
	for _, plan := range plans {
		if plan.restore != nil || plan.apply != nil {
			work = append(work, plan)
		}
	}
	if len(work) == 0 {
		return report, nil
	}

	catalogs := map[string]string{} // catalog file -> attached schema
	for index, name := range sifacStageCatalogs {
		path := filepath.Join(glDir, name)
		if _, err := os.Stat(path); os.IsNotExist(err) {
			continue
		} else if err != nil {
			return report, err
		}
		abs, err := filepath.Abs(path)
		if err != nil {
			return report, err
		}
		uri := databaseFileURL(filepath.ToSlash(abs))
		uri.RawQuery = url.Values{"mode": {"rw"}}.Encode()
		schema := "sifac_catalog_" + strconv.Itoa(index)
		if _, err = db.Exec("ATTACH DATABASE ? AS "+schema, uri.String()); err != nil {
			return report, err
		}
		catalogs[name] = schema
	}
	// One commit over masterdata and every catalog is atomic only with a rollback journal.
	for _, schema := range append([]string{"main"}, sortedSIFACValues(catalogs)...) {
		var mode string
		if err := db.QueryRow("PRAGMA " + schema + ".journal_mode").Scan(&mode); err != nil {
			return report, err
		}
		if mode = strings.ToLower(mode); mode != "delete" && mode != "truncate" && mode != "persist" {
			return report, fmt.Errorf("a GL catalog uses journal mode %s; a rollback journal is required", mode)
		}
	}
	tx, err := db.Begin()
	if err != nil {
		return report, err
	}
	defer tx.Rollback()
	if _, err = tx.Exec("CREATE TABLE IF NOT EXISTS main." + sifacStageAppliedTable +
		" (live_id INTEGER PRIMARY KEY, stage_id TEXT NOT NULL, link TEXT NOT NULL, state TEXT NOT NULL)"); err != nil {
		return report, err
	}
	for _, plan := range work {
		restored, appliedNow, note, err := runSIFACStageSongPlan(tx, catalogs, plan)
		if err != nil {
			return SIFACStageLinkReport{}, fmt.Errorf("MV %d: %w", plan.live, err)
		}
		if restored {
			report.Restored++
		}
		if appliedNow {
			report.Applied++
		}
		if note != "" {
			report.Notes = append(report.Notes, note)
		}
	}
	return report, tx.Commit()
}

func sortedSIFACValues(values map[string]string) []string {
	out := make([]string, 0, len(values))
	for _, value := range values {
		out = append(out, value)
	}
	sort.Strings(out)
	return out
}

func readSIFACStageApplied(db *sql.DB) (map[int64]sifacStageApplied, error) {
	applied := map[int64]sifacStageApplied{}
	var exists bool
	if err := db.QueryRow("SELECT EXISTS(SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?)",
		sifacStageAppliedTable).Scan(&exists); err != nil || !exists {
		return applied, err
	}
	rows, err := db.Query("SELECT live_id, stage_id, link, state FROM main." + sifacStageAppliedTable)
	if err != nil {
		return nil, err
	}
	defer rows.Close()
	for rows.Next() {
		var row sifacStageApplied
		if err := rows.Scan(&row.live, &row.stage, &row.link, &row.state); err != nil {
			return nil, err
		}
		applied[row.live] = row
	}
	return applied, rows.Err()
}

func planSIFACStageSongs(choices SIFACStageChoices, applied map[int64]sifacStageApplied, library assetdata.SIFACStageLibrary) []sifacStageSongPlan {
	lives := map[int64]bool{}
	for live := range choices {
		lives[live] = true
	}
	for live := range applied {
		lives[live] = true
	}
	ordered := make([]int64, 0, len(lives))
	for live := range lives {
		ordered = append(ordered, live)
	}
	sort.Slice(ordered, func(i, j int) bool { return ordered[i] < ordered[j] })
	var plans []sifacStageSongPlan
	for _, live := range ordered {
		plan := sifacStageSongPlan{live: live}
		if stage, chosen := choices[live]; chosen {
			if link, found := library.FindSongLink(stage, live); found {
				plan.apply = &link
			} else {
				plan.fallback = fmt.Sprintf("MV %d plays its own stage: this build has no gate-passing build of it on %s", live, stage)
			}
		}
		if current, found := applied[live]; found {
			if plan.apply != nil && current.stage == plan.apply.StageID && current.link == assetdata.CanonicalSIFACStageSongLink(*plan.apply) {
				continue // already in place
			}
			current := current
			plan.restore = &current
		}
		plans = append(plans, plan)
	}
	return plans
}

// runSIFACStageSongPlan restores and/or applies one song inside a savepoint. A refusal rolls that
// step back and becomes a note; any other error stops the whole transaction.
func runSIFACStageSongPlan(tx *sql.Tx, catalogs map[string]string, plan sifacStageSongPlan) (restored, applied bool, note string, err error) {
	step := func(name string, run func() error) (bool, string, error) {
		if _, err := tx.Exec("SAVEPOINT " + name); err != nil {
			return false, "", err
		}
		err := run()
		var refusal sifacStageRefusal
		if errors.As(err, &refusal) {
			if _, err := tx.Exec("ROLLBACK TO " + name); err != nil {
				return false, "", err
			}
			_, err = tx.Exec("RELEASE " + name)
			return false, refusal.reason, err
		}
		if err != nil {
			return false, "", err
		}
		_, err = tx.Exec("RELEASE " + name)
		return err == nil, "", err
	}
	if plan.restore != nil {
		var reason string
		restored, reason, err = step("sifac_restore", func() error { return restoreSIFACStageSong(tx, catalogs, *plan.restore) })
		if err != nil {
			return false, false, "", err
		}
		if !restored {
			return false, false, fmt.Sprintf("MV %d keeps %s: its catalog rows changed after the swap, so they were not swapped back (%s)",
				plan.live, plan.restore.stage, reason), nil
		}
	}
	if plan.apply != nil {
		var reason string
		applied, reason, err = step("sifac_apply", func() error { return applySIFACStageSong(tx, catalogs, *plan.apply) })
		if err != nil {
			return restored, false, "", err
		}
		if !applied {
			return restored, false, fmt.Sprintf("MV %d plays its own stage: %s was not applied (%s)", plan.live, plan.apply.StageID, reason), nil
		}
	} else if plan.fallback != "" {
		note = plan.fallback
	}
	return restored, applied, note, nil
}

// ---------------------------------------------------------------- row images

// A row set is every row of one table whose column holds one of values: the unit the swap records
// before and after, and restores exactly.
type sifacStageRowSet struct {
	Table   string     `json:"table"`
	Column  string     `json:"column"`
	Values  []string   `json:"values"`
	Columns []string   `json:"columns"`
	Before  [][]string `json:"before"`
	After   [][]string `json:"after"`
}

type sifacStageAppliedState struct {
	Format   string                        `json:"format"`
	Catalogs map[string][]sifacStageRowSet `json:"catalogs"`
}

// sifacStageEncode keeps a SQLite value with its storage class: n(ull), i(nteger), f(loat), s(tring), b(lob).
func sifacStageEncode(value any) (string, error) {
	switch v := value.(type) {
	case nil:
		return "n", nil
	case int64:
		return "i" + strconv.FormatInt(v, 10), nil
	case float64:
		return "f" + strconv.FormatFloat(v, 'g', -1, 64), nil
	case string:
		return "s" + v, nil
	case []byte:
		return "b" + base64.StdEncoding.EncodeToString(v), nil
	}
	return "", sifacStageRefuse("a catalog value of type %T cannot be recorded", value)
}

func sifacStageDecode(text string) (any, error) {
	if text == "" {
		return nil, errors.New("empty recorded value")
	}
	switch text[0] {
	case 'n':
		return nil, nil
	case 'i':
		return strconv.ParseInt(text[1:], 10, 64)
	case 'f':
		return strconv.ParseFloat(text[1:], 64)
	case 's':
		return text[1:], nil
	case 'b':
		return base64.StdEncoding.DecodeString(text[1:])
	}
	return nil, fmt.Errorf("unknown recorded value %q", text[:1])
}

func sifacStageTableColumns(tx *sql.Tx, schema, table string) ([]string, error) {
	columns, err := jpGlobalColumns(tx, schema, table)
	if err != nil {
		return nil, err
	}
	names := make([]string, 0, len(columns))
	for _, column := range columns {
		names = append(names, column.name)
	}
	return names, nil
}

func sifacStagePlaceholders(count int) string {
	return strings.TrimSuffix(strings.Repeat("?,", count), ",")
}

func sifacStageArgs(values []string) []any {
	args := make([]any, len(values))
	for index, value := range values {
		args[index] = value
	}
	return args
}

// captureSIFACStageRows reads the set's rows in a stable order.
func captureSIFACStageRows(tx *sql.Tx, schema string, set sifacStageRowSet) ([]string, [][]string, error) {
	columns, err := sifacStageTableColumns(tx, schema, set.Table)
	if err != nil {
		return nil, nil, err
	}
	if len(columns) == 0 {
		return nil, nil, sifacStageRefuse("%s has no table %s", schema, set.Table)
	}
	quoted := make([]string, len(columns))
	for index, column := range columns {
		quoted[index] = quoteJPGlobalIdentifier(column)
	}
	rows, err := tx.Query("SELECT "+strings.Join(quoted, ",")+" FROM "+schema+"."+quoteJPGlobalIdentifier(set.Table)+
		" WHERE "+quoteJPGlobalIdentifier(set.Column)+" IN ("+sifacStagePlaceholders(len(set.Values))+")", sifacStageArgs(set.Values)...)
	if err != nil {
		return nil, nil, err
	}
	defer rows.Close()
	var images [][]string
	for rows.Next() {
		values := make([]any, len(columns))
		pointers := make([]any, len(columns))
		for index := range values {
			pointers[index] = &values[index]
		}
		if err := rows.Scan(pointers...); err != nil {
			return nil, nil, err
		}
		image := make([]string, len(columns))
		for index, value := range values {
			if image[index], err = sifacStageEncode(value); err != nil {
				return nil, nil, err
			}
		}
		images = append(images, image)
	}
	if err := rows.Err(); err != nil {
		return nil, nil, err
	}
	sort.Slice(images, func(i, j int) bool {
		return strings.Join(images[i], "\x00") < strings.Join(images[j], "\x00")
	})
	if images == nil {
		images = [][]string{}
	}
	return columns, images, nil
}

func sameSIFACStageImages(a, b [][]string) bool {
	if len(a) != len(b) {
		return false
	}
	for index := range a {
		if strings.Join(a[index], "\x00") != strings.Join(b[index], "\x00") || len(a[index]) != len(b[index]) {
			return false
		}
	}
	return true
}

// restoreSIFACStageSong puts back the rows a swap replaced, when every recorded row is still as the
// swap left it.
func restoreSIFACStageSong(tx *sql.Tx, catalogs map[string]string, applied sifacStageApplied) error {
	var state sifacStageAppliedState
	if err := json.Unmarshal([]byte(applied.state), &state); err != nil || state.Format != sifacStageAppliedFormat {
		return sifacStageRefuse("the recorded swap cannot be read")
	}
	names := make([]string, 0, len(state.Catalogs))
	for name := range state.Catalogs {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		schema, attached := catalogs[name]
		if !attached {
			return sifacStageRefuse("%s is missing", name)
		}
		for _, set := range state.Catalogs[name] {
			if len(set.Values) == 0 {
				return sifacStageRefuse("the recorded swap is incomplete")
			}
			columns, current, err := captureSIFACStageRows(tx, schema, set)
			if err != nil {
				return err
			}
			if strings.Join(columns, "\x00") != strings.Join(set.Columns, "\x00") {
				return sifacStageRefuse("%s %s has other columns now", name, set.Table)
			}
			if !sameSIFACStageImages(current, set.After) {
				return sifacStageRefuse("%s %s rows changed", name, set.Table)
			}
		}
	}
	for _, name := range names {
		schema := catalogs[name]
		for _, set := range state.Catalogs[name] {
			if _, err := tx.Exec("DELETE FROM "+schema+"."+quoteJPGlobalIdentifier(set.Table)+" WHERE "+
				quoteJPGlobalIdentifier(set.Column)+" IN ("+sifacStagePlaceholders(len(set.Values))+")", sifacStageArgs(set.Values)...); err != nil {
				return err
			}
			if err := insertSIFACStageImages(tx, schema, set.Table, set.Columns, set.Before); err != nil {
				return err
			}
		}
	}
	_, err := tx.Exec("DELETE FROM main."+sifacStageAppliedTable+" WHERE live_id = ?", applied.live)
	return err
}

func insertSIFACStageImages(tx *sql.Tx, schema, table string, columns []string, images [][]string) error {
	quoted := make([]string, len(columns))
	for index, column := range columns {
		quoted[index] = quoteJPGlobalIdentifier(column)
	}
	statement := "INSERT INTO " + schema + "." + quoteJPGlobalIdentifier(table) + " (" + strings.Join(quoted, ",") +
		") VALUES (" + sifacStagePlaceholders(len(columns)) + ")"
	for _, image := range images {
		if len(image) != len(columns) {
			return sifacStageRefuse("the recorded swap is damaged")
		}
		values := make([]any, len(image))
		for index, text := range image {
			value, err := sifacStageDecode(text)
			if err != nil {
				return sifacStageRefuse("the recorded swap is damaged: %v", err)
			}
			values[index] = value
		}
		if _, err := tx.Exec(statement, values...); err != nil {
			return err
		}
	}
	return nil
}

// ---------------------------------------------------------------- apply

type sifacStageSong struct {
	packages map[string]bool // live:<3D asset> and live:<scene stage> of the song
	models   map[string]bool // the song's stage model keys
	lines    map[string]bool // the song's main Timeline keys
}

func readSIFACStageSong(tx *sql.Tx, link assetdata.SIFACStageSongLink) (sifacStageSong, error) {
	song := sifacStageSong{packages: map[string]bool{}, models: map[string]bool{}, lines: map[string]bool{}}
	var receipts bool
	if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?)", sifacStageReceipts).Scan(&receipts); err != nil {
		return song, err
	}
	if !receipts {
		return song, sifacStageRefuse("no MV file is installed")
	}
	var digest sql.NullString
	switch err := tx.QueryRow("SELECT digest FROM main."+sifacStageReceipts+" WHERE live_id = ?", link.LiveID).Scan(&digest); {
	case err == sql.ErrNoRows:
		return song, sifacStageRefuse("the MV is not installed from an MV file")
	case err != nil:
		return song, err
	}
	if !digest.Valid || !stageMatchesReceipt(tx, link.LiveID, link.Base, digest.String) {
		return song, sifacStageRefuse("the installed MV is another version than the one the stage build was made from")
	}
	rows, err := tx.Query(`SELECT a.id, a.timeline, a.live_stage_master_id, s.stage_model_asset_path
		FROM main.m_live_mv AS v JOIN main.m_live_3d_asset AS a ON a.id = v.live_3d_asset_master_id
		LEFT JOIN main.m_live_stage AS s ON s.id = a.live_stage_master_id WHERE v.live_id = ?`, link.LiveID)
	if err != nil {
		return song, err
	}
	defer rows.Close()
	for rows.Next() {
		var asset int64
		var timeline, model sql.NullString
		var stage sql.NullInt64
		if err := rows.Scan(&asset, &timeline, &stage, &model); err != nil {
			return song, err
		}
		song.packages["live:"+strconv.FormatInt(asset, 10)] = true
		if stage.Valid {
			song.packages["live:"+strconv.FormatInt(stage.Int64, 10)] = true
		}
		if model.Valid {
			song.models[model.String] = true
		}
		if timeline.Valid {
			song.lines[timeline.String] = true
		}
	}
	if err := rows.Err(); err != nil {
		return song, err
	}
	if len(song.packages) == 0 {
		return song, sifacStageRefuse("the MV has no 3D asset")
	}
	return song, nil
}

type sifacStageUse struct{ table, column, key, name string }

// sifacStagePackUses lists every catalog row that names one of names, with the row's key
// (asset_path, package_key, pack_name, sheet_name or rowid).
func sifacStagePackUses(tx *sql.Tx, schema string, names []string) ([]sifacStageUse, error) {
	tables, err := jpGlobalTables(tx, schema)
	if err != nil {
		return nil, err
	}
	ordered := make([]string, 0, len(tables))
	for table := range tables {
		ordered = append(ordered, table)
	}
	sort.Strings(ordered)
	var uses []sifacStageUse
	for _, table := range ordered {
		columns, err := sifacStageTableColumns(tx, schema, table)
		if err != nil {
			return nil, err
		}
		has := map[string]bool{}
		for _, column := range columns {
			has[column] = true
		}
		key := "rowid"
		for _, candidate := range []string{"asset_path", "package_key", "sheet_name", "pack_name"} {
			if has[candidate] {
				key = candidate
				break
			}
		}
		keyExpression := "CAST(" + quoteJPGlobalIdentifier(key) + " AS TEXT)"
		if key == "rowid" {
			keyExpression = "CAST(rowid AS TEXT)"
		}
		for _, column := range sifacStagePackColumns {
			if !has[column] {
				continue
			}
			rows, err := tx.Query("SELECT "+keyExpression+", "+quoteJPGlobalIdentifier(column)+" FROM "+schema+"."+
				quoteJPGlobalIdentifier(table)+" WHERE "+quoteJPGlobalIdentifier(column)+" IN ("+sifacStagePlaceholders(len(names))+")",
				sifacStageArgs(names)...)
			if err != nil {
				return nil, err
			}
			for rows.Next() {
				var use sifacStageUse
				var keyValue sql.NullString
				if err := rows.Scan(&keyValue, &use.name); err != nil {
					rows.Close()
					return nil, err
				}
				use.table, use.column, use.key = table, column, keyValue.String
				uses = append(uses, use)
			}
			if err := rows.Close(); err != nil {
				return nil, err
			}
		}
	}
	return uses, nil
}

// sifacStagePackageVersion is mv_studio_manage._package_version: the SHA-1 of the sorted
// "pack_name\0file_size\n" lines of a package's mappings.
func sifacStagePackageVersion(tx *sql.Tx, schema, packageKey string) (string, int, error) {
	rows, err := tx.Query("SELECT pack_name, file_size FROM "+schema+".m_asset_package_mapping WHERE package_key = ?", packageKey)
	if err != nil {
		return "", 0, err
	}
	defer rows.Close()
	type entry struct {
		name string
		size int64
	}
	var entries []entry
	for rows.Next() {
		var name sql.NullString
		var size any
		if err := rows.Scan(&name, &size); err != nil {
			return "", 0, err
		}
		value, integer := size.(int64)
		if !name.Valid || !integer {
			return "", 0, sifacStageRefuse("package %s has a mapping without a name or an integer size", packageKey)
		}
		entries = append(entries, entry{name.String, value})
	}
	if err := rows.Err(); err != nil {
		return "", 0, err
	}
	sort.Slice(entries, func(i, j int) bool {
		if entries[i].name != entries[j].name {
			return entries[i].name < entries[j].name
		}
		return entries[i].size < entries[j].size
	})
	digest := sha1.New()
	for _, item := range entries {
		digest.Write([]byte(item.name + "\x00" + strconv.FormatInt(item.size, 10) + "\n"))
	}
	return hex.EncodeToString(digest.Sum(nil)), len(entries), nil
}

// applySIFACStageSong swaps the song's Android rows to the link's build in every Android catalog.
func applySIFACStageSong(tx *sql.Tx, catalogs map[string]string, link assetdata.SIFACStageSongLink) error {
	if len(catalogs) == 0 {
		return sifacStageRefuse("no GL Android catalog is installed")
	}
	song, err := readSIFACStageSong(tx, link)
	if err != nil {
		return err
	}
	state := sifacStageAppliedState{Format: sifacStageAppliedFormat, Catalogs: map[string][]sifacStageRowSet{}}
	names := make([]string, 0, len(catalogs))
	for name := range catalogs {
		names = append(names, name)
	}
	sort.Strings(names)
	for _, name := range names {
		sets, err := applySIFACStageCatalog(tx, name, catalogs[name], song, link)
		if err != nil {
			return err
		}
		state.Catalogs[name] = sets
	}
	data, err := json.Marshal(state)
	if err != nil {
		return err
	}
	_, err = tx.Exec("INSERT INTO main."+sifacStageAppliedTable+" (live_id, stage_id, link, state) VALUES (?, ?, ?, ?)",
		link.LiveID, link.StageID, assetdata.CanonicalSIFACStageSongLink(link), string(data))
	return err
}

func applySIFACStageCatalog(tx *sql.Tx, name, schema string, song sifacStageSong, link assetdata.SIFACStageSongLink) ([]sifacStageRowSet, error) {
	keysByTable := map[string][]string{}
	froms, tos := []string{}, []string{}
	swapped := map[[2]string]bool{}
	for _, asset := range link.Assets {
		keysByTable[asset.Table] = append(keysByTable[asset.Table], asset.AssetPath)
		froms, tos = append(froms, asset.FromPack), append(tos, asset.File.PackName)
		swapped[[2]string{asset.Table, asset.AssetPath}] = true
		var pack sql.NullString
		var head, size, key1, key2 any
		err := tx.QueryRow("SELECT pack_name, head, size, key1, key2 FROM "+schema+"."+quoteJPGlobalIdentifier(asset.Table)+
			" WHERE asset_path = ?", asset.AssetPath).Scan(&pack, &head, &size, &key1, &key2)
		if err == sql.ErrNoRows {
			return nil, sifacStageRefuse("%s has no %s row %s", name, asset.Table, asset.AssetPath)
		} else if err != nil {
			return nil, err
		}
		if !pack.Valid || pack.String != asset.FromPack || size != asset.FromSize || head != int64(0) || key1 != int64(0) || key2 != int64(0) {
			return nil, sifacStageRefuse("%s %s %s is not the installed whole-file pack the stage build replaces", name, asset.Table, asset.AssetPath)
		}
	}
	// The rows must be this song's own.
	for _, asset := range link.Assets {
		owned := false
		switch asset.Table {
		case "stage":
			owned = song.models[asset.AssetPath]
		case "live_timeline":
			owned = song.lines[asset.AssetPath]
			for line := range song.lines {
				if owned {
					break
				}
				var found bool
				if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM "+schema+".live_timeline_dependency WHERE asset_path = ? AND dependency = ?)",
					line, asset.AssetPath).Scan(&found); err != nil {
					return nil, err
				}
				owned = found
			}
		}
		if !owned {
			return nil, sifacStageRefuse("%s %s is not this MV's own row", asset.Table, asset.AssetPath)
		}
	}
	uses, err := sifacStagePackUses(tx, schema, append(append([]string{}, froms...), tos...))
	if err != nil {
		return nil, err
	}
	isFrom := map[string]bool{}
	for _, from := range froms {
		isFrom[from] = true
	}
	touched := map[string]bool{}
	for _, use := range uses {
		if !isFrom[use.name] {
			return nil, sifacStageRefuse("%s already names %s (%s)", name, use.name, use.table)
		}
		switch {
		case use.table == "m_asset_package_mapping" && use.column == "pack_name" && song.packages[use.key]:
			touched[use.key] = true
		case use.table == "m_asset_pack" && use.column == "pack_name":
		case use.column == "pack_name" && swapped[[2]string{use.table, use.key}]:
		default:
			return nil, sifacStageRefuse("%s is also used by %s %s (%s)", use.name, use.table, use.key, use.column)
		}
	}
	for _, from := range froms {
		rows, err := tx.Query("SELECT file_size, metapack_name, metapack_offset FROM "+schema+".m_asset_package_mapping WHERE pack_name = ?", from)
		if err != nil {
			return nil, err
		}
		count := 0
		for rows.Next() {
			var size, metapack, offset any
			if err := rows.Scan(&size, &metapack, &offset); err != nil {
				rows.Close()
				return nil, err
			}
			count++
			for _, asset := range link.Assets {
				if asset.FromPack == from && (size != asset.FromSize || metapack != nil || (offset != nil && offset != int64(0))) {
					rows.Close()
					return nil, sifacStageRefuse("%s maps %s with another size or as a slice", name, from)
				}
			}
		}
		if err := rows.Close(); err != nil {
			return nil, err
		}
		if count == 0 {
			return nil, sifacStageRefuse("%s has no package mapping for %s", name, from)
		}
		var exists bool
		if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM "+schema+".m_asset_pack WHERE pack_name = ?)", from).Scan(&exists); err != nil {
			return nil, err
		}
		if !exists {
			return nil, sifacStageRefuse("%s has no m_asset_pack row for %s", name, from)
		}
	}
	packages := make([]string, 0, len(touched))
	for key := range touched {
		packages = append(packages, key)
	}
	sort.Strings(packages)
	for _, key := range packages {
		var exists bool
		if err := tx.QueryRow("SELECT EXISTS(SELECT 1 FROM "+schema+".m_asset_package WHERE package_key = ?)", key).Scan(&exists); err != nil {
			return nil, err
		}
		if !exists {
			return nil, sifacStageRefuse("%s has no package header %s", name, key)
		}
	}

	var sets []sifacStageRowSet
	tables := make([]string, 0, len(keysByTable))
	for table := range keysByTable {
		tables = append(tables, table)
	}
	sort.Strings(tables)
	for _, table := range tables {
		keys := keysByTable[table]
		sets = append(sets, sifacStageRowSet{Table: table, Column: "asset_path", Values: keys},
			sifacStageRowSet{Table: table + "_dependency", Column: "asset_path", Values: keys})
	}
	sets = append(sets, sifacStageRowSet{Table: "m_asset_package_mapping", Column: "package_key", Values: packages},
		sifacStageRowSet{Table: "m_asset_package", Column: "package_key", Values: packages},
		sifacStageRowSet{Table: "m_asset_pack", Column: "pack_name", Values: append(append([]string{}, froms...), tos...)})
	for index := range sets {
		if sets[index].Columns, sets[index].Before, err = captureSIFACStageRows(tx, schema, sets[index]); err != nil {
			return nil, err
		}
	}

	for _, asset := range link.Assets {
		table := quoteJPGlobalIdentifier(asset.Table)
		if _, err := tx.Exec("UPDATE "+schema+"."+table+" SET pack_name = ?, size = ? WHERE asset_path = ?",
			asset.File.PackName, asset.File.Size, asset.AssetPath); err != nil {
			return nil, err
		}
		dependencies := quoteJPGlobalIdentifier(asset.Table + "_dependency")
		if _, err := tx.Exec("DELETE FROM "+schema+"."+dependencies+" WHERE asset_path = ?", asset.AssetPath); err != nil {
			return nil, err
		}
		for _, dependency := range asset.Dependencies {
			if _, err := tx.Exec("INSERT INTO "+schema+"."+dependencies+" (asset_path, dependency) VALUES (?, ?)", asset.AssetPath, dependency); err != nil {
				return nil, err
			}
		}
		if _, err := tx.Exec("UPDATE "+schema+".m_asset_package_mapping SET pack_name = ?, file_size = ?, metapack_name = NULL, metapack_offset = 0 WHERE pack_name = ?",
			asset.File.PackName, asset.File.Size, asset.FromPack); err != nil {
			return nil, err
		}
		// The pack row keeps its other columns (auto_delete) under the new name.
		if _, err := tx.Exec("UPDATE "+schema+".m_asset_pack SET pack_name = ? WHERE pack_name = ?", asset.File.PackName, asset.FromPack); err != nil {
			return nil, err
		}
	}
	for _, key := range packages {
		version, count, err := sifacStagePackageVersion(tx, schema, key)
		if err != nil {
			return nil, err
		}
		if _, err := tx.Exec("UPDATE "+schema+".m_asset_package SET version = ?, pack_num = ? WHERE package_key = ?", version, count, key); err != nil {
			return nil, err
		}
	}
	for index := range sets {
		var columns []string
		if columns, sets[index].After, err = captureSIFACStageRows(tx, schema, sets[index]); err != nil {
			return nil, err
		}
		if strings.Join(columns, "\x00") != strings.Join(sets[index].Columns, "\x00") {
			return nil, errors.New("a catalog table changed its columns during the swap")
		}
	}
	return sets, nil
}

// ---------------------------------------------------------------- admin page

// SIFACStageSongOffer is one installed SIFAC MV that has at least one linked stage in this build.
type SIFACStageSongOffer struct {
	LiveID int64
	Title  string
	// Applied is the stage the catalogs name now ("" for the song's own stage).
	Applied string
	// Stages are the stages with a gate-passing build of the installed version, in library order.
	Stages []string
	// Other are linked stages whose build is for another installed version of the MV.
	Other []string
}

// SIFACStageOffers lists the installed MVs that this build links to other stages.
func SIFACStageOffers(glDir string, library assetdata.SIFACStageLibrary) ([]SIFACStageSongOffer, []string, error) {
	links, problems := library.SongLinks()
	master := filepath.Join(glDir, "masterdata.db")
	if len(links) == 0 {
		return nil, problems, nil
	}
	if _, err := os.Stat(master); err != nil {
		return nil, problems, err
	}
	db, err := openJPGlobalReadOnly(master)
	if err != nil {
		return nil, problems, err
	}
	defer db.Close()
	tables, err := jpGlobalTables(db, "main")
	if err != nil {
		return nil, problems, err
	}
	if _, ok := tables[sifacStageReceipts]; !ok {
		return nil, problems, nil
	}
	installed := map[int64]string{}
	rows, err := db.Query("SELECT live_id, digest FROM main." + sifacStageReceipts)
	if err != nil {
		return nil, problems, err
	}
	for rows.Next() {
		var live int64
		var digest sql.NullString
		if err := rows.Scan(&live, &digest); err != nil {
			rows.Close()
			return nil, problems, err
		}
		installed[live] = digest.String
	}
	if err := rows.Close(); err != nil {
		return nil, problems, err
	}
	applied := map[int64]string{}
	if _, ok := tables[sifacStageAppliedTable]; ok {
		rows, err := db.Query("SELECT live_id, stage_id FROM main." + sifacStageAppliedTable)
		if err != nil {
			return nil, problems, err
		}
		for rows.Next() {
			var live int64
			var stage string
			if err := rows.Scan(&live, &stage); err != nil {
				rows.Close()
				return nil, problems, err
			}
			applied[live] = stage
		}
		if err := rows.Close(); err != nil {
			return nil, problems, err
		}
	}
	offers := map[int64]*SIFACStageSongOffer{}
	type version struct {
		live int64
		base string
	}
	checked := map[version]bool{}
	for _, stage := range library.Stages {
		for _, song := range links[stage.ID] {
			digest, ok := installed[song.LiveID]
			if !ok {
				continue
			}
			offer := offers[song.LiveID]
			if offer == nil {
				offer = &SIFACStageSongOffer{LiveID: song.LiveID, Applied: applied[song.LiveID]}
				offers[song.LiveID] = offer
			}
			key := version{song.LiveID, song.Base}
			matches, known := checked[key]
			if !known {
				matches = stageMatchesReceipt(db, song.LiveID, song.Base, digest)
				checked[key] = matches
			}
			if matches {
				offer.Stages = append(offer.Stages, stage.ID)
			} else {
				offer.Other = append(offer.Other, stage.ID)
			}
		}
	}
	result := make([]SIFACStageSongOffer, 0, len(offers))
	for _, offer := range offers {
		if _, ok := tables["_elichika_mv_studio_song"]; ok {
			var title sql.NullString
			if err := db.QueryRow("SELECT title FROM main._elichika_mv_studio_song WHERE live_id = ?", offer.LiveID).Scan(&title); err == nil {
				offer.Title = title.String
			} else if err != sql.ErrNoRows {
				return nil, problems, err
			}
		}
		result = append(result, *offer)
	}
	sort.Slice(result, func(i, j int) bool { return result[i].LiveID < result[j].LiveID })
	return result, problems, nil
}
