package asset

// SIFAC stage library (see assetdata/sifac_stages.go). Elichika always serves stage packs itself,
// in every cdn_cache / cdn_server / cdn_partial_file_capability mode. A listed stage that is not on
// disk is fetched from the maintainer's archive.org item, then from the GitHub release of
// tagundo/elichika, checked against the pinned size and SHA-256, and stored atomically in the pack
// cache. If every source fails the request fails; nothing falls back to cdn_server.

import (
	"context"
	"crypto/sha256"
	"crypto/tls"
	"elichika/assetdata"
	"elichika/config"
	"elichika/log"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"time"
	"unicode/utf8"

	"github.com/gin-gonic/gin"
)

const sifacStageGitHubRepository = "tagundo/elichika"

var (
	// Only _test.go files change these; no config key or environment variable does.
	sifacArchiveDownloadBase = "https://archive.org/download/"
	sifacGitHubDownloadBase  = "https://github.com/" + sifacStageGitHubRepository + "/releases/download/"

	sifacStageLibrary = assetdata.PinnedSIFACStageLibrary()
	// sifacStageURLRefusal names the part of a URL that the stage-host allowlist refuses, or
	// returns "" for an allowed URL.
	sifacStageURLRefusal = defaultSIFACStageURLRefusal
	// Liveness, not total time: a slow but steady transfer always completes. One source gets
	// sifacStageResponseTimeout for its response headers (every retry, redirect and the one 429
	// wait), then must deliver sifacStageMinProgress bytes (or the rest of the file) in every
	// sifacStageStallTimeout window. With at most two sources this also bounds a detached fill.
	sifacStageResponseTimeout = 5 * time.Minute
	sifacStageStallTimeout    = 60 * time.Second
	sifacStageMinProgress     = int64(64 << 10)
	sifacStageRateLimitWait   = 60 * time.Second // longest wait for one Retry-After on HTTP 429
	// Abandoned temp files older than this are removed by download_sifac_stages, which may run
	// next to a server whose fills own younger temps.
	sifacStageTempMaxAge = 24 * time.Hour
	// At server start no fill of this process exists yet; a live fill of another process (a
	// download_sifac_stages run) writes its temp at least every few minutes, see above.
	sifacStageTempStartupAge = 30 * time.Minute

	errSIFACStageNotFromCDN = errors.New("SIFAC stage packs are never fetched from the source CDN")
	errSIFACStageSlice      = errors.New("a SIFAC stage pack is a whole file; no pack can be a slice of one")
	// ErrNoSIFACStages is returned before any disk or network access when the build lists no stage.
	ErrNoSIFACStages = errors.New("this build lists no SIFAC stages yet; nothing to download")
	// ErrNoSIFACStageThumbnail: the build does not list the stage, or pins no thumbnail for it.
	ErrNoSIFACStageThumbnail = errors.New("this build pins no thumbnail for that SIFAC stage")
)

type sifacStageSource struct{ name, url string }

// sifacStageSources builds the source URLs from constants and validated manifest fields only,
// archive.org first. The manifest cannot name any other host.
func sifacStageSources(lib assetdata.SIFACStageLibrary, stage assetdata.SIFACStage) []sifacStageSource {
	var sources []sifacStageSource
	if lib.ArchiveItem != "" {
		sources = append(sources, sifacStageSource{"archive.org",
			sifacArchiveDownloadBase + url.PathEscape(lib.ArchiveItem) + "/" + url.PathEscape(stage.File)})
	}
	if lib.GitHubReleaseTag != "" {
		sources = append(sources, sifacStageSource{"github",
			sifacGitHubDownloadBase + url.PathEscape(lib.GitHubReleaseTag) + "/" + url.PathEscape(stage.File)})
	}
	return sources
}

// defaultSIFACStageURLRefusal accepts the stage hosts and the hosts they redirect downloads to.
// It returns the first refused part: "scheme" (not https), "userinfo", "port" (not 443) or "host".
func defaultSIFACStageURLRefusal(u *url.URL) string {
	switch {
	case u == nil:
		return "URL"
	case u.Scheme != "https":
		return "scheme"
	case u.User != nil:
		return "userinfo"
	case u.Opaque != "": // "https:archive.org/x" has no host
		return "host"
	}
	if port := u.Port(); port != "" && port != "443" {
		return "port"
	}
	host := u.Hostname()
	// ASCII only: net/http dials the IDNA form of a Unicode host, while strings.ToLower maps
	// U+0130 to ASCII i, so "archİve.org" would pass as archive.org but dial xn--archive-bie.org.
	// An ASCII host is dialed exactly as checked here.
	for index := 0; index < len(host); index++ {
		if host[index] >= utf8.RuneSelf {
			return "host"
		}
	}
	host = strings.ToLower(host)
	if host == "archive.org" || strings.HasSuffix(host, ".archive.org") || host == "github.com" ||
		host == "objects.githubusercontent.com" || host == "release-assets.githubusercontent.com" {
		return ""
	}
	return "host"
}

