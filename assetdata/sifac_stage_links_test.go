package assetdata

import (
	"encoding/json"
	"os"
	"reflect"
	"strings"
	"testing"
)

type sifacLinkCase struct {
	Name  string          `json:"name"`
	Stage json.RawMessage `json:"stage"`
	Ours  bool            `json:"ours"`
	Stale bool            `json:"stale"`
	Valid bool            `json:"valid"`
	Files [][3]any        `json:"files"`
}

func loadSIFACLinkCases(t *testing.T) []sifacLinkCase {
	t.Helper()
	raw, err := os.ReadFile(sifacRepositoryFile(t, "tests", "fixtures", "sifac_stage_link_cases.json"))
	if err != nil {
		t.Fatal(err)
	}
	var cases []sifacLinkCase
	if err := json.Unmarshal(raw, &cases); err != nil {
		t.Fatal(err)
	}
	if len(cases) < 60 {
		t.Fatalf("fixture has only %d cases", len(cases))
	}
	return cases
}

// sifacLinkCaseLibrary puts one fixture stage into a schema-1 manifest, so the link is checked
// exactly as the pinned manifest's would be.
func sifacLinkCaseLibrary(t *testing.T, stage json.RawMessage) SIFACStageLibrary {
	t.Helper()
	manifest := `{"schema":1,"archive_item":"elichika-sifac-stages","archive_session":"0123456789abcdef0123456789abcdef",` +
		`"github_release_tag":"sifac-stages","stages":[` + string(stage) + `]}`
	library, err := ParseSIFACStageLibrary([]byte(manifest))
	if err != nil {
		t.Fatalf("the fixture stage is not a valid schema-1 entry: %v", err)
	}
	return library
}

// The shared cases are checked by sifac_stage_links.py too (tests/test_sifac_stage_links.py).
func TestSIFACStageLinkCases(t *testing.T) {
	for _, c := range loadSIFACLinkCases(t) {
		t.Run(c.Name, func(t *testing.T) {
			library := sifacLinkCaseLibrary(t, c.Stage)
			stage := library.Stages[0]
			songs, ours, stale, err := ParseSIFACStageLink(stage)
			if (err == nil) != c.Valid {
				t.Fatalf("valid = %v (%v), want %v", err == nil, err, c.Valid)
			}
			if !c.Valid {
				links, problems := library.SongLinks()
				if len(links) != 0 || len(problems) != 1 {
					t.Fatalf("an invalid link offers %v with problems %v", links, problems)
				}
				return
			}
			if ours != c.Ours || stale != c.Stale {
				t.Fatalf("ours %v stale %v, want %v %v", ours, stale, c.Ours, c.Stale)
			}
			var files [][3]any
			for _, song := range songs {
				for _, asset := range song.Assets {
					files = append(files, [3]any{asset.File.PackName, float64(asset.File.Size), asset.File.SHA256})
					if asset.File.File != asset.File.PackName+".bin" || asset.File.ID != stage.ID ||
						asset.File.Version != stage.Version || asset.File.Source != stage.Source {
						t.Fatalf("link file %+v does not carry the stage identity", asset.File)
					}
					found, ok := library.FindFile(asset.File.PackName)
					if !ok || !reflect.DeepEqual(found, asset.File) {
						t.Fatalf("FindFile(%s) = %+v %v", asset.File.PackName, found, ok)
					}
					link, ok := library.FindSongLink(stage.ID, song.LiveID)
					if !ok || !reflect.DeepEqual(link, song) {
						t.Fatalf("FindSongLink(%s, %d) = %+v %v", stage.ID, song.LiveID, link, ok)
					}
				}
			}
			if !reflect.DeepEqual(files, c.Files) {
				t.Fatalf("files %v, want %v", files, c.Files)
			}
			if stale {
				if _, found := library.FindSongLink(stage.ID, 93580); found {
					t.Fatal("a stale link still offers a song")
				}
			}
			if found, ok := library.FindFile(stage.PackName); !ok || found.PackName != stage.PackName {
				t.Fatal("the stage file is no longer found")
			}
		})
	}
}

func TestSIFACStageLinkFormatSpelling(t *testing.T) {
	var cases []sifacLinkCase
	for _, c := range loadSIFACLinkCases(t) {
		if c.Name == "one_song_stage_and_two_timelines" {
			cases = append(cases, c)
		}
	}
	if len(cases) != 1 {
		t.Fatal("fixture case missing")
	}
	// The format value spelled with JSON escapes is the same string, so the link is still read.
	escaped := strings.Replace(string(cases[0].Stage), `"elichika.sifac-stage-link/1"`, `"elichika.sifac-stage-link\/1"`, 1)
	if escaped == string(cases[0].Stage) {
		t.Fatal("format not found in the fixture text")
	}
	songs, ours, stale, err := ParseSIFACStageLink(sifacLinkCaseLibrary(t, json.RawMessage(escaped)).Stages[0])
	if err != nil || !ours || stale || len(songs) != 1 {
		t.Fatalf("escaped format: %v %v %v %v", len(songs), ours, stale, err)
	}
}

func TestSIFACStageLinkNamesStayInTheNamespace(t *testing.T) {
	name := SIFACStageLinkPackName("st1010", 200000, strings.Repeat("ab", 32))
	if name != "sifacstage_st1010_200000_abababababababab" || !IsSIFACStagePackName(name) {
		t.Fatalf("link pack name %q", name)
	}
	// A stage file name never parses as a link file and the other way round.
	library := SIFACStageLibrary{Schema: 1, GitHubReleaseTag: "sifac-stages"}
	if _, ok := library.FindFile("sifacstage_st004_v1_0123456789abcdef"); ok {
		t.Fatal("an empty library found a file")
	}
	if _, ok := library.FindFile("mvstudio_0123456789abcdef_0123456789ab"); ok {
		t.Fatal("a managed pack was found as a stage file")
	}
}

func TestPinnedSIFACStageLibraryLinks(t *testing.T) {
	links, problems := PinnedSIFACStageLibrary().SongLinks()
	if len(problems) != 0 {
		t.Fatalf("the pinned manifest's song links: %v", problems)
	}
	for stage, songs := range links {
		for _, song := range songs {
			for _, asset := range song.Assets {
				if found, ok := FindSIFACStageFile(asset.File.PackName); !ok || !reflect.DeepEqual(found, asset.File) {
					t.Fatalf("%s %d: %s is not served", stage, song.LiveID, asset.File.PackName)
				}
			}
		}
	}
}
