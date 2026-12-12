package asset

import (
	"bytes"
	"context"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"net/http"
	"os"
	"strings"
	"testing"

	"elichika/assetdata"
)

// thumbnailSIFACTestStage pins a thumbnail on env's stage index and returns it as a file.
func thumbnailSIFACTestStage(t *testing.T, env *sifacStageTestEnv, index int) assetdata.SIFACStage {
	t.Helper()
	stage := &env.stages[index]
	data := append([]byte("\x89PNG\r\n\x1a\n"), []byte("thumbnail of "+stage.ID)...)
	digest := sha256.Sum256(data)
	sum := hex.EncodeToString(digest[:])
	stage.Thumbnail = &assetdata.SIFACStageThumbnail{File: assetdata.SIFACStageThumbnailName(stage.ID, sum) + ".png",
		Size: int64(len(data)), SHA256: sum}
	env.files[stage.Thumbnail.File] = data
	sifacStageLibrary.Stages = env.stages
	file, ok := stage.ThumbnailFile()
	if !ok || file.File != stage.Thumbnail.File || !assetdata.IsSIFACStagePackName(file.PackName) {
		t.Fatalf("thumbnail file %+v", file)
	}
	return file
}

func TestSIFACStageThumbnailIsFetchedCheckedAndStoredLikeAStageFile(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 2)
	file := thumbnailSIFACTestStage(t, env, 0)
	path, err := SIFACStageThumbnail(context.Background(), env.stages[0].ID)
	if err != nil {
		t.Fatal(err)
	}
	if data, _ := os.ReadFile(path); !bytes.Equal(data, env.files[file.File]) {
		t.Fatal("stored thumbnail differs from the pinned bytes")
	}
	env.expectStored(file, true)
	env.expectCounts(1, 0)
	// Verified on disk: no second download.
	if _, err := SIFACStageThumbnail(context.Background(), env.stages[0].ID); err != nil {
		t.Fatal(err)
	}
	env.expectCounts(1, 0)
	// A stage without a thumbnail, or one this build does not list, reaches no network.
	for _, id := range []string{env.stages[1].ID, "st999"} {
		if _, err := SIFACStageThumbnail(context.Background(), id); !errors.Is(err, ErrNoSIFACStageThumbnail) {
			t.Fatalf("%s: %v", id, err)
		}
	}
	env.expectCounts(1, 0)
}

func TestSIFACStageThumbnailWithWrongBytesIsRefused(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	file := thumbnailSIFACTestStage(t, env, 0)
	env.files[file.File] = bytes.Repeat([]byte{1}, int(file.Size))
	if _, err := SIFACStageThumbnail(context.Background(), env.stages[0].ID); err == nil {
		t.Fatal("a thumbnail with other bytes was accepted")
	}
	env.expectStored(file, false)
	env.expectCounts(1, 1)
}

func TestSIFACStageThumbnailIsNeverServedToTheGame(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	file := thumbnailSIFACTestStage(t, env, 0)
	// Not a stage or link file: a game request for the name never reaches the network.
	if response := env.get("/static/" + file.PackName); response.Code != http.StatusNotFound {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(0, 0)
}

func TestDownloadSIFACStagesBringsTheThumbnails(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 3)
	pictured := thumbnailSIFACTestStage(t, env, 0)
	broken := thumbnailSIFACTestStage(t, env, 2)
	delete(env.files, broken.File) // no host has this one
	if err := DownloadSIFACStagesContext(context.Background(), 1, nil, nil); err != nil {
		t.Fatalf("a missing thumbnail failed the stage download: %v", err)
	}
	for _, stage := range env.stages {
		env.expectStored(stage, true)
	}
	env.expectStored(pictured, true)
	env.expectStored(broken, false)
	// 3 stages and 1 thumbnail from archive.org; the missing thumbnail was asked of both hosts.
	if got := env.counts(); got != [3]int{5, 1, 0} {
		t.Fatalf("requests archive/github/cdn = %v", got)
	}
	// A second run downloads nothing new: the stored thumbnail is verified on disk.
	if err := DownloadSIFACStagesContext(context.Background(), 1, []string{env.stages[0].ID}, nil); err != nil {
		t.Fatal(err)
	}
	if got := env.counts(); got != [3]int{5, 1, 0} {
		t.Fatalf("requests archive/github/cdn after the second run = %v", got)
	}
	if strings.Contains(pictured.PackName, ".") {
		t.Fatal("the stored name carries the extension")
	}
}