// sifacStageRedirectRefused names the refused part of a redirect target, with the scheme, port or
// host name it had. It never quotes the URL, its path, its query or its userinfo.
func sifacStageRedirectRefused(u *url.URL, part string) error {
	detail := part
	switch part {
	case "scheme":
		detail = fmt.Sprintf("scheme %q", u.Scheme)
	case "port":
		detail = fmt.Sprintf("port %q", u.Port())
	case "host":
		if u.Hostname() == "" { // "https:archive.org/x" (opaque) or "https:///x"
			detail = "URL without a host"
		} else {
			detail = fmt.Sprintf("host %q", u.Hostname())
		}
	}
	return noRetryError{fmt.Errorf("stage source redirected to a disallowed %s", detail)}
}

// sifacStageClient shares httpClient's transport and timeouts. Every redirect must stay on the
// allowlist; a refused or unparseable redirect is final for that source (no retry). Signed queries
// are kept.
func sifacStageClient() *http.Client {
	client := *httpClient
	base := client.Transport
	if base == nil {
		base = http.DefaultTransport
	}
	client.Transport = sifacStageRedirectTransport{base}
	client.CheckRedirect = func(next *http.Request, previous []*http.Request) error {
		if len(previous) >= 10 {
			return noRetryError{errors.New("too many stage-source redirects")}
		}
		if part := sifacStageURLRefusal(next.URL); part != "" {
			return sifacStageRedirectRefused(next.URL, part)
		}
		return nil
	}
	return &client
}

// sifacStageRedirectTransport refuses a redirect that net/http would follow but whose Location
// net/url cannot parse. net/http fails such a redirect before CheckRedirect, with the whole
// Location (signed query included) in an error that getWithRetry would retry.
type sifacStageRedirectTransport struct{ base http.RoundTripper }

func (t sifacStageRedirectTransport) RoundTrip(req *http.Request) (*http.Response, error) {
	res, err := t.base.RoundTrip(req)
	if err != nil {
		return nil, err
	}
	switch res.StatusCode {
	case http.StatusMovedPermanently, http.StatusFound, http.StatusSeeOther, http.StatusTemporaryRedirect, http.StatusPermanentRedirect:
		if location := res.Header.Get("Location"); location != "" {
			if _, err := req.URL.Parse(location); err != nil {
				res.Body.Close()
				return nil, noRetryError{errors.New("invalid redirect")}
			}
		}
	}
	return res, nil
}

// sifacStageReason reduces a transfer error to a reason without URLs (signed redirect queries
// included) or response bodies. The text inside a url.Error can quote a URL, so it becomes a fixed
// reason; only this file's own refusals (noRetryError: a scheme, port or host name at most) keep
// their text.
func sifacStageReason(err error) error {
	var status *retryStatusError
	if errors.As(err, &status) {
		return fmt.Errorf("HTTP %d", status.code)
	}
	var request *url.Error
	if !errors.As(err, &request) {
		return err
	}
	var final noRetryError
	var dns *net.DNSError
	var certificate *tls.CertificateVerificationError
	var record tls.RecordHeaderError
	switch inner := request.Err; {
	case errors.As(inner, &final):
		return final.error
	case errors.Is(inner, context.Canceled) || errors.Is(inner, context.DeadlineExceeded):
		return inner // the caller checks its context with errors.Is
	case request.Timeout():
		return errors.New("timeout")
	case strings.HasPrefix(inner.Error(), "failed to parse Location header"):
		return errors.New("invalid redirect")
	case errors.Is(inner, syscall.ECONNREFUSED):
		return errors.New("connection refused")
	case errors.Is(inner, syscall.ECONNRESET):
		return errors.New("connection reset")
	case errors.Is(inner, io.EOF) || errors.Is(inner, io.ErrUnexpectedEOF):
		return errors.New("connection closed")
	case errors.As(inner, &dns):
		return errors.New("DNS lookup failed")
	case errors.As(inner, &certificate) || errors.As(inner, &record) || strings.Contains(inner.Error(), "tls: "):
		return errors.New("TLS error")
	}
	return errors.New("connection failed")
}

