package asset

// Bulk-download support for the whole packs and metapacks the game needs.

import (
	"database/sql"
	"elichika/assetdata"
	"elichika/config"
	"elichika/log"

	"context"
	"fmt"
	"net/url"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// DownloadAllMissing downloads, with `workers` parallel downloads, every whole pack/metapack file the
// game needs that isn't already cached, from the CDN. Re-running it only fetches what's still missing.
func DownloadAllMissing(workers int) {
	if err := downloadMissingFiles(workers, assetdata.AllWholeFiles()); err != nil {
		log.Println("download_packs:", err)
	}
}

// DownloadMissing downloads only the selected profiles, including common files
// and whole metapacks. Invalid or unloaded profiles fail before any CDN request.
func DownloadMissing(workers int, selection assetdata.DownloadSelection) error {
	names, err := SelectedDownloadFiles(selection)
	if err != nil {
		return err
	}
	log.Printf("download_packs: selected %d whole files (%s)\n", len(names), selection)
	return downloadMissingFiles(workers, names)
}

// SelectedDownloadFiles uses the same effective served catalogs for CDN and
// Archive repair. The published Archive can include historical GL-only extras
// that were deliberately removed from the server's active catalog.
func SelectedDownloadFiles(selection assetdata.DownloadSelection) (map[string]struct{}, error) {
	return assetdata.SelectWholeFilesWithFallback(selection, func(profile assetdata.AssetProfile, names map[string]struct{}) error {
		return readInstalledDownloadProfile(config.AssetPath, profile, names)
	})
}

func readInstalledDownloadProfile(assetRoot string, profile assetdata.AssetProfile, names map[string]struct{}) error {
	platform := "a"
	if profile.Platform == assetdata.PlatformIOS {
		platform = "i"
	}
	file := "asset_" + platform + "_" + string(profile.Language) + ".db"
	path, err := filepath.Abs(filepath.Join(assetRoot, "db", string(profile.Region), file))
	if err != nil {
		return err
	}
	uri := url.URL{Scheme: "file", Path: filepath.ToSlash(path), RawQuery: "mode=ro"}
	if strings.HasPrefix(uri.Path, "//") {
		uri.Host = "localhost"
	} else if !strings.HasPrefix(uri.Path, "/") {
		uri.Path = "/" + uri.Path
	}
	database, err := sql.Open("sqlite", uri.String())
	if err != nil {
		return err
	}
	defer database.Close()
	// Match the profile index: a metapack and its constituent slices use
	// one whole file, and rows common to multiple profiles share one key.
	rows, err := database.Query(`SELECT metapack_name FROM metapack
		UNION SELECT COALESCE(metapack_name, pack_name) FROM m_asset_package_mapping`)
	if err != nil {
		return fmt.Errorf("read installed %s: %w", file, err)
	}
	defer rows.Close()
	for rows.Next() {
		var name sql.NullString
		if err := rows.Scan(&name); err != nil {
			return err
		}
		if name.Valid && name.String != "" {
			names[name.String] = struct{}{}
		}
	}
	return rows.Err()
}

// DownloadProgress is a bounded snapshot, never a growing list of file names.
// CompletedBytes counts transferred bytes, including bytes of a failed file.
// TotalBytes is zero when the source catalogs do not provide a whole-file size.
type DownloadProgress struct {
	Stage          string `json:"stage"`
	CompletedFiles int64  `json:"completed_files"`
	TotalFiles     int64  `json:"total_files"`
	CompletedBytes int64  `json:"completed_bytes"`
	TotalBytes     int64  `json:"total_bytes"`
}

// DownloadMissingContext reuses the CLI's profile selection and atomic pack
// cache writes. Cancellation reaches active HTTP requests and body reads.
// Progress callbacks are serialized and run at most once per second plus the
// initial/final snapshots, rather than once per byte or downloaded file.
func DownloadMissingContext(ctx context.Context, workers int, selection assetdata.DownloadSelection, progress func(DownloadProgress)) error {
	names, err := SelectedDownloadFiles(selection)
	if err != nil {
		return err
	}
	log.Printf("download_packs: selected %d whole files (%s); all loaded profiles contain %d whole files\n",
		len(names), selection, assetdata.ProfileWholeFileCount())
	return downloadMissingFilesContext(ctx, workers, names, progress)
}

func downloadMissingFiles(workers int, names map[string]struct{}) error {
	return downloadMissingFilesWithTimeout(context.Background(), workers, names, nil, 0)
}

func downloadMissingFilesContext(ctx context.Context, workers int, names map[string]struct{}, progress func(DownloadProgress)) error {
	return downloadMissingFilesWithTimeout(ctx, workers, names, progress, 10*time.Minute)
}

func downloadMissingFilesWithTimeout(ctx context.Context, workers int, names map[string]struct{}, progress func(DownloadProgress), fileTimeout time.Duration) error {
	if err := ctx.Err(); err != nil {
		return err
	}
	host := *config.Conf.CdnServer
	if host == "" || host == "elichika" || host == "elichika_tls" {
		return fmt.Errorf("cdn_server must be a real CDN url (not 'elichika'); aborting")
	}
	if _, err := sourceCDNURL(host, "source-check", nil); err != nil {
		return err
	}
	if workers < 1 {
		workers = 1
	}

	todo := make([]string, 0, len(names))
	skipped := 0
	for name := range names {
		if err := ctx.Err(); err != nil {
			return err
		}
		if assetdata.IsSIFACStagePackName(name) {
			skipped++
			continue
		}
		if _, ok := localPath(name); !ok {
			if strings.HasPrefix(name, "mvstudio_") {
				continue // an installed MV; no CDN has it, its installer repairs it
			}
			todo = append(todo, name)
		}
	}
	if skipped > 0 {
		log.Printf("download_packs: skipped %d SIFAC stage packs (use download_sifac_stages)\n", skipped)
	}
	total := len(todo)
	log.Printf("download_packs: %d missing of %d; downloading %d at a time\n", total, len(names), workers)
	if progress != nil {
		progress(DownloadProgress{Stage: "downloading", TotalFiles: int64(total)})
	}
	if total == 0 {
		log.Println("download_packs: nothing to do - everything is already cached")
		if progress != nil {
			progress(DownloadProgress{Stage: "finished"})
		}
		return nil
	}

	var done, failed, bytesTotal int64

	// live progress: print files done / MB downloaded / speed every few seconds so it's clearly
	// working. bytesTotal updates as data arrives (countWriter), so speed is shown even mid-file.
	stop := make(chan struct{})
	var repWg sync.WaitGroup
	repWg.Add(1)
	go func() {
		defer repWg.Done()
		t := time.NewTicker(time.Second)
		defer t.Stop()
		lastBytes := int64(0)
		lastTime := time.Now()
		lastLog := lastTime
		for {
			select {
			case <-stop:
				return
			case <-t.C:
				b := atomic.LoadInt64(&bytesTotal)
				now := time.Now()
				mbps := float64(b-lastBytes) / now.Sub(lastTime).Seconds() / 1e6
				lastBytes, lastTime = b, now
				if progress != nil {
					progress(DownloadProgress{Stage: "downloading", CompletedFiles: atomic.LoadInt64(&done), TotalFiles: int64(total), CompletedBytes: b})
				}
				if now.Sub(lastLog) >= 3*time.Second {
					log.Printf("download_packs: %d/%d files, %.1f MB so far, %.1f MB/s\n",
						atomic.LoadInt64(&done), total, float64(b)/1e6, mbps)
					lastLog = now
				}
			}
		}
	}()

	ch := make(chan string)
	var wg sync.WaitGroup
	for i := 0; i < workers; i++ {
		wg.Add(1)
		go func() {
			defer wg.Done()
			for name := range ch {
				if ctx.Err() != nil {
					return
				}
				fileContext, cancel := context.WithCancel(ctx)
				if fileTimeout > 0 {
					cancel()
					fileContext, cancel = context.WithTimeout(ctx, fileTimeout)
				}
				err := downloadSelectedPack(fileContext, host, name, &bytesTotal)
				cancel()
				if err != nil {
					if ctx.Err() != nil {
						return
					}
					atomic.AddInt64(&failed, 1)
					log.Printf("download_packs: failed %s: %v\n", name, err)
				}
				atomic.AddInt64(&done, 1)
			}
		}()
	}
queue:
	for _, name := range todo {
		select {
		case <-ctx.Done():
			break queue
		case ch <- name:
		}
	}
	close(ch)
	wg.Wait()
	close(stop)
	repWg.Wait()
	stage := "finished"
	if ctx.Err() != nil {
		stage = "cancelled"
	} else if failed != 0 {
		stage = "failed"
	}
	if progress != nil {
		progress(DownloadProgress{Stage: stage, CompletedFiles: atomic.LoadInt64(&done), TotalFiles: int64(total), CompletedBytes: atomic.LoadInt64(&bytesTotal)})
	}
	if err := ctx.Err(); err != nil {
		return err
	}
	log.Printf("download_packs: finished - %d downloaded, %d failed, %.1f MB total\n",
		total-int(failed), failed, float64(atomic.LoadInt64(&bytesTotal))/1e6)
	if failed != 0 {
		return fmt.Errorf("%d of %d downloads failed", failed, total)
	}
	return nil
}

func downloadSelectedPack(ctx context.Context, host, name string, progress *int64) error {
	if assetdata.IsSIFACStagePackName(name) {
		return errSIFACStageNotFromCDN
	}
	if pack, compact := assetdata.FindGLPreviewPack(name); compact {
		data, err := prepareGLPreviewPackContext(ctx, pack, nil, true)
		if err == nil {
			atomic.AddInt64(progress, int64(len(data)))
		}
		return err
	}
	source, err := sourceCDNURL(host, name, nil)
	if err != nil {
		return err
	}
	return downloadFromURLProgressWithContext(ctx, source, packPath(name), progress, nil)
}
