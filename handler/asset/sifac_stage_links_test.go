package asset

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"encoding/json"
	"math/rand"
	"net/http"
	"testing"
	"time"

	"elichika/assetdata"
)

// linkSIFACTestStage gives env's first stage a song x stage link with one stage file and one
// Timeline file, built for built (the stage's sha256 for a current link), and returns the two files.
func linkSIFACTestStage(t *testing.T, env *sifacStageTestEnv, built string) []assetdata.SIFACStage {
	t.Helper()
	stage := &env.stages[0]
	var rows []any
	var files []assetdata.SIFACStage
	for index, row := range []struct{ table, key, from string }{
		{"live_timeline", "12bffe66", "mvstudio_a6cd98219c25264e_33d61e34a347"},
		{"stage", "mvstage_c3846dfc4003c049", "mvstudio_6d4e4505ec0d48f1_2b5576671960"},
	} {
		data := make([]byte, 30000+index*5000)
		if _, err := rand.New(rand.NewSource(time.Now().UnixNano() + int64(index))).Read(data); err != nil {
			t.Fatal(err)
		}
		digest := sha256.Sum256(data)
		sum := hex.EncodeToString(digest[:])
		name := assetdata.SIFACStageLinkPackName(stage.ID, 93580, sum)
		env.files[name+".bin"] = data
		files = append(files, assetdata.SIFACStage{ID: stage.ID, Source: stage.Source, Version: stage.Version, Platform: stage.Platform,
			PackName: name, File: name + ".bin", Size: int64(len(data)), SHA256: sum})
		rows = append(rows, []any{row.table, row.key, row.from, 1000 + index, sum, len(data), []string{}})
	}
	link, err := json.Marshal(map[string]any{"format": assetdata.SIFACStageLinkFormat, "stage_sha256": built,
		"songs": []any{map[string]any{"live_id": 93580, "base": stage.SHA256, "gates": stage.SHA256, "assets": rows}}})
	if err != nil {
		t.Fatal(err)
	}
	stage.Link = link
	sifacStageLibrary.Stages = env.stages
	if _, ok, _, err := assetdata.ParseSIFACStageLink(*stage); !ok || err != nil {
		t.Fatalf("test link: %v %v", ok, err)
	}
	return files
}

func TestSIFACStageLinkFilesAreServedLikeStageFiles(t *testing.T) {
	for _, mode := range sifacTestModes {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 1)
			files := linkSIFACTestStage(t, env, env.stages[0].SHA256)
			for index, file := range files {
				response := env.get("/static/" + file.PackName)
				if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.files[file.File]) {
					t.Fatalf("%s: status %d, %d bytes", file.PackName, response.Code, response.Body.Len())
				}
				env.expectStored(file, true)
				env.expectCounts(index+1, 0)
			}
			partial := env.get("/static/"+files[1].PackName, "Range", "bytes=5-9")
			if partial.Code != http.StatusPartialContent || !bytes.Equal(partial.Body.Bytes(), env.files[files[1].File][5:10]) {
				t.Fatalf("range request: status %d", partial.Code)
			}
			// The stage file itself is still found.
			if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusOK {
				t.Fatalf("stage file: status %d", response.Code)
			}
			env.expectCounts(3, 0)
		})
	}
}

func TestSIFACStageLinkFileWithWrongBytesFallsBackAndIsNeverCDN(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	files := linkSIFACTestStage(t, env, env.stages[0].SHA256)
	good := env.files[files[0].File]
	bad := append([]byte{}, good...)
	bad[0] ^= 0xff
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		http.ServeContent(w, r, "x.bin", time.Time{}, bytes.NewReader(bad))
	})
	response := env.get("/static/" + files[0].PackName)
	if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), good) {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(1, 1)
	env.expectStored(files[0], true)
}

func TestSIFACStageStaleOrUnknownLinkFileNeverReachesNetwork(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	files := linkSIFACTestStage(t, env, "0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef")
	for _, name := range []string{files[0].PackName, files[1].PackName, "sifacstage_st011_93580_0123456789abcdef", "sifacstage_st999_93580_0123456789abcdef"} {
		if response := env.get("/static/" + name); response.Code != http.StatusNotFound {
			t.Fatalf("%s: status %d", name, response.Code)
		}
	}
	env.expectCounts(0, 0)
}