// sifacStageGet is getWithRetry plus one wait (at most sifacStageRateLimitWait) on HTTP 429.
func sifacStageGet(ctx context.Context, address string) (*http.Response, error) {
	client := sifacStageClient()
	res, err := getWithRetry(ctx, client, address)
	if err != nil || res.StatusCode != http.StatusTooManyRequests {
		return res, err
	}
	wait := 5 * time.Second
	value := strings.TrimSpace(res.Header.Get("Retry-After"))
	if seconds, err := strconv.Atoi(value); err == nil {
		wait = time.Duration(seconds) * time.Second
	} else if at, err := http.ParseTime(value); err == nil {
		wait = time.Until(at)
	}
	res.Body.Close()
	timer := time.NewTimer(max(0, min(wait, sifacStageRateLimitWait)))
	select {
	case <-ctx.Done():
		timer.Stop()
		return nil, ctx.Err()
	case <-timer.C:
	}
	return getWithRetry(ctx, client, address)
}

// stallReader cancels the transfer when fewer than minimum bytes arrive within one window. The
// caller stops the timer when the body ends, so the last window only needs the rest of the file.
// There is no total deadline: a slow but progressing transfer always completes.
type stallReader struct {
	reader   io.Reader
	timer    *time.Timer
	window   time.Duration
	minimum  int64
	progress int64 // bytes since the last window started
	fired    atomic.Bool
}

func newStallReader(reader io.Reader, window time.Duration, minimum int64, cancel context.CancelFunc) *stallReader {
	stall := &stallReader{reader: reader, window: window, minimum: max(1, minimum)}
	stall.timer = time.AfterFunc(window, func() { stall.fired.Store(true); cancel() })
	return stall
}

func (s *stallReader) Read(p []byte) (int, error) {
	n, err := s.reader.Read(p)
	s.progress += int64(n)
	if s.progress >= s.minimum && !s.fired.Load() {
		s.timer.Reset(s.window)
		s.progress = 0
	}
	return n, err
}

// How a download writes, syncs, closes and renames its temp file. Tests replace them to simulate a
// full disk; a filesystem that allocates space late (NFS, SMB, FUSE with a writeback cache) can
// report ENOSPC at fsync or close instead of at write.
var (
	sifacStageTempWriter = func(tmp *os.File) io.Writer { return tmp }
	sifacStageSync       = (*os.File).Sync
	sifacStageClose      = (*os.File).Close
	sifacStageRename     = os.Rename
)

// sifacStageLocalError is a failure to write the pack folder, such as a full disk. Another source
// cannot fix it, so the fill stops at once instead of downloading the stage again, and the bulk
// download stops instead of downloading every other stage only to fail the same way.
type sifacStageLocalError struct{ error }

func (e sifacStageLocalError) Unwrap() error { return e.error }

// sifacStageLocalWriter marks every write error of the temp file as local.
type sifacStageLocalWriter struct{ io.Writer }

func (w sifacStageLocalWriter) Write(p []byte) (int, error) {
	n, err := w.Writer.Write(p)
	if err == nil && n < len(p) {
		err = io.ErrShortWrite
	}
	if err != nil {
		err = sifacStageLocalError{err}
	}
	return n, err
}

