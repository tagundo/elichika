package assetdata

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strconv"
	"strings"
	"testing"
)

// The Go tests run from a disposable runtime folder in CI, so repository files are found from
// this source file rather than from the working directory.
func sifacRepositoryFile(t *testing.T, parts ...string) string {
	t.Helper()
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot locate the test source")
	}
	return filepath.Join(append([]string{filepath.Dir(source), ".."}, parts...)...)
}

func TestPinnedSIFACStageLibraryParses(t *testing.T) {
	library, err := ParseSIFACStageLibrary(sifacStageLibraryJSON)
	if err != nil {
		t.Fatalf("the embedded SIFAC stage manifest is invalid: %v", err)
	}
	if !reflect.DeepEqual(library, PinnedSIFACStageLibrary()) {
		t.Fatal("PinnedSIFACStageLibrary differs from the parsed embedded manifest")
	}
	onDisk, err := os.ReadFile(sifacRepositoryFile(t, "assetdata", "sifac_stage_library.json"))
	if err != nil {
		t.Fatal(err)
	}
	if string(onDisk) != string(sifacStageLibraryJSON) {
		t.Fatal("the embedded manifest is not the repository file")
	}
}

func TestSIFACStageLibraryValidationCases(t *testing.T) {
	raw, err := os.ReadFile(sifacRepositoryFile(t, "tests", "fixtures", "sifac_stage_library_cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []struct {
		Name     string          `json:"name"`
		Valid    bool            `json:"valid"`
		Manifest json.RawMessage `json:"manifest"`
		Text     *string         `json:"text"`
		// Repeat expands [mark, unit, count] in text, so 64 KiB boundary cases stay small.
		Repeat [][3]any `json:"repeat"`
	}
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) < 40 {
		t.Fatalf("fixture has only %d cases", len(cases))
	}
	for _, testCase := range cases {
		data := []byte(testCase.Manifest)
		if testCase.Text != nil {
			text := *testCase.Text
			for _, repeat := range testCase.Repeat {
				text = strings.ReplaceAll(text, repeat[0].(string), strings.Repeat(repeat[1].(string), int(repeat[2].(float64))))
			}
			data = []byte(text)
		}
		_, err := ParseSIFACStageLibrary(data)
		if (err == nil) != testCase.Valid {
			t.Errorf("%s: valid=%v, parse error=%v", testCase.Name, testCase.Valid, err)
		}
	}
}

const sifacTestSession = "0123456789abcdef0123456789abcdef"

func sifacTestStage(id string, version int, sha string) string {
	name := SIFACStagePackName(id, version, sha)
	return fmt.Sprintf(`{"id":%q,"source":%q,"version":%d,"platform":"android","pack_name":%q,"file":%q,"size":1,"sha256":%q,"link":null}`,
		id, "src_"+id, version, name, name+".bin", sha)
}

func TestSIFACStageLibraryLimits(t *testing.T) {
	sha := strings.Repeat("ab", 32)
	stages := make([]string, 0, SIFACStageMaxStages+1)
	for index := 0; index <= SIFACStageMaxStages; index++ {
		stages = append(stages, sifacTestStage(fmt.Sprintf("st%04d", index), 1, sha))
	}
	manifest := func(count int) []byte {
		return []byte(`{"schema":1,"archive_item":"elichika-sifac-stages","archive_session":"` + sifacTestSession + `","github_release_tag":"","stages":[` + strings.Join(stages[:count], ",") + `]}`)
	}
	if _, err := ParseSIFACStageLibrary(manifest(SIFACStageMaxStages)); err != nil {
		t.Fatalf("%d stages rejected: %v", SIFACStageMaxStages, err)
	}
	if _, err := ParseSIFACStageLibrary(manifest(SIFACStageMaxStages + 1)); err == nil {
		t.Fatalf("%d stages accepted", SIFACStageMaxStages+1)
	}
	withLink := func(size int) []byte {
		// {"pad":"..."} is 10 bytes plus the padding when compact.
		link := `{ "pad" : "` + strings.Repeat("x", size-10) + `" }`
		stage := strings.Replace(sifacTestStage("st011", 1, sha), `"link":null`, `"link":`+link, 1)
		return []byte(`{"schema":1,"archive_item":"elichika-sifac-stages","archive_session":"` + sifacTestSession + `","github_release_tag":"","stages":[` + stage + `]}`)
	}
	library, err := ParseSIFACStageLibrary(withLink(SIFACStageMaxLinkBytes))
	if err != nil {
		t.Fatalf("a %d-byte link was rejected: %v", SIFACStageMaxLinkBytes, err)
	}
	if len(library.Stages[0].Link) != SIFACStageMaxLinkBytes {
		t.Fatalf("link is kept in compact form: %d bytes", len(library.Stages[0].Link))
	}
	if _, err := ParseSIFACStageLibrary(withLink(SIFACStageMaxLinkBytes + 1)); err == nil {
		t.Fatal("an oversized link was accepted")
	}
}

