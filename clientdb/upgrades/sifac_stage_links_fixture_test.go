package upgrades

import (
	"bytes"
	"database/sql"
	"encoding/json"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"sort"
	"strings"
	"testing"

	"elichika/assetdata"
)

// tests/fixtures/sifac_stage_link_swap.json comes from qa/native-mv/server/sifac_stage_link_build.py
// (test_sifac_stage_link_build.swap_fixture): one song's install rows, a library whose st004 and
// st019 entries link gate-passing pair builds of it, and the Android rows each choice must give
// (the pair builds' rows under the link file names).

type sifacLinkFixtureTable struct {
	Columns []string            `json:"columns"`
	Rows    [][]json.RawMessage `json:"rows"`
}

type sifacLinkFixture struct {
	LiveID     int64                                                `json:"live_id"`
	Receipt    string                                               `json:"receipt"`
	Library    json.RawMessage                                      `json:"library"`
	Catalogs   map[string]map[string]sifacLinkFixtureTable          `json:"catalogs"`
	Masterdata map[string]sifacLinkFixtureTable                     `json:"masterdata"`
	Expected   map[string]map[string]map[string][][]json.RawMessage `json:"expected"`
}

func sifacLinkFixtureValue(t *testing.T, raw json.RawMessage) any {
	t.Helper()
	decoder := json.NewDecoder(bytes.NewReader(raw))
	decoder.UseNumber()
	var value any
	if err := decoder.Decode(&value); err != nil {
		t.Fatal(err)
	}
	if number, ok := value.(json.Number); ok {
		integer, err := number.Int64()
		if err != nil {
			t.Fatalf("fixture number %s is not an integer", number)
		}
		return integer
	}
	return value
}

func sifacLinkFixtureCreate(t *testing.T, path string, tables map[string]sifacLinkFixtureTable) {
	t.Helper()
	db, err := sql.Open("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	for name, table := range tables {
		quoted := make([]string, len(table.Columns))
		for index, column := range table.Columns {
			quoted[index] = quoteJPGlobalIdentifier(column)
		}
		if _, err := db.Exec("CREATE TABLE " + quoteJPGlobalIdentifier(name) + " (" + strings.Join(quoted, ",") + ")"); err != nil {
			t.Fatal(err)
		}
		for _, row := range table.Rows {
			values := make([]any, len(row))
			for index, raw := range row {
				values[index] = sifacLinkFixtureValue(t, raw)
			}
			if _, err := db.Exec("INSERT INTO "+quoteJPGlobalIdentifier(name)+" VALUES ("+sifacStagePlaceholders(len(row))+")", values...); err != nil {
				t.Fatal(err)
			}
		}
	}
}

// sifacLinkCanonicalRows turns rows into sorted JSON lines; integers stay integers.
func sifacLinkCanonicalRows(t *testing.T, rows [][]any) []string {
	t.Helper()
	lines := make([]string, 0, len(rows))
	for _, row := range rows {
		data, err := json.Marshal(row)
		if err != nil {
			t.Fatal(err)
		}
		lines = append(lines, string(data))
	}
	sort.Strings(lines)
	return lines
}

func sifacLinkTableRows(t *testing.T, path, table string, columns []string) []string {
	t.Helper()
	quoted := make([]string, len(columns))
	for index, column := range columns {
		quoted[index] = quoteJPGlobalIdentifier(column)
	}
	db, err := openJPGlobalReadOnly(path)
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	rows, err := db.Query("SELECT " + strings.Join(quoted, ",") + " FROM " + quoteJPGlobalIdentifier(table))
	if err != nil {
		t.Fatal(err)
	}
	defer rows.Close()
	var out [][]any
	for rows.Next() {
		values := make([]any, len(columns))
		pointers := make([]any, len(columns))
		for index := range values {
			pointers[index] = &values[index]
		}
		if err := rows.Scan(pointers...); err != nil {
			t.Fatal(err)
		}
		out = append(out, values)
	}
	return sifacLinkCanonicalRows(t, out)
}