// fetchSIFACStageFrom downloads one source into tmp and checks the exact pinned size and SHA-256.
func fetchSIFACStageFrom(ctx context.Context, src sifacStageSource, stage assetdata.SIFACStage, tmp *os.File, progress *int64) error {
	if target, err := url.Parse(src.url); err != nil || sifacStageURLRefusal(target) != "" {
		return errors.New("source URL is not an allowed stage host")
	}
	sourceContext, cancel := context.WithCancel(ctx)
	defer cancel()
	// The deadline covers the response headers only; the body is kept live by stallReader.
	responseTimer := time.AfterFunc(sifacStageResponseTimeout, cancel)
	res, err := sifacStageGet(sourceContext, src.url)
	if !responseTimer.Stop() { // the deadline passed: the request context is (being) cancelled
		if err == nil {
			res.Body.Close()
		}
		if ctx.Err() != nil {
			return ctx.Err()
		}
		return fmt.Errorf("no response within %gs", sifacStageResponseTimeout.Seconds())
	}
	if err != nil {
		return sifacStageReason(err)
	}
	defer res.Body.Close()
	if res.StatusCode != http.StatusOK {
		return fmt.Errorf("HTTP %d", res.StatusCode)
	}
	if res.ContentLength >= 0 && res.ContentLength != stage.Size {
		return fmt.Errorf("size %d, pinned %d", res.ContentLength, stage.Size)
	}
	if _, err := tmp.Seek(0, io.SeekStart); err != nil {
		return sifacStageLocalError{err}
	}
	if err := tmp.Truncate(0); err != nil {
		return sifacStageLocalError{err}
	}
	hash := sha256.New()
	writers := []io.Writer{sifacStageLocalWriter{sifacStageTempWriter(tmp)}, hash}
	if progress != nil {
		writers = append(writers, countWriter{progress})
	}
	body := newStallReader(io.LimitReader(res.Body, stage.Size+1), sifacStageStallTimeout, sifacStageMinProgress, cancel)
	n, err := io.Copy(io.MultiWriter(writers...), body)
	body.timer.Stop()
	if err != nil {
		var local sifacStageLocalError
		if errors.As(err, &local) {
			return local
		}
		if ctx.Err() == nil && body.fired.Load() {
			return fmt.Errorf("under %d bytes in %gs", body.minimum, sifacStageStallTimeout.Seconds())
		}
		return sifacStageReason(err)
	}
	switch {
	case n > stage.Size:
		return errors.New("body exceeds the pinned size")
	case n < stage.Size:
		return fmt.Errorf("short body: %d of %d bytes", n, stage.Size)
	case hex.EncodeToString(hash.Sum(nil)) != stage.SHA256:
		return errors.New("sha256 mismatch")
	}
	return nil
}

// fetchSIFACStage tries every stage source in order and publishes only verified bytes at dest.
// The temp file is created first, so an unwritable pack folder fails before any network access, and
// a write error during a download (a full disk) ends the fill without trying the next source.
// A failure to sync, close or rename the verified temp file is a local error too: the temp file has
// a random name, so the cause is the pack folder or its storage, not the stage. The one cause
// specific to a stage, a folder sitting at dest (rename cannot replace it), fails that stage alone,
// before any network access and without stopping a bulk download.
// On error nothing is published and no temp file remains. It never calls any CDN function.
func fetchSIFACStage(ctx context.Context, stage assetdata.SIFACStage, dest string, progress *int64) error {
	sources := sifacStageSources(assetdata.RunningSIFACStageLibrary(sifacStageLibrary), stage)
	if len(sources) == 0 {
		return errors.New("no stage source is configured in this build")
	}
	dir := filepath.Dir(dest)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return fmt.Errorf("cannot write the pack folder: %w", sifacStageLocalError{err})
	}
	if info, err := os.Lstat(dest); err == nil && info.IsDir() {
		return fmt.Errorf("cannot store %s: a folder is in its place: %s", stage.PackName, dest)
	}
	// Same directory as dest, so the rename is atomic; the leading dot keeps it out of the index.
	tmp, err := os.CreateTemp(dir, ".sifacstage-*.tmp")
	if err != nil {
		return fmt.Errorf("cannot write the pack folder: %w", sifacStageLocalError{err})
	}
	published := false
	defer func() {
		if !published {
			tmp.Close()
			os.Remove(tmp.Name())
		}
	}()
	var failures []string
	for _, src := range sources {
		if err := ctx.Err(); err != nil {
			return err
		}
		log.Printf("sifac stage %s v%d: downloading %s from %s\n", stage.ID, stage.Version, stage.PackName, src.name)
		err := fetchSIFACStageFrom(ctx, src, stage, tmp, progress)
		if err == nil {
			if err := publishSIFACStage(tmp, dest); err != nil {
				return fmt.Errorf("cannot write the pack folder: store %s: %w", stage.PackName, sifacStageLocalError{err})
			}
			published = true
			rememberSIFACStage(dest, stage)
			log.Printf("sifac stage %s v%d: verified %.1f MB from %s\n", stage.ID, stage.Version, float64(stage.Size)/1e6, src.name)
			return nil
		}
		if ctx.Err() != nil { // the whole fill was cancelled or timed out
			return ctx.Err()
		}
		if errors.As(err, new(sifacStageLocalError)) { // the pack folder, not the source, failed
			return fmt.Errorf("cannot write the pack folder: %w", err)
		}
		failures = append(failures, src.name+": "+err.Error())
	}
	return fmt.Errorf("every stage source failed (%s)", strings.Join(failures, "; "))
}

