package asset

import (
	"bytes"
	"crypto/sha256"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"testing"

	"elichika/assetdata"
	"elichika/config"
)

func TestSIFACPrivateStageServesOnlyVerifiedLocalContent(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	files := linkSIFACTestStage(t, env, env.stages[0].SHA256)
	root := t.TempDir()
	oldRoot := config.RootPath
	config.RootPath = root
	t.Cleanup(func() { config.RootPath = oldRoot; _ = assetdata.LoadPrivateSIFACStages(t.TempDir()) })
	dir := filepath.Join(root, assetdata.PrivateSIFACDirectory)
	if err := os.Mkdir(dir, 0700); err != nil {
		t.Fatal(err)
	}
	lib := assetdata.SIFACStageLibrary{Schema: 1, LocalOnly: true, Stages: env.stages}
	sifacStageLibrary = assetdata.PinnedSIFACStageLibrary()
	put := func(name string, data []byte) {
		if err := os.WriteFile(filepath.Join(dir, name), data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	register := func() error {
		b, err := json.Marshal(lib)
		if err != nil {
			t.Fatal(err)
		}
		put("installed", append([]byte(fmt.Sprintf("%x\n", sha256.Sum256(b))), b...))
		return assetdata.LoadPrivateSIFACStages(root)
	}
	if err := register(); err != nil || len(assetdata.ActiveSIFACStageLibrary().Stages) != 0 {
		t.Fatal("offered missing files", err)
	}
	for _, file := range append(files, env.stages[0]) {
		put(file.SHA256, env.files[file.File])
	}
	if err := register(); err != nil {
		t.Fatal(err)
	}
	if _, ok := assetdata.ActiveSIFACStageLibrary().FindSongLink(env.stages[0].ID, 93580); !ok {
		t.Fatal("unknown private link")
	}
	for _, file := range files {
		resp := env.get("/static/" + file.PackName)
		if resp.Code != 200 || !bytes.Equal(resp.Body.Bytes(), env.files[file.File]) {
			t.Fatal(resp.Code)
		}
		part := env.get("/static/"+file.PackName, "Range", "bytes=3-8")
		if part.Code != 206 || !bytes.Equal(part.Body.Bytes(), env.files[file.File][3:9]) {
			t.Fatal(part.Code)
		}
	}
	put(files[0].SHA256, []byte("broken"))
	if env.get("/static/"+files[0].PackName).Code < 400 {
		t.Fatal("served bad private file")
	}
	put("installed", []byte("invalid"))
	if assetdata.LoadPrivateSIFACStages(root) == nil || len(assetdata.ActiveSIFACStageLibrary().Stages) != 0 {
		t.Fatal("accepted broken metadata")
	}
	lib.LocalOnly = false
	lib.GitHubReleaseTag = "other"
	if register() == nil {
		t.Fatal("accepted an external source")
	}
	env.expectCounts(0, 0)
}
