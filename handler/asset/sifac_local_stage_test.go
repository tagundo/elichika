package asset

import (
	"bytes"
	"net/http"
	"os"
	"testing"
)

func TestSIFACStageLocalOnlyServesPinnedFilesWithoutFallback(t *testing.T) {
	for _, mode := range []string{"android", "pc"} {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 2)
			sifacStageLibrary.ArchiveItem = ""
			sifacStageLibrary.ArchiveSession = ""
			sifacStageLibrary.GitHubReleaseTag = ""
			sifacStageLibrary.LocalOnly = true
			good, bad := env.stages[0], env.stages[1]
			for _, stage := range env.stages {
				if sources := sifacStageSources(sifacStageLibrary, stage); len(sources) != 0 {
					t.Fatal("unexpected source", sources)
				}
			}
			get := func(name string) int { return env.get("/static/" + name).Code }
			if get(bad.PackName) < 400 {
				t.Fatal("served missing file")
			}
			wrong := append([]byte(nil), env.data(bad)...)
			wrong[0] ^= 1
			if err := os.WriteFile(packPath(bad.PackName), wrong, 0600); err != nil {
				t.Fatal(err)
			}
			if get(bad.PackName) < 400 {
				t.Fatal("served corrupt file")
			}
			if err := os.WriteFile(packPath(good.PackName), env.data(good), 0600); err != nil {
				t.Fatal(err)
			}
			response := env.get("/static/" + good.PackName)
			if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(good)) {
				t.Fatalf("local stage status %d", response.Code)
			}
			env.expectCounts(0, 0)
		})
	}
}