func publishSIFACStage(tmp *os.File, dest string) error {
	if err := sifacStageSync(tmp); err != nil {
		return err
	}
	if err := sifacStageClose(tmp); err != nil {
		return err
	}
	if err := sifacStageRename(tmp.Name(), dest); err != nil {
		return err
	}
	// Best effort: Android shared storage may refuse a directory fsync.
	if directory, err := os.Open(filepath.Dir(dest)); err == nil {
		directory.Sync()
		directory.Close()
	}
	return nil
}

// Verified stage files: path -> size, mtime and digest at the time the bytes were checked. A file
// is hashed once per process for each (path, size, mtime) before it is first served, because the
// game checks packs by name and size only and would keep a corrupt copy for good.
type sifacStageCheck struct {
	size, modTime int64
	sha256        string
}

var sifacStageChecked sync.Map

func sifacStageCheckFor(path string, stage assetdata.SIFACStage) (sifacStageCheck, bool) {
	info, err := os.Stat(path)
	if err != nil || !info.Mode().IsRegular() || info.Size() != stage.Size {
		return sifacStageCheck{}, false
	}
	return sifacStageCheck{info.Size(), info.ModTime().UnixNano(), stage.SHA256}, true
}

func rememberSIFACStage(path string, stage assetdata.SIFACStage) {
	if check, ok := sifacStageCheckFor(path, stage); ok {
		sifacStageChecked.Store(path, check)
	}
}

// sifacStageKnownGood reports, without reading the file, that path was already verified unchanged.
func sifacStageKnownGood(path string, stage assetdata.SIFACStage) bool {
	check, ok := sifacStageCheckFor(path, stage)
	cached, found := sifacStageChecked.Load(path)
	return ok && found && cached.(sifacStageCheck) == check
}

// sifacStageFileVerified hashes path unless it is already known good.
func sifacStageFileVerified(path string, stage assetdata.SIFACStage) bool {
	if sifacStageKnownGood(path, stage) {
		return true
	}
	check, ok := sifacStageCheckFor(path, stage)
	if !ok || !fileMatchesSHA256(path, stage.Size, stage.SHA256) {
		sifacStageChecked.Delete(path)
		return false
	}
	sifacStageChecked.Store(path, check)
	return true
}

func fileMatchesSHA256(path string, size int64, sha string) bool {
	file, err := os.Open(path)
	if err != nil {
		return false
	}
	defer file.Close()
	hash := sha256.New()
	n, err := io.Copy(hash, io.LimitReader(file, size+1))
	return err == nil && n == size && hex.EncodeToString(hash.Sum(nil)) == sha
}

// ensureSIFACStageLocked is the single decision point for "verified on disk, or fetch". The
// on-demand fill and the bulk download both run it under the pack's cache lock, so they never
// download the same stage twice.
func ensureSIFACStageLocked(ctx context.Context, stage assetdata.SIFACStage, progress *int64) (path string, fetched bool, err error) {
	lock := cacheLockFor(stage.PackName)
	lock.Lock()
	defer lock.Unlock()
	if len(sifacStageLibrary.Stages) == 0 && assetdata.ActiveSIFACStageLibrary().LocalOnly {
		p := filepath.Join(config.RootPath, assetdata.PrivateSIFACDirectory, stage.SHA256)
		info, err := os.Lstat(p)
		if err != nil || !info.Mode().IsRegular() || !sifacStageFileVerified(p, stage) {
			return "", false, errors.New("missing or corrupt private stage file")
		}
		return p, false, nil
	}
	if p, ok := localPath(stage.PackName); ok && sifacStageFileVerified(p, stage) {
		return p, false, nil
	}
	dest := packPath(stage.PackName)
	if err := fetchSIFACStage(ctx, stage, dest, progress); err != nil {
		return "", false, err
	}
	return dest, true, nil
}

// One detached fill per stage. Waiting requests return when their client goes away; the fill keeps
// running so the game's retry finds the file. It has no total deadline of its own: every source
// attempt is bounded by the response deadline and the progress floor (see sifacStageMinProgress).
type sifacStageFill struct {
	done chan struct{}
	path string
	err  error
}

var (
	sifacStageFillsMu sync.Mutex
	sifacStageFills   = map[string]*sifacStageFill{}
)

func startSIFACStageFill(stage assetdata.SIFACStage) *sifacStageFill {
	sifacStageFillsMu.Lock()
	defer sifacStageFillsMu.Unlock()
	if fill := sifacStageFills[stage.PackName]; fill != nil {
		return fill
	}
	fill := &sifacStageFill{done: make(chan struct{})}
	sifacStageFills[stage.PackName] = fill
	go func() {
		fill.path, _, fill.err = ensureSIFACStageLocked(context.Background(), stage, nil)
		if fill.err != nil {
			log.Printf("sifac stage %s (%s v%d) %s: %v\n", stage.ID, stage.Source, stage.Version, stage.PackName, fill.err)
		}
		sifacStageFillsMu.Lock()
		delete(sifacStageFills, stage.PackName)
		sifacStageFillsMu.Unlock()
		close(fill.done)
	}()
	return fill
}

