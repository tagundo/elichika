package assetdata

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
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
			data = []byte(*testCase.Text)
		}
		_, err := ParseSIFACStageLibrary(data)
		if (err == nil) != testCase.Valid {
			t.Errorf("%s: valid=%v, parse error=%v", testCase.Name, testCase.Valid, err)
		}
	}
}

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
		return []byte(`{"schema":1,"archive_item":"elichika-sifac-stages","github_release_tag":"","stages":[` + strings.Join(stages[:count], ",") + `]}`)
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
		return []byte(`{"schema":1,"archive_item":"elichika-sifac-stages","github_release_tag":"","stages":[` + stage + `]}`)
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
	library, err := ParseSIFACStageLibrary([]byte(`{"schema":1,"archive_item":"elichika-sifac-stages","github_release_tag":"","stages":[` +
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
