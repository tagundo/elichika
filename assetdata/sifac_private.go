package assetdata

import (
	"bytes"
	"crypto/sha256"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"sync/atomic"
)

// The embedded library retains exclusive control over network sources. With an
// empty library the local administrator can register already downloaded stage
// files. The server uses a frozen snapshot for one launch, including its UI.
const PrivateSIFACDirectory = ".sifac-stages"
const privateSIFACLimit = 4 << 20

var privateSIFAC atomic.Pointer[SIFACStageLibrary]

func RunningSIFACStageLibrary(fallback SIFACStageLibrary) SIFACStageLibrary {
	if p := privateSIFAC.Load(); p != nil && len(fallback.Stages) == 0 {
		return *p
	}
	return fallback
}

func ActiveSIFACStageLibrary() SIFACStageLibrary {
	return RunningSIFACStageLibrary(PinnedSIFACStageLibrary())
}

func LoadPrivateSIFACStages(root string) error {
	privateSIFAC.Store(nil)
	if len(PinnedSIFACStageLibrary().Stages) != 0 {
		return nil
	}
	folder := filepath.Join(root, PrivateSIFACDirectory)
	info, err := os.Lstat(folder)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil || !info.IsDir() {
		return errors.New("invalid private stage folder")
	}
	file := filepath.Join(folder, "installed")
	info, err = os.Lstat(file)
	if errors.Is(err, os.ErrNotExist) {
		return nil
	}
	if err != nil || !info.Mode().IsRegular() {
		return errors.New("invalid private stage file")
	}
	f, err := os.Open(file)
	if err != nil {
		return err
	}
	defer f.Close()
	data, err := io.ReadAll(io.LimitReader(f, privateSIFACLimit+66))
	if err != nil {
		return err
	}
	digest, raw, found := bytes.Cut(data, []byte("\n"))
	sum := sha256.Sum256(raw)
	if !found || len(raw) > privateSIFACLimit || string(digest) != hex.EncodeToString(sum[:]) {
		return errors.New("private stage list checksum mismatch")
	}
	library, err := ParseSIFACStageLibrary(raw)
	if err != nil {
		return err
	}
	if !library.LocalOnly || library.ArchiveItem != "" || library.ArchiveSession != "" || library.GitHubReleaseTag != "" {
		return errors.New("private stages must have no remote sources")
	}
	links, problems := library.SongLinks()
	if len(problems) > 0 {
		return errors.New("invalid private stage links")
	}
	// Do not turn a missing download into a broken choice. The asset handler
	// verifies full content hashes before serving a file, including range requests.
	available := make([]SIFACStage, 0, len(library.Stages))
	for _, stage := range library.Stages {
		if len(links[stage.ID]) == 0 || stage.Thumbnail != nil {
			return fmt.Errorf("invalid private stage %s", stage.ID)
		}
		ready := privateFileExists(folder, stage)
		for _, song := range links[stage.ID] {
			for _, asset := range song.Assets {
				ready = ready && privateFileExists(folder, asset.File)
			}
		}
		if ready {
			available = append(available, stage)
		}
	}
	library.Stages = available
	privateSIFAC.Store(&library)
	return nil
}

func privateFileExists(folder string, file SIFACStage) bool {
	info, err := os.Lstat(filepath.Join(folder, file.SHA256))
	return err == nil && info.Mode().IsRegular() && info.Size() == file.Size
}