// ensureSIFACStage returns a verified local path for stage. It returns early with ctx's error when
// the caller goes away; the fill it started or joined continues.
func ensureSIFACStage(ctx context.Context, stage assetdata.SIFACStage) (string, error) {
	if p, ok := localPath(stage.PackName); ok && sifacStageKnownGood(p, stage) {
		return p, nil
	}
	fill := startSIFACStageFill(stage)
	select {
	case <-fill.done:
		return fill.path, fill.err
	case <-ctx.Done():
		return "", ctx.Err()
	}
}

// serveSIFACStage runs for every name in the reserved namespace, before any catalog lookup.
func serveSIFACStage(ctx *gin.Context, name string) {
	SweepSIFACStageTempsAtStartup()
	stage, known := assetdata.RunningSIFACStageLibrary(sifacStageLibrary).FindFile(name) // a stage file or a song x stage link file
	if !known {
		// A superseded or unknown name: disk only. No network, never the CDN.
		if p, ok := localPath(name); ok {
			ctx.File(p)
			return
		}
		ctx.Status(http.StatusNotFound)
		return
	}
	p, err := ensureSIFACStage(ctx.Request.Context(), stage)
	if err != nil {
		if ctx.Request.Context().Err() != nil {
			ctx.Status(http.StatusServiceUnavailable) // the client left; the fill continues
		} else {
			ctx.Status(http.StatusBadGateway)
		}
		return
	}
	ctx.File(p) // http.ServeFile: Range and 206 work as for every other whole pack
}

// SIFACStageThumbnail returns a verified local path of a stage's thumbnail (assetdata
// SIFACStage.ThumbnailFile). A thumbnail that is not on disk is fetched like a stage file: from the
// archive.org item, then the GitHub release, checked against its pinned size and SHA-256 and stored
// in the pack folder; never from the CDN. The admin page (SIFAC stages) shows it.
func SIFACStageThumbnail(ctx context.Context, stageID string) (string, error) {
	stage, listed := assetdata.RunningSIFACStageLibrary(sifacStageLibrary).Lookup(stageID)
	if !listed {
		return "", ErrNoSIFACStageThumbnail
	}
	file, pinned := stage.ThumbnailFile()
	if !pinned {
		return "", ErrNoSIFACStageThumbnail
	}
	SweepSIFACStageTempsAtStartup()
	return ensureSIFACStage(ctx, file)
}

// downloadSIFACStageThumbnails fetches the thumbnails of stages that are not verified on disk. A
// thumbnail that no source delivers is logged and counted in failed: the admin page then shows that
// stage by name, so it does not fail the stage download. A local write error (a full disk, an
// unwritable pack folder) is returned, like for stage files.
func downloadSIFACStageThumbnails(ctx context.Context, stages []assetdata.SIFACStage) (fetched, failed int, err error) {
	for _, stage := range stages {
		file, pinned := stage.ThumbnailFile()
		if !pinned {
			continue
		}
		if err := ctx.Err(); err != nil {
			return fetched, failed, err
		}
		_, downloaded, err := ensureSIFACStageLocked(ctx, file, nil)
		switch {
		case err == nil:
			if downloaded {
				fetched++
			}
		case ctx.Err() != nil:
			return fetched, failed, ctx.Err()
		case errors.As(err, new(sifacStageLocalError)):
			return fetched, failed, fmt.Errorf("SIFAC stage thumbnails stopped at %s: %w", stage.ID, err)
		default:
			failed++
			log.Printf("download_sifac_stages: the thumbnail of %s was not downloaded (the admin page shows the stage by name): %v\n",
				stage.ID, err)
		}
	}
	return fetched, failed, nil
}

// DownloadSIFACStages is the download_sifac_stages CLI entry point.
func DownloadSIFACStages(workers int, ids []string) error {
	return DownloadSIFACStagesContext(context.Background(), workers, ids, nil)
}