func TestSIFACStageLinksProducerFixture(t *testing.T) {
	// CI launches the test binary from the initialized server directory.
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot locate the test source")
	}
	data, err := os.ReadFile(filepath.Join(filepath.Dir(source), "..", "..", "tests", "fixtures", "sifac_stage_link_swap.json"))
	if err != nil {
		t.Fatal(err)
	}
	var fixture sifacLinkFixture
	if err := json.Unmarshal(data, &fixture); err != nil {
		t.Fatal(err)
	}
	library, err := assetdata.ParseSIFACStageLibrary(fixture.Library)
	if err != nil {
		t.Fatal(err)
	}
	offers, problems := library.SongLinks()
	if len(problems) != 0 || len(offers) != 2 {
		t.Fatalf("the producer's library: %v %v", offers, problems)
	}

	dir := t.TempDir()
	master := filepath.Join(dir, "masterdata.db")
	sifacLinkFixtureCreate(t, master, fixture.Masterdata)
	sifacTestExec(t, master, "CREATE TABLE _elichika_mv_song_pack_receipt (live_id INTEGER PRIMARY KEY, digest TEXT NOT NULL)",
		"INSERT INTO _elichika_mv_song_pack_receipt VALUES (93580, '"+fixture.Receipt+"')")
	installed := map[string]map[string][]string{}
	for name, tables := range fixture.Catalogs {
		path := filepath.Join(dir, name)
		sifacLinkFixtureCreate(t, path, tables)
		installed[name] = map[string][]string{}
		for table, spec := range tables {
			installed[name][table] = sifacLinkTableRows(t, path, table, spec.Columns)
		}
	}
	expect := func(stage string) {
		t.Helper()
		for catalog, tables := range fixture.Expected[stage] {
			for table, rows := range tables {
				want := make([][]any, len(rows))
				for index, row := range rows {
					want[index] = make([]any, len(row))
					for column, raw := range row {
						want[index][column] = sifacLinkFixtureValue(t, raw)
					}
				}
				got := sifacLinkTableRows(t, filepath.Join(dir, catalog), table, fixture.Catalogs[catalog][table].Columns)
				if !reflect.DeepEqual(got, sifacLinkCanonicalRows(t, want)) {
					t.Fatalf("%s: %s %s\n got %v\nwant %v", stage, catalog, table, got, sifacLinkCanonicalRows(t, want))
				}
			}
		}
		for catalog, tables := range fixture.Catalogs {
			for table, spec := range tables {
				if _, swapped := fixture.Expected[stage][catalog][table]; swapped {
					continue
				}
				if got := sifacLinkTableRows(t, filepath.Join(dir, catalog), table, spec.Columns); !reflect.DeepEqual(got, installed[catalog][table]) {
					t.Fatalf("%s: %s %s changed", stage, catalog, table)
				}
			}
		}
	}

	choices := filepath.Join(dir, SIFACStageChoicesFile)
	for _, stage := range []string{"st004", "st019"} {
		if err := WriteSIFACStageChoices(choices, SIFACStageChoices{fixture.LiveID: stage}); err != nil {
			t.Fatal(err)
		}
		report, err := SIFACStageLinks(dir, choices, library)
		if err != nil || report.Applied != 1 || len(report.Notes) != 0 {
			t.Fatalf("%s: %+v %v", stage, report, err)
		}
		expect(stage)
	}
	if err := WriteSIFACStageChoices(choices, SIFACStageChoices{fixture.LiveID: "st001"}); err != nil {
		t.Fatal(err)
	}
	report, err := SIFACStageLinks(dir, choices, library)
	if err != nil || report.Restored != 1 || report.Applied != 0 || len(report.Notes) != 1 {
		t.Fatalf("st001 (no gate-passing build): %+v %v", report, err)
	}
	for name, tables := range fixture.Catalogs {
		for table, spec := range tables {
			if got := sifacLinkTableRows(t, filepath.Join(dir, name), table, spec.Columns); !reflect.DeepEqual(got, installed[name][table]) {
				t.Fatalf("own stage: %s %s differs from the install", name, table)
			}
		}
	}
}