// The link limit is measured in Python's canonical spelling, so Go must reproduce json.dumps'
// numbers and strings exactly. Expected values are Python 3 output.
func TestSIFACLinkCanonicalSpelling(t *testing.T) {
	for text, want := range map[string]string{
		"1.25": "1.25", "1e9": "1000000000.0", "1e16": "1e+16", "1E15": "1000000000000000.0", "1e-5": "1e-05",
		"0.0001": "0.0001", "-0.0": "-0.0", "0e0": "0.0", "100.00": "100.0", "2.5e-7": "2.5e-07",
		"1.7976931348623157e308": "1.7976931348623157e+308", "5e-324": "5e-324", "0.10": "0.1",
		"0.33333333333333333333": "0.3333333333333333", "1e22": "1e+22", "123456789012345678.0": "1.2345678901234568e+17",
		"-1.5e-10": "-1.5e-10", "9999999999999998.0": "9999999999999998.0",
		// Integers keep their digits; only -0 loses its sign.
		"-0": "0", "0": "0", "-10": "-10", "123456789012345678901234567890": "123456789012345678901234567890",
	} {
		if got, err := canonicalJSONNumberSize(text); err != nil || got != len(want) {
			t.Errorf("%s: size %d (%v), Python writes %s", text, got, err, want)
		}
		if strings.ContainsAny(text, ".eE") {
			value, _ := strconv.ParseFloat(text, 64)
			if got := pythonFloatRepr(value); got != want {
				t.Errorf("%s: %s, Python writes %s", text, got, want)
			}
		}
	}
	for _, text := range []string{"1e309", "-1e400", "1" + strings.Repeat("0", 309)} {
		if _, err := canonicalJSONNumberSize(text); err == nil {
			t.Errorf("%s accepted", text)
		}
	}
	// json.dumps(s, ensure_ascii=False) lengths, quotes included.
	for value, want := range map[string]int{"": 2, "abc": 5, "/": 3, "\"\\\b\f\n\r\t": 16, "\x00\x1f": 14,
		"\x7f": 3, "é": 4, " ": 5, "🎵": 6} {
		if got := canonicalJSONStringSize(value); got != want {
			t.Errorf("%q: %d, Python writes %d bytes", value, got, want)
		}
	}
}

func TestSIFACStagePackNameNamespace(t *testing.T) {
	for _, name := range []string{"sifacstage_x", "sifacstage_", "SIFACSTAGE_st011_v1_0123456789abcdef", "SifacStage_x",
		"ſifacstage_x", "sıfacstage_x", "sifacſtage_st011",
		// Linux casefold (Android shared storage on ext4/f2fs) applies full case folding, so the
		// ligatures U+FB06 and U+FB05 are "st", and it drops every default-ignorable code point.
		"sifacﬆage_st011_v1_0123456789abcdef", "sifacﬅage_st011_v1_0123456789abcdef", "SIFACﬆAGE_x",
		"sifacㅤstage_x", "ㅤsifacstage_x", "ﾠsifacstage_x", "ᅟsifacstage_x", "siᅠfacstage_x",
		"sifac​stage_x", "sifacstage͏_x"} {
		if !IsSIFACStagePackName(name) {
			t.Errorf("%q is not treated as a stage name", name)
		}
	}
	for _, name := range []string{"", "sifacstage", "mvstudio_0123456789abcdef_0123456789ab", "sifac_stage_x",
		"xsifacstage_", " sifacstage_x", "sifacstage-x", "abc",
		"sifacﬀage_x", "ﬆifacstage_x", "ßifacstage_x", "sifaċstage_x", "ㅤ", "sifacㅤ"} {
		if IsSIFACStagePackName(name) {
			t.Errorf("%q is treated as a stage name", name)
		}
	}
	sha := strings.Repeat("0123456789abcdef", 4)
	if got := SIFACStagePackName("st011", 3, sha); got != "sifacstage_st011_v3_0123456789abcdef" {
		t.Fatalf("derived name %q", got)
	}
	library, err := ParseSIFACStageLibrary([]byte(`{"schema":1,"archive_item":"elichika-sifac-stages","archive_session":"` + sifacTestSession + `","github_release_tag":"","stages":[` +
		sifacTestStage("st011", 3, sha) + `]}`))
	if err != nil {
		t.Fatal(err)
	}
	if stage, ok := library.Find("sifacstage_st011_v3_0123456789abcdef"); !ok || stage.ID != "st011" {
		t.Fatal("current pack name not found")
	}
	for _, name := range []string{"sifacstage_st011_v2_0123456789abcdef", "SIFACSTAGE_st011_v3_0123456789abcdef", "sifacstage_st011_v3_0123456789abcdef.bin"} {
		if _, ok := library.Find(name); ok {
			t.Errorf("Find matched %q", name)
		}
	}
	if _, ok := library.Lookup("st011"); !ok {
		t.Fatal("Lookup failed")
	}
	if _, ok := library.Lookup("st013"); ok {
		t.Fatal("Lookup found an unlisted id")
	}
	for id, valid := range map[string]bool{"st011": true, "st1001": true, "st11": false, "ST011": false, "st011\n": false, "st01111": false} {
		if ValidSIFACStageID(id) != valid {
			t.Errorf("ValidSIFACStageID(%q) != %v", id, valid)
		}
	}
}