// DownloadSIFACStagesContext verifies every selected stage on disk by size and SHA-256 and
// downloads the missing or different ones from the stage sources. ids == nil selects every stage;
// selecting ids is the hook for fetching one stage (download_sifac_stages st011). Progress uses the
// same bounded snapshot as the CDN bulk download. Superseded versions are kept on disk. Any failure
// to write the pack folder (create it or a temp file, or write, fsync, close or rename a temp file;
// a full disk, for example) stops the run at once and is returned with its cause. A folder sitting
// where one stage's file belongs fails that stage only, and the other stages still download.
func DownloadSIFACStagesContext(ctx context.Context, workers int, ids []string, progress func(DownloadProgress)) error {
	library := assetdata.RunningSIFACStageLibrary(sifacStageLibrary)
	if len(library.Stages) == 0 {
		return ErrNoSIFACStages
	}
	selected := library.Stages
	if ids != nil {
		selected = make([]assetdata.SIFACStage, 0, len(ids))
		for _, id := range ids {
			stage, ok := library.Lookup(id)
			if !ok {
				return fmt.Errorf("this build does not list SIFAC stage %q", id)
			}
			selected = append(selected, stage)
		}
	}
	if workers == 0 {
		workers = int(config.Conf.ArchiveWorkers())
	}
	workers = max(1, min(4, workers))
	report := func(snapshot DownloadProgress) {
		if progress != nil {
			progress(snapshot)
		}
	}
	report(DownloadProgress{Stage: "preparing", TotalFiles: int64(len(selected))})
	if removed := sweepSIFACStageTemps(sifacStageTempMaxAge); removed > 0 {
		log.Printf("download_sifac_stages: removed %d abandoned temporary files\n", removed)
	}
	var todo []assetdata.SIFACStage
	var selectedBytes, todoBytes int64
	for _, stage := range selected {
		if err := ctx.Err(); err != nil {
			report(DownloadProgress{Stage: "cancelled", TotalFiles: int64(len(selected))})
			return err
		}
		selectedBytes += stage.Size
		if p, ok := localPath(stage.PackName); ok && sifacStageFileVerified(p, stage) {
			continue
		}
		todo = append(todo, stage)
		todoBytes += stage.Size
	}
	total := len(todo)
	log.Printf("download_sifac_stages: library has %d stages (%.1f MB); %d already verified, %d to download (%.1f MB), %d at a time\n",
		len(selected), float64(selectedBytes)/1e6, len(selected)-total, total, float64(todoBytes)/1e6, workers)
	report(DownloadProgress{Stage: "downloading", TotalFiles: int64(total), TotalBytes: todoBytes})

	var done, failed, fetched, bytesTotal int64
	// The first local write error (a full disk, an unwritable pack folder) stops the whole run: each
	// failed temp is removed, so every later stage would download about the free space again and
	// fail the same way.
	var stopOnce sync.Once
	var stopped error
	if total > 0 {
		run, stopRun := context.WithCancel(ctx)
		defer stopRun()
		stop := make(chan struct{})
		var reporter sync.WaitGroup
		reporter.Add(1)
		go func() {
			defer reporter.Done()
			ticker := time.NewTicker(time.Second)
			defer ticker.Stop()
			lastBytes, lastTime := int64(0), time.Now()
			lastLog := lastTime
			for {
				select {
				case <-stop:
					return
				case now := <-ticker.C:
					current := atomic.LoadInt64(&bytesTotal)
					mbps := float64(current-lastBytes) / now.Sub(lastTime).Seconds() / 1e6
					lastBytes, lastTime = current, now
					report(DownloadProgress{Stage: "downloading", CompletedFiles: atomic.LoadInt64(&done), TotalFiles: int64(total),
						CompletedBytes: current, TotalBytes: todoBytes})
					if now.Sub(lastLog) >= 3*time.Second {
						log.Printf("download_sifac_stages: %d/%d stages, %.1f MB so far, %.1f MB/s\n",
							atomic.LoadInt64(&done), total, float64(current)/1e6, mbps)
						lastLog = now
					}
				}
			}
		}()
		queue := make(chan assetdata.SIFACStage)
		var group sync.WaitGroup
		for worker := 0; worker < workers; worker++ {
			group.Add(1)
			go func() {
				defer group.Done()
				for stage := range queue {
					if run.Err() != nil {
						return
					}
					_, downloaded, err := ensureSIFACStageLocked(run, stage, &bytesTotal)
					if err != nil {
						if run.Err() != nil {
							return // cancelled, or stopped by another worker's local write error
						}
						atomic.AddInt64(&failed, 1)
						log.Printf("download_sifac_stages: failed %s v%d: %v\n", stage.ID, stage.Version, err)
						if errors.As(err, new(sifacStageLocalError)) {
							stopOnce.Do(func() {
								stopped = fmt.Errorf("SIFAC stage downloads stopped at %s v%d: %w", stage.ID, stage.Version, err)
							})
							stopRun()
						}
					} else if downloaded {
						atomic.AddInt64(&fetched, 1)
					}
					atomic.AddInt64(&done, 1)
				}
			}()
		}
	enqueue:
		for _, stage := range todo {
			select {
			case <-run.Done():
				break enqueue
			case queue <- stage:
			}
		}
		close(queue)
		group.Wait()
		close(stop)
		reporter.Wait()
	}
	// Each selected stage's thumbnail comes with it (small files, one at a time, after the stages).
	if ctx.Err() == nil && stopped == nil {
		thumbnails, thumbnailsFailed, err := downloadSIFACStageThumbnails(ctx, selected)
		if err != nil && ctx.Err() == nil {
			stopped = err
		}
		if thumbnails+thumbnailsFailed != 0 {
			log.Printf("download_sifac_stages: thumbnails - %d downloaded, %d not downloaded\n", thumbnails, thumbnailsFailed)
		}
	}

	stage := "finished"
	if ctx.Err() != nil {
		stage = "cancelled"
	} else if failed != 0 {
		stage = "failed"
	}
	report(DownloadProgress{Stage: stage, CompletedFiles: atomic.LoadInt64(&done), TotalFiles: int64(total),
		CompletedBytes: atomic.LoadInt64(&bytesTotal), TotalBytes: todoBytes})
	if err := ctx.Err(); err != nil {
		return err
	}
	if stopped != nil {
		return stopped
	}
	if failed != 0 {
		return fmt.Errorf("%d of %d SIFAC stage downloads failed", failed, total)
	}
	log.Printf("download_sifac_stages: finished - %d downloaded, %d reused\n", fetched, len(selected)-int(fetched))
	return nil
}

var sifacStageStartupSweep sync.Once

// SweepSIFACStageTempsAtStartup removes the temp files of fills that an earlier server process
// left behind (pkill -9, or SIGTERM, skips deferred cleanup). main calls it once the server
// listens; serveSIFACStage also calls it (every entry point), so it finishes before the first fill
// of this process starts.
func SweepSIFACStageTempsAtStartup() {
	sifacStageStartupSweep.Do(func() {
		if removed := sweepSIFACStageTemps(sifacStageTempStartupAge); removed > 0 {
			log.Printf("sifac stage: removed %d abandoned temporary files\n", removed)
		}
	})
}

// sweepSIFACStageTemps removes this feature's own temp files, not modified for minAge, left by a
// killed process. It lists the top level of the pack folder only and never touches any other file.
func sweepSIFACStageTemps(minAge time.Duration) int {
	dir := cacheDir()
	entries, err := os.ReadDir(dir)
	if err != nil {
		return 0
	}
	removed := 0
	for _, entry := range entries {
		name := entry.Name()
		if !strings.HasPrefix(name, ".sifacstage-") || !strings.HasSuffix(name, ".tmp") || !entry.Type().IsRegular() {
			continue
		}
		if info, err := entry.Info(); err != nil || time.Since(info.ModTime()) < minAge {
			continue
		}
		if os.Remove(filepath.Join(dir, name)) == nil {
			removed++
		}
	}
	return removed
}

// ParseSIFACStageOptions parses download_sifac_stages [--workers N] [STAGE_ID ...].
func ParseSIFACStageOptions(args []string) (workers int, ids []string, err error) {
	seen := map[string]bool{}
	for index := 0; index < len(args); index++ {
		arg := args[index]
		switch {
		case arg == "--workers":
			if workers != 0 {
				return 0, nil, errors.New("--workers was given twice")
			}
			if index+1 >= len(args) {
				return 0, nil, errors.New("--workers needs a value from 1 to 4")
			}
			index++
			workers, err = strconv.Atoi(args[index])
			if err != nil || workers < 1 || workers > 4 {
				return 0, nil, fmt.Errorf("invalid worker count %q: use 1 to 4", args[index])
			}
		case assetdata.ValidSIFACStageID(arg):
			if seen[arg] {
				return 0, nil, fmt.Errorf("stage %s was given twice", arg)
			}
			seen[arg] = true
			ids = append(ids, arg)
		default:
			return 0, nil, fmt.Errorf("unexpected download_sifac_stages argument %q: use [--workers N] [STAGE_ID ...]", arg)
		}
	}
	return workers, ids, nil
}
