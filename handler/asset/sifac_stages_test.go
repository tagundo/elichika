package asset

import (
	"bytes"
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
	"math/rand"
	"net"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path"
	"path/filepath"
	"strings"
	"sync"
	"sync/atomic"
	"syscall"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

// Every config mode the stage branch must ignore: caching on/off, self-host, each partial-file
// capability, native MV preview and a missing or invalid cdn_server.
var sifacTestModes = []string{"pc", "android", "selfhost", "static_file", "mapped_file", "has_range_api",
	"nativepreview", "invalid_cdn", "empty_cdn"}

type sifacTestServer struct {
	*httptest.Server
	requests atomic.Int32
	mu       sync.Mutex
	handler  http.HandlerFunc
}

func (s *sifacTestServer) set(handler http.HandlerFunc) {
	s.mu.Lock()
	s.handler = handler
	s.mu.Unlock()
}

func (s *sifacTestServer) count() int { return int(s.requests.Load()) }

func newSIFACTestServer(handler http.HandlerFunc) *sifacTestServer {
	server := &sifacTestServer{handler: handler}
	server.Server = httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		server.requests.Add(1)
		server.mu.Lock()
		current := server.handler
		server.mu.Unlock()
		current(w, r)
	}))
	return server
}

type sifacStageTestEnv struct {
	t                    *testing.T
	root                 string // the pack cache directory, cacheDir()
	archive, github, cdn *sifacTestServer
	stages               []assetdata.SIFACStage
	files                map[string][]byte // by file name (pack_name + ".bin")
	router               *gin.Engine
	release              chan struct{} // closed at cleanup: unblocks every waiting test handler
	allowedMu            sync.Mutex
	allowed              map[string]bool
}

func sifacTestStage(t *testing.T, id string, version int, size int) (assetdata.SIFACStage, []byte) {
	t.Helper()
	data := make([]byte, size)
	if _, err := rand.New(rand.NewSource(time.Now().UnixNano())).Read(data); err != nil {
		t.Fatal(err)
	}
	digest := sha256.Sum256(data)
	sum := hex.EncodeToString(digest[:])
	name := assetdata.SIFACStagePackName(id, version, sum)
	return assetdata.SIFACStage{ID: id, Source: "source_" + id, Version: version, Platform: "android",
		PackName: name, File: name + ".bin", Size: int64(size), SHA256: sum}, data
}

func newSIFACStageTestEnv(t *testing.T, mode string, count int) *sifacStageTestEnv {
	t.Helper()
	root := isolatedPackLookup(t)
	env := &sifacStageTestEnv{t: t, files: map[string][]byte{}, release: make(chan struct{}), allowed: map[string]bool{}}
	for index := 0; index < count; index++ {
		stage, data := sifacTestStage(t, fmt.Sprintf("st%03d", 11+2*index), 1, 40000+1000*index)
		env.stages = append(env.stages, stage)
		env.files[stage.File] = data
	}
	env.archive = newSIFACTestServer(env.serveFrom("/download/elichika-sifac-test/"))
	env.github = newSIFACTestServer(env.serveFrom("/tagundo/elichika/releases/download/sifac-stages/"))
	env.cdn = newSIFACTestServer(func(w http.ResponseWriter, r *http.Request) {
		t.Errorf("source CDN contacted: %s", r.URL)
		http.NotFound(w, r)
	})
	env.allow(env.archive.Server)
	env.allow(env.github.Server)

	cdn, cache, cacheDirValue, capability := env.cdn.URL+"/static", false, "", "nothing"
	previousPreview := config.NativePreview
	switch mode {
	case "pc":
	case "android":
		cache, cacheDirValue = true, *root
	case "selfhost":
		cdn = "elichika"
	case "static_file", "mapped_file", "has_range_api":
		capability = mode
	case "nativepreview":
		cache, cacheDirValue = true, *root
		config.NativePreview.Root = t.TempDir()
	case "invalid_cdn":
		cache, cacheDirValue, cdn = true, *root, "not a url"
	case "empty_cdn":
		cdn = ""
	default:
		t.Fatalf("unknown mode %s", mode)
	}
	config.Conf = &config.RuntimeConfig{CdnServer: &cdn, CdnCache: &cache, CdnCacheDir: &cacheDirValue, CdnPartialFileCapability: &capability}
	env.root = cacheDir()

	previousArchive, previousGitHub, previousAllowed := sifacArchiveDownloadBase, sifacGitHubDownloadBase, sifacStageURLRefusal
	previousLibrary, previousStall, previousBackoff, previousRateLimit := sifacStageLibrary, sifacStageStallTimeout, retryBackoff, sifacStageRateLimitWait
	previousResponse, previousProgress := sifacStageResponseTimeout, sifacStageMinProgress
	previousMode := gin.Mode()
	sifacArchiveDownloadBase = env.archive.URL + "/download/"
	sifacGitHubDownloadBase = env.github.URL + "/tagundo/elichika/releases/download/"
	sifacStageURLRefusal = func(u *url.URL) string {
		switch {
		case u == nil || u.Scheme != "http":
			return "scheme"
		case u.User != nil:
			return "userinfo"
		}
		env.allowedMu.Lock()
		defer env.allowedMu.Unlock()
		if !env.allowed[u.Host] {
			return "host"
		}
		return ""
	}
	sifacStageLibrary = assetdata.SIFACStageLibrary{Schema: 1, ArchiveItem: "elichika-sifac-test", GitHubReleaseTag: "sifac-stages", Stages: env.stages}
	sifacStageStallTimeout, retryBackoff, sifacStageRateLimitWait = 100*time.Millisecond, time.Millisecond, 50*time.Millisecond
	// Any byte restarts the 100 ms window unless a test sets a floor; responses get 5 s.
	sifacStageResponseTimeout, sifacStageMinProgress = 5*time.Second, 1
	// The once-per-process startup sweep counts as done; its own test resets it.
	sifacStageStartupSweep = sync.Once{}
	sifacStageStartupSweep.Do(func() {})
	gin.SetMode(gin.TestMode)
	env.router = gin.New()
	env.router.Use(gin.Recovery())
	env.router.GET("/static/*fileName", staticWhole)
	env.router.GET("/static_map/:fileName", staticMap)
	env.router.GET("/static_virtual/:fileName", staticVirtual)
	t.Cleanup(func() {
		close(env.release)
		waitForSIFACStageFills(t)
		env.archive.Close()
		env.github.Close()
		env.cdn.Close()
		sifacArchiveDownloadBase, sifacGitHubDownloadBase, sifacStageURLRefusal = previousArchive, previousGitHub, previousAllowed
		sifacStageLibrary, sifacStageStallTimeout, retryBackoff, sifacStageRateLimitWait = previousLibrary, previousStall, previousBackoff, previousRateLimit
		sifacStageResponseTimeout, sifacStageMinProgress = previousResponse, previousProgress
		config.NativePreview = previousPreview
		gin.SetMode(previousMode)
		sifacStageChecked.Range(func(key, _ any) bool { sifacStageChecked.Delete(key); return true })
	})
	return env
}

func waitForSIFACStageFills(t *testing.T) {
	deadline := time.Now().Add(5 * time.Second)
	for {
		sifacStageFillsMu.Lock()
		pending := len(sifacStageFills)
		sifacStageFillsMu.Unlock()
		if pending == 0 {
			return
		}
		if time.Now().After(deadline) {
			t.Errorf("%d stage fills still running", pending)
			return
		}
		time.Sleep(5 * time.Millisecond)
	}
}

func (env *sifacStageTestEnv) allow(server *httptest.Server) {
	address, _ := url.Parse(server.URL)
	env.allowedMu.Lock()
	env.allowed[address.Host] = true
	env.allowedMu.Unlock()
}

func (env *sifacStageTestEnv) serveFrom(prefix string) http.HandlerFunc {
	return func(w http.ResponseWriter, r *http.Request) {
		data, ok := env.files[strings.TrimPrefix(r.URL.Path, prefix)]
		if !strings.HasPrefix(r.URL.Path, prefix) || !ok {
			http.NotFound(w, r)
			return
		}
		http.ServeContent(w, r, "stage.bin", time.Time{}, bytes.NewReader(data))
	}
}

func (env *sifacStageTestEnv) data(stage assetdata.SIFACStage) []byte { return env.files[stage.File] }

func (env *sifacStageTestEnv) get(target string, header ...string) *httptest.ResponseRecorder {
	request := httptest.NewRequest("GET", "http://127.0.0.1:8080"+target, nil)
	for index := 0; index+1 < len(header); index += 2 {
		request.Header.Set(header[index], header[index+1])
	}
	recorder := httptest.NewRecorder()
	env.router.ServeHTTP(recorder, request)
	return recorder
}

func (env *sifacStageTestEnv) counts() [3]int {
	return [3]int{env.archive.count(), env.github.count(), env.cdn.count()}
}

func (env *sifacStageTestEnv) expectCounts(archive, github int) {
	env.t.Helper()
	if got := env.counts(); got != [3]int{archive, github, 0} {
		env.t.Fatalf("requests archive/github/cdn = %v, want [%d %d 0]", got, archive, github)
	}
}

// expectStored checks the canonical pack file and that no temp file is left behind.
func (env *sifacStageTestEnv) expectStored(stage assetdata.SIFACStage, stored bool) {
	env.t.Helper()
	data, err := os.ReadFile(packPath(stage.PackName))
	if stored && (err != nil || !bytes.Equal(data, env.data(stage))) {
		env.t.Fatalf("stored stage differs from the pinned bytes: %v", err)
	}
	if !stored && !os.IsNotExist(err) {
		env.t.Fatalf("a stage file was published: %v", err)
	}
	if temps, _ := filepath.Glob(filepath.Join(env.root, ".sifacstage-*")); len(temps) != 0 {
		env.t.Fatalf("temporary files remain: %v", temps)
	}
}

func sifacTestSelf() string { return "http://127.0.0.1:8080/static" }

// sifacCaseFoldAliases returns names that Linux casefold (Android 11+ shared storage on ext4/f2fs:
// full C+F case folding, default-ignorable code points dropped) stores as the same file as name.
// validAssetPath accepts every one of them.
func sifacCaseFoldAliases(name string) []string {
	rest := strings.TrimPrefix(name, "sifacstage_")
	return []string{
		"sifacﬆage_" + rest,   // LATIN SMALL LIGATURE ST folds to "st"
		"sifacﬅage_" + rest,   // LATIN SMALL LIGATURE LONG S T folds to "st"
		"sifacㅤstage_" + rest, // HANGUL FILLER (Lo, default ignorable)
		"ㅤ" + name,
		"ﾠ" + name,            // HALFWIDTH HANGUL FILLER
		"ᅟ" + name,            // HANGUL CHOSEONG FILLER
		"siᅠfacstage_" + rest, // HANGUL JUNGSEONG FILLER
	}
}

// sifacTestCatalogEntries mis-registers stage names in the loaded catalogs: one as a slice of a
// stock metapack, one as a metapack, and a stock pack as a slice of that stage-named metapack.
// The stage branches must still run first, and no route may hand the stage name to the CDN.
func sifacTestCatalogEntries(t *testing.T) (sliced, metapack, stockSlice string) {
	previousPack, previousMeta, previousLocale := assetdata.Pack, assetdata.Metapack, assetdata.NameToLocale
	t.Cleanup(func() {
		assetdata.Pack, assetdata.Metapack, assetdata.NameToLocale = previousPack, previousMeta, previousLocale
	})
	sliced = assetdata.SIFACStagePackName("st099", 1, strings.Repeat("1", 64))
	metapack = assetdata.SIFACStagePackName("st098", 1, strings.Repeat("2", 64))
	stockSlice = "stockslice"
	parent := &assetdata.MetapackType{MetapackName: "parentm", FileSize: 100}
	stageParent := &assetdata.MetapackType{MetapackName: metapack, FileSize: 100}
	parentName, stageParentName := parent.MetapackName, stageParent.MetapackName
	assetdata.Metapack = map[string]*assetdata.MetapackType{"parentm": parent, metapack: stageParent}
	assetdata.Pack = map[string]*assetdata.PackType{
		sliced:     {PackName: sliced, FileSize: 10, MetapackName: &parentName, Metapack: parent, MetapackOffset: 5},
		stockSlice: {PackName: stockSlice, FileSize: 10, MetapackName: &stageParentName, Metapack: stageParent, MetapackOffset: 5},
	}
	assetdata.NameToLocale = map[string]string{"parentm": "en", sliced: "en", metapack: "en", stockSlice: "en"}
	return sliced, metapack, stockSlice
}

func TestSIFACStagePackURLIsAlwaysElichika(t *testing.T) {
	for _, mode := range sifacTestModes {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 2)
			missing, onDisk := env.stages[0], env.stages[1]
			writePack(t, packPath(onDisk.PackName), string(env.data(onDisk)))
			superseded := assetdata.SIFACStagePackName(missing.ID, 7, strings.Repeat("0", 64))
			sliced, metapack, stockSlice := sifacTestCatalogEntries(t)
			names := []string{missing.PackName, onDisk.PackName, superseded, strings.ToUpper(missing.PackName[:11]) + missing.PackName[11:], sliced, metapack, stockSlice}
			names = append(names, sifacCaseFoldAliases(missing.PackName)...)
			for _, name := range names {
				got, err := packDownloadURL(name, sifacTestSelf(), nil)
				if strings.HasPrefix(got, env.cdn.URL) {
					t.Errorf("%s: sent to the CDN: %q", name, got)
				}
				if name == stockSlice {
					// A stock pack sliced out of a stage-named metapack breaks the whole-file contract:
					// refused, never <cdn>_api?file=<stage> (has_range_api) or a CDN redirect.
					if !errors.Is(err, errSIFACStageSlice) || got != "" {
						t.Errorf("%s: URL %q, %v", name, got, err)
					}
				} else if err != nil || got != sifacTestSelf()+"/"+escapedAssetPath(name) {
					t.Errorf("%s: URL %q, %v", name, got, err)
				}
			}
			// A malformed name is still refused before the namespace branch.
			if _, err := packDownloadURL("sifacstage_../x", sifacTestSelf(), nil); err == nil {
				t.Error("a path in the reserved namespace was accepted")
			}
			env.expectCounts(0, 0)
		})
	}
}

func TestSIFACStageServedFromArchiveAndCached(t *testing.T) {
	for _, mode := range sifacTestModes {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 1)
			stage := env.stages[0]
			response := env.get("/static/" + stage.PackName)
			if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
				t.Fatalf("status %d, %d bytes", response.Code, response.Body.Len())
			}
			env.expectStored(stage, true)
			env.expectCounts(1, 0)
			if again := env.get("/static/" + stage.PackName); again.Code != http.StatusOK || !bytes.Equal(again.Body.Bytes(), env.data(stage)) {
				t.Fatalf("second request: status %d", again.Code)
			}
			partial := env.get("/static/"+stage.PackName, "Range", "bytes=0-9")
			if partial.Code != http.StatusPartialContent || !bytes.Equal(partial.Body.Bytes(), env.data(stage)[:10]) {
				t.Fatalf("range request: status %d, %q", partial.Code, partial.Body.Bytes())
			}
			env.expectCounts(1, 0)
		})
	}
}

func TestSIFACStageFallsBackToGitHub(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 2)
	env.archive.set(http.NotFound)
	if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(env.stages[0])) {
		t.Fatalf("archive 404: status %d", response.Code)
	}
	env.expectCounts(1, 1)
	env.archive.set(func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusServiceUnavailable) })
	if response := env.get("/static/" + env.stages[1].PackName); response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(env.stages[1])) {
		t.Fatalf("archive 503: status %d", response.Code)
	}
	env.expectCounts(1+4, 2)
	env.expectStored(env.stages[1], true)
}

func TestSIFACStageRateLimitWaitsOnceThenRetriesSameSource(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	serve := env.serveFrom("/download/elichika-sifac-test/")
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		if env.archive.count() == 1 {
			w.Header().Set("Retry-After", "1")
			w.WriteHeader(http.StatusTooManyRequests)
			return
		}
		serve(w, r)
	})
	started := time.Now()
	if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusOK {
		t.Fatalf("status %d", response.Code)
	}
	if elapsed := time.Since(started); elapsed < sifacStageRateLimitWait || elapsed > 5*time.Second {
		t.Fatalf("Retry-After wait was not capped by the limit: %v", elapsed)
	}
	env.expectCounts(2, 0)
}

func TestSIFACStageRejectsHashMismatchAndUsesFallback(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	wrong := bytes.Repeat([]byte{0x5a}, int(stage.Size))
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		http.ServeContent(w, r, "stage.bin", time.Time{}, bytes.NewReader(wrong))
	})
	response := env.get("/static/" + stage.PackName)
	if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(1, 1)
	env.expectStored(stage, true)
}

func TestSIFACStageRejectsSizeOverrunAndShortBody(t *testing.T) {
	declaredOverrun := func(data []byte) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			body := append(append([]byte{}, data...), 'x')
			w.Header().Set("Content-Length", fmt.Sprint(len(body)))
			w.Write(body)
		}
	}
	chunked := func(data []byte, delta int) http.HandlerFunc {
		return func(w http.ResponseWriter, r *http.Request) {
			body := append([]byte{}, data...)
			if delta > 0 {
				body = append(body, bytes.Repeat([]byte{'x'}, delta)...)
			} else {
				body = body[:len(body)+delta]
			}
			w.Write(body[:100])
			w.(http.Flusher).Flush() // no Content-Length: chunked encoding
			w.Write(body[100:])
		}
	}
	cases := map[string]func([]byte) http.HandlerFunc{
		"content_length_overrun": declaredOverrun,
		"chunked_overrun":        func(data []byte) http.HandlerFunc { return chunked(data, 1) },
		"chunked_short":          func(data []byte) http.HandlerFunc { return chunked(data, -1) },
	}
	for name, bad := range cases {
		t.Run(name, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, "android", 1)
			stage := env.stages[0]
			env.archive.set(bad(env.data(stage)))
			response := env.get("/static/" + stage.PackName)
			if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
				t.Fatalf("status %d", response.Code)
			}
			env.expectCounts(1, 1)
			env.expectStored(stage, true)
		})
	}
	t.Run("both_overrun", func(t *testing.T) {
		env := newSIFACStageTestEnv(t, "android", 1)
		stage := env.stages[0]
		env.archive.set(declaredOverrun(env.data(stage)))
		env.github.set(chunked(env.data(stage), 1))
		if response := env.get("/static/" + stage.PackName); response.Code != http.StatusBadGateway {
			t.Fatalf("status %d", response.Code)
		}
		env.expectCounts(1, 1)
		env.expectStored(stage, false)
	})
}

func TestSIFACStageSourceFailureReasons(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	sifacStageResponseTimeout = 300 * time.Millisecond
	stage := env.stages[0]
	data := env.data(stage)
	disallowed := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {}))
	defer disallowed.Close()
	address, _ := url.Parse(disallowed.URL)
	for want, handler := range map[string]http.HandlerFunc{
		"HTTP 404": http.NotFound,
		"HTTP 503": func(w http.ResponseWriter, r *http.Request) { w.WriteHeader(http.StatusServiceUnavailable) },
		fmt.Sprintf("size %d, pinned %d", stage.Size+1, stage.Size): func(w http.ResponseWriter, r *http.Request) {
			w.Header().Set("Content-Length", fmt.Sprint(stage.Size+1))
			w.(http.Flusher).Flush()
			<-r.Context().Done() // never sends a body: the header alone is refused
		},
		"body exceeds the pinned size": func(w http.ResponseWriter, r *http.Request) {
			w.Write(data[:10])
			w.(http.Flusher).Flush()
			w.Write(append(append([]byte{}, data[10:]...), 'x'))
		},
		fmt.Sprintf("short body: %d of %d bytes", stage.Size-1, stage.Size): func(w http.ResponseWriter, r *http.Request) {
			w.Write(data[:10])
			w.(http.Flusher).Flush()
			w.Write(data[10 : stage.Size-1])
		},
		"sha256 mismatch": func(w http.ResponseWriter, r *http.Request) { w.Write(make([]byte, stage.Size)) },
		"under 1 bytes in 0.1s": func(w http.ResponseWriter, r *http.Request) {
			w.Write(data[:10])
			w.(http.Flusher).Flush()
			<-r.Context().Done()
		},
		"no response within 0.3s": func(w http.ResponseWriter, r *http.Request) {
			<-r.Context().Done() // never sends the response headers
		},
		fmt.Sprintf("stage source redirected to a disallowed host %q", address.Hostname()): func(w http.ResponseWriter, r *http.Request) {
			http.Redirect(w, r, disallowed.URL+"/x?sig=SECRET", http.StatusFound)
		},
	} {
		env.archive.set(handler)
		tmp, err := os.CreateTemp(t.TempDir(), "stage")
		if err != nil {
			t.Fatal(err)
		}
		source := sifacStageSources(sifacStageLibrary, stage)[0]
		if err := fetchSIFACStageFrom(context.Background(), source, stage, tmp, nil); err == nil || err.Error() != want {
			t.Errorf("reason %q, want %q", err, want)
		}
		tmp.Close()
	}
	if env.cdn.count() != 0 || env.github.count() != 0 {
		t.Fatal("a single-source fetch contacted another host")
	}
}

func TestSIFACStageAllSourcesFailIsCleanAndNeverCDN(t *testing.T) {
	for _, mode := range sifacTestModes {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 1)
			stage := env.stages[0]
			env.archive.set(http.NotFound)
			env.github.set(http.NotFound)
			response := env.get("/static/" + stage.PackName)
			if response.Code != http.StatusBadGateway {
				t.Fatalf("status %d", response.Code)
			}
			if location := response.Header().Get("Location"); location != "" {
				t.Fatalf("redirected to %s", location)
			}
			env.expectCounts(1, 1)
			env.expectStored(stage, false)
		})
	}
}

func TestSIFACStageStalledSourceFallsBack(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", fmt.Sprint(stage.Size))
		w.Write(env.data(stage)[:stage.Size/2])
		w.(http.Flusher).Flush()
		select {
		case <-r.Context().Done():
		case <-env.release:
		}
	})
	started := time.Now()
	response := env.get("/static/" + stage.PackName)
	if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("status %d", response.Code)
	}
	if elapsed := time.Since(started); elapsed > 5*time.Second {
		t.Fatalf("stall detection took %v", elapsed)
	}
	env.expectCounts(1, 1)
	env.expectStored(stage, true)
}

// A slow source that keeps the floor completes, however long the whole body takes: there is no
// total deadline per source or per fill. Here the body takes about 8 stall windows and longer
// than the response deadline.
func TestSIFACStageSlowButSteadySourceCompletes(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	sifacStageResponseTimeout, sifacStageMinProgress = 200*time.Millisecond, 1000
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", fmt.Sprint(stage.Size))
		for offset := int64(0); offset < stage.Size; offset += 2000 {
			w.Write(env.data(stage)[offset:min(offset+2000, stage.Size)])
			w.(http.Flusher).Flush()
			select {
			case <-r.Context().Done():
				return
			case <-time.After(40 * time.Millisecond):
			}
		}
	})
	started := time.Now()
	response := env.get("/static/" + stage.PackName)
	if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("status %d", response.Code)
	}
	if elapsed := time.Since(started); elapsed < 600*time.Millisecond {
		t.Fatalf("the slow body took only %v; the test does not exercise a long transfer", elapsed)
	}
	env.expectCounts(1, 0)
	env.expectStored(stage, true)
}

// A source that never pauses for a whole window but stays under the floor is given up.
func TestSIFACStageTrickleSourceFallsBack(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	sifacStageMinProgress = 1000
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", fmt.Sprint(stage.Size))
		for offset := int64(0); offset < stage.Size; offset += 10 {
			w.Write(env.data(stage)[offset:min(offset+10, stage.Size)])
			w.(http.Flusher).Flush()
			select {
			case <-r.Context().Done():
				return
			case <-env.release:
				return
			case <-time.After(20 * time.Millisecond):
			}
		}
	})
	started := time.Now()
	response := env.get("/static/" + stage.PackName)
	if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("status %d", response.Code)
	}
	if elapsed := time.Since(started); elapsed > 5*time.Second {
		t.Fatalf("the floor took %v", elapsed)
	}
	env.expectCounts(1, 1)
	env.expectStored(stage, true)
}

func TestSIFACStageRedirectsStayOnAllowlistWithoutLeakingSignedURLs(t *testing.T) {
	var logs bytes.Buffer
	log.SetOutput(&logs)
	t.Cleanup(func() { log.SetOutput(os.Stderr) })
	env := newSIFACStageTestEnv(t, "android", 3)
	mirror := newSIFACTestServer(env.serveFrom("/mirror/"))
	defer mirror.Close()
	env.allow(mirror.Server)
	var outsider atomic.Int32
	disallowed := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) { outsider.Add(1) }))
	defer disallowed.Close()

	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, mirror.URL+"/mirror/"+path.Base(r.URL.Path)+"?sig=SECRET-ALLOWED", http.StatusFound)
	})
	if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(env.stages[0])) {
		t.Fatalf("allowed redirect: status %d", response.Code)
	}
	if mirror.count() != 1 {
		t.Fatalf("allowed mirror requests %d", mirror.count())
	}
	env.expectCounts(1, 0)

	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		http.Redirect(w, r, disallowed.URL+"/elsewhere?sig=SECRET-REFUSED", http.StatusFound)
	})
	stage := env.stages[1]
	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Second)
	defer cancel()
	sifacStageLibrary.GitHubReleaseTag = ""
	err := fetchSIFACStage(ctx, stage, packPath(stage.PackName), nil)
	if err == nil || !strings.Contains(err.Error(), "stage source redirected to a disallowed host") {
		t.Fatalf("refused redirect error: %v", err)
	}
	// A refused redirect is final for that source: no retries.
	env.expectCounts(2, 0)
	sifacStageLibrary.GitHubReleaseTag = "sifac-stages"
	if response := env.get("/static/" + stage.PackName); response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("refused redirect fallback: status %d", response.Code)
	}
	env.expectCounts(3, 1)
	if outsider.Load() != 0 {
		t.Fatal("a disallowed redirect target was contacted")
	}

	// A Location that net/url cannot parse fails inside net/http before CheckRedirect, with the
	// whole Location (signed query included) in its error. It is final for that source (one
	// request) and is reported without the URL, in the fill error and in the fill's log line.
	unparseable := env.stages[2]
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Location", env.archive.URL+"/bad%zzpath?sig=SECRET-UNPARSEABLE")
		w.WriteHeader(http.StatusFound)
	})
	env.github.set(http.NotFound)
	invalid := fetchSIFACStage(ctx, unparseable, packPath(unparseable.PackName), nil)
	if invalid == nil || invalid.Error() != "every stage source failed (archive.org: invalid redirect; github: HTTP 404)" {
		t.Fatalf("unparseable redirect error: %v", invalid)
	}
	env.expectCounts(4, 2)
	if response := env.get("/static/" + unparseable.PackName); response.Code != http.StatusBadGateway {
		t.Fatalf("unparseable redirect: status %d", response.Code)
	}
	env.expectCounts(5, 3)
	env.expectStored(unparseable, false)
	if !strings.Contains(logs.String(), "archive.org: invalid redirect") {
		t.Fatalf("the fill did not log the reason:\n%s", logs.String())
	}
	for _, text := range []string{err.Error(), invalid.Error(), logs.String()} {
		if strings.Contains(text, "SECRET") || strings.Contains(text, "?sig") {
			t.Fatalf("signed redirect URL leaked: %v\n%v\n%s", err, invalid, logs.String())
		}
	}
}

// Transfer errors are reduced to fixed reasons: url.Error.Err can quote a URL, such as the whole
// Location of a redirect that does not parse. Only the stage code's own redirect refusal, which
// names a scheme, port or host and nothing else, keeps its text.
func TestSIFACStageReasonQuotesNoURL(t *testing.T) {
	const signed = "https://ia800.us.archive.org/0/items/x/y.bin?sig=SECRET"
	request := func(err error) error { return &url.Error{Op: "Get", URL: signed, Err: err} }
	refused := noRetryError{errors.New(`stage source redirected to a disallowed host "evil.example"`)}
	for want, err := range map[string]error{
		"HTTP 503":         &retryStatusError{503, signed},
		refused.Error():    request(refused),
		"invalid redirect": request(fmt.Errorf("failed to parse Location header %q: invalid URL escape \"%%zz\"", signed)),
		"timeout":          request(&net.OpError{Op: "dial", Net: "tcp", Err: os.NewSyscallError("connect", syscall.ETIMEDOUT)}),
		"connection refused": request(&net.OpError{Op: "dial", Net: "tcp",
			Err: os.NewSyscallError("connect", syscall.ECONNREFUSED)}),
		"connection reset":  request(&net.OpError{Op: "read", Net: "tcp", Err: os.NewSyscallError("read", syscall.ECONNRESET)}),
		"connection closed": request(io.EOF),
		"DNS lookup failed": request(&net.DNSError{Err: "no such host", Name: "ia800.us.archive.org", IsNotFound: true}),
		"TLS error":         request(&tls.CertificateVerificationError{Err: errors.New("x509: certificate signed by unknown authority")}),
		"connection failed": request(errors.New("a future net/http error that quotes " + signed)),
	} {
		got := sifacStageReason(err)
		if got.Error() != want || strings.Contains(got.Error(), "SECRET") {
			t.Errorf("reason %q, want %q", got, want)
		}
	}
	// The caller tells cancellation apart with errors.Is, so a context error stays itself.
	if got := sifacStageReason(request(context.Canceled)); !errors.Is(got, context.Canceled) {
		t.Errorf("cancelled: %v", got)
	}
	// The same through the stage client: a port that refuses connections.
	listener, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	closed := listener.Addr().String()
	listener.Close()
	if _, err := sifacStageClient().Get("http://" + closed + "/x?sig=SECRET"); sifacStageReason(err).Error() != "connection refused" {
		t.Errorf("closed port: %v", sifacStageReason(err))
	}
}

func TestDefaultSIFACStageURLRefusal(t *testing.T) {
	for address, want := range map[string]string{
		"https://archive.org/download/x/y.bin":                         "",
		"https://ia800.us.archive.org/0/items/x/y.bin":                 "",
		"https://ARCHIVE.ORG:443/download/x":                           "",
		"https://github.com/tagundo/elichika/releases/download/t/x":    "",
		"https://objects.githubusercontent.com/x?sig=1":                "",
		"https://release-assets.githubusercontent.com/x?sig=1":         "",
		"http://archive.org/download/x":                                "scheme",
		"https://archive.org:8443/download/x":                          "port",
		"https://u@archive.org/download/x":                             "userinfo",
		"https://evilarchive.org/x":                                    "host",
		"https://archive.org.evil.com/x":                               "host",
		"https://raw.githubusercontent.com/x":                          "host",
		"https://llsifas.imsofucking.gay/static/x":                     "host",
		"https://github.com.evil.com/x":                                "host",
		"ftp://archive.org/x":                                          "scheme",
		"https:archive.org/x":                                          "host",
		"https://127.0.0.1/x":                                          "host",
		"https://example.org/redirect?to=https://archive.org/download": "host",
		// strings.ToLower maps U+0130 to ASCII i, but net/http dials the IDNA form of the host
		// (xn--archive-bie.org), which is not on the allowlist.
		"https://arch%C4%B0ve.org/x":                   "host",
		"https://g%C4%B0thub.com/x":                    "host",
		"https://objects.g%C4%B0thubusercontent.com/x": "host",
		"https://x.arch%C4%B0ve.org/x":                 "host",
		"https://Karchive.org/x":                       "host",
	} {
		parsed, err := url.Parse(address)
		if err != nil {
			t.Fatal(err)
		}
		if got := defaultSIFACStageURLRefusal(parsed); got != want {
			t.Errorf("%s: refused part %q, want %q", address, got, want)
		}
	}
	if defaultSIFACStageURLRefusal(nil) == "" {
		t.Error("nil URL allowed")
	}
}

// A refused redirect names the part that failed, on an allowed host too, and never quotes the URL,
// its path, its query or its userinfo.
func TestSIFACStageRedirectRefusalNamesThePart(t *testing.T) {
	previous := sifacStageURLRefusal
	t.Cleanup(func() { sifacStageURLRefusal = previous })
	sifacStageURLRefusal = defaultSIFACStageURLRefusal
	client := sifacStageClient()
	for address, want := range map[string]string{
		"http://ia800.us.archive.org/0/items/x/SECRET-PATH.bin?sig=SECRET":       `disallowed scheme "http"`,
		"https://user:SECRET@ia800.us.archive.org/0/items/x/y.bin?sig=SECRET":    "disallowed userinfo",
		"https://ia800.us.archive.org:8443/0/items/x/SECRET-PATH.bin?sig=SECRET": `disallowed port "8443"`,
		"https://evil.example/SECRET-PATH.bin?sig=SECRET":                        `disallowed host "evil.example"`,
		// An opaque or hostless https URL has no host to name.
		"https:archive.org/SECRET-PATH.bin?sig=SECRET": "disallowed URL without a host",
		"https:///SECRET-PATH.bin?sig=SECRET":          "disallowed URL without a host",
	} {
		request, err := http.NewRequest("GET", address, nil)
		if err != nil {
			t.Fatal(err)
		}
		err = client.CheckRedirect(request, nil)
		if !errors.As(err, new(noRetryError)) || err.Error() != "stage source redirected to a "+want {
			t.Errorf("%s: %v", address, err)
		}
		if reason := sifacStageReason(&url.Error{Op: "Get", URL: address, Err: err}); reason.Error() != err.Error() ||
			strings.Contains(reason.Error(), "SECRET") || strings.Contains(reason.Error(), "sig") {
			t.Errorf("%s: reason %v", address, reason)
		}
	}
	request, _ := http.NewRequest("GET", "https://ia800.us.archive.org/0/items/x/y.bin?sig=1", nil)
	if err := client.CheckRedirect(request, nil); err != nil {
		t.Errorf("allowed redirect refused: %v", err)
	}
}

// The shipped allowlist on a real redirect chain: archive.org redirects to "archİve.org", which
// net/http would dial as xn--archive-bie.org. The redirect is refused before any connection.
func TestSIFACStageRedirectToUnicodeHostIsRefused(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	var mu sync.Mutex
	var dialed []string
	server := httptest.NewTLSServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.Host == "archive.org" {
			http.Redirect(w, r, "https://arch%C4%B0ve.org/download/elichika-sifac-test/"+stage.File, http.StatusFound)
			return
		}
		w.Write(env.data(stage))
	}))
	defer server.Close()
	previousClient := httpClient
	t.Cleanup(func() { httpClient = previousClient })
	// Every connection goes to the local TLS server; the dialed names are recorded.
	httpClient = &http.Client{Transport: &http.Transport{
		TLSClientConfig: &tls.Config{InsecureSkipVerify: true},
		DialContext: func(ctx context.Context, network, address string) (net.Conn, error) {
			mu.Lock()
			dialed = append(dialed, address)
			mu.Unlock()
			return (&net.Dialer{Timeout: 5 * time.Second}).DialContext(ctx, network, server.Listener.Addr().String())
		},
	}}
	// The shipped allowlist and archive.org base; the test env restores both.
	sifacStageURLRefusal, sifacArchiveDownloadBase = defaultSIFACStageURLRefusal, "https://archive.org/download/"
	sifacStageLibrary.GitHubReleaseTag = ""
	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Second)
	defer cancel()
	err := fetchSIFACStage(ctx, stage, packPath(stage.PackName), nil)
	if err == nil || !strings.Contains(err.Error(), "stage source redirected to a disallowed host") {
		t.Fatalf("fetch error %v", err)
	}
	mu.Lock()
	defer mu.Unlock()
	if fmt.Sprint(dialed) != "[archive.org:443]" {
		t.Fatalf("dialed %q", dialed)
	}
	env.expectStored(stage, false)
}

func TestSIFACStageSourceURLs(t *testing.T) {
	stage := assetdata.SIFACStage{ID: "st011", File: "sifacstage_st011_v1_0123456789abcdef.bin"}
	library := assetdata.SIFACStageLibrary{ArchiveItem: "elichika-sifac-stages", GitHubReleaseTag: "sifac-stages"}
	sources := sifacStageSources(library, stage)
	want := []sifacStageSource{
		{"archive.org", "https://archive.org/download/elichika-sifac-stages/sifacstage_st011_v1_0123456789abcdef.bin"},
		{"github", "https://github.com/tagundo/elichika/releases/download/sifac-stages/sifacstage_st011_v1_0123456789abcdef.bin"},
	}
	if fmt.Sprint(sources) != fmt.Sprint(want) {
		t.Fatalf("sources %v", sources)
	}
	for _, source := range sources {
		parsed, _ := url.Parse(source.url)
		if defaultSIFACStageURLRefusal(parsed) != "" {
			t.Fatalf("production source not on the allowlist: %s", source.url)
		}
	}
	library.GitHubReleaseTag = ""
	if sources := sifacStageSources(library, stage); len(sources) != 1 || sources[0].name != "archive.org" {
		t.Fatalf("archive only: %v", sources)
	}
	library.ArchiveItem, library.GitHubReleaseTag = "", "sifac-stages"
	if sources := sifacStageSources(library, stage); len(sources) != 1 || sources[0].name != "github" {
		t.Fatalf("github only: %v", sources)
	}
}

func TestSIFACStageSingleFlight(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	serve := env.serveFrom("/download/elichika-sifac-test/")
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(200 * time.Millisecond)
		serve(w, r)
	})
	var group sync.WaitGroup
	results := make([]*httptest.ResponseRecorder, 8)
	for index := range results {
		group.Add(1)
		go func(index int) {
			defer group.Done()
			results[index] = env.get("/static/" + stage.PackName)
		}(index)
	}
	group.Wait()
	for index, response := range results {
		if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
			t.Fatalf("request %d: status %d", index, response.Code)
		}
	}
	env.expectCounts(1, 0)
}

func TestSIFACStageClientCancellationLeavesFillRunning(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	serve := env.serveFrom("/download/elichika-sifac-test/")
	entered, proceed := make(chan struct{}), make(chan struct{})
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		close(entered)
		select {
		case <-proceed:
		case <-env.release:
			return
		}
		serve(w, r)
	})
	ctx, cancel := context.WithCancel(context.Background())
	request := httptest.NewRequest("GET", "http://127.0.0.1:8080/static/"+stage.PackName, nil).WithContext(ctx)
	recorder := httptest.NewRecorder()
	returned := make(chan struct{})
	go func() { env.router.ServeHTTP(recorder, request); close(returned) }()
	<-entered
	cancel()
	select {
	case <-returned:
	case <-time.After(2 * time.Second):
		t.Fatal("the handler kept waiting after its client left")
	}
	close(proceed)
	waitForSIFACStageFills(t)
	env.expectStored(stage, true)
	if response := env.get("/static/" + stage.PackName); response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("later request: status %d", response.Code)
	}
	env.expectCounts(1, 0)
	// A caller whose client already left still gets a stage that is verified on disk.
	if _, err := ensureSIFACStage(ctx, stage); err != nil {
		t.Fatalf("verified stage with a cancelled caller: %v", err)
	}
}

func TestSIFACStageCorruptFileOfTheRightSizeIsReplaced(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 2)
	flat, bucketed := env.stages[0], env.stages[1]
	corrupt := func(stage assetdata.SIFACStage) string { return string(bytes.Repeat([]byte{1}, int(stage.Size))) }
	writePack(t, packPath(flat.PackName), corrupt(flat))
	writePack(t, filepath.Join(env.root, "pac0", bucketed.PackName), corrupt(bucketed))
	for _, stage := range []assetdata.SIFACStage{flat, bucketed} {
		response := env.get("/static/" + stage.PackName)
		if response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
			t.Fatalf("%s: status %d, corrupt bytes served=%v", stage.ID, response.Code, response.Body.String() == corrupt(stage))
		}
		env.expectStored(stage, true)
	}
	env.expectCounts(2, 0)
	// A verified file is not hashed or fetched again.
	if response := env.get("/static/" + flat.PackName); response.Code != http.StatusOK {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(2, 0)
}

func TestSIFACStageUnwritableFolderFailsBeforeNetwork(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	blocker := filepath.Join(t.TempDir(), "file")
	writePack(t, blocker, "not a directory")
	dir := filepath.Join(blocker, "packs")
	config.Conf.CdnCacheDir = &dir
	if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusBadGateway {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(0, 0)
}

// fullDiskWriter accepts room bytes, then fails like a write to a full disk.
type fullDiskWriter struct {
	file *os.File
	room int
}

func (w *fullDiskWriter) Write(p []byte) (int, error) {
	if len(p) <= w.room {
		w.room -= len(p)
		return w.file.Write(p)
	}
	n, _ := w.file.Write(p[:w.room])
	w.room = 0
	return n, &os.PathError{Op: "write", Path: w.file.Name(), Err: syscall.ENOSPC}
}

// A failure to write the pack folder (a full disk) ends the fill at once: another source cannot
// fix it, and trying one would download the stage again only to fail the same way.
func TestSIFACStageLocalWriteErrorDoesNotTryTheNextSource(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	previous := sifacStageTempWriter
	t.Cleanup(func() { sifacStageTempWriter = previous })
	sifacStageTempWriter = func(tmp *os.File) io.Writer { return &fullDiskWriter{file: tmp, room: 1000} }
	if response := env.get("/static/" + env.stages[0].PackName); response.Code != http.StatusBadGateway {
		t.Fatalf("status %d", response.Code)
	}
	env.expectCounts(1, 0)
	env.expectStored(stage, false)
	err := fetchSIFACStage(context.Background(), stage, packPath(stage.PackName), nil)
	if !errors.Is(err, syscall.ENOSPC) || !strings.Contains(err.Error(), "no space left on device") {
		t.Fatalf("fill error %v", err)
	}
	env.expectCounts(2, 0)
	env.expectStored(stage, false)
}

func TestSIFACStageNamespaceNeverReachesNetwork(t *testing.T) {
	for _, mode := range []string{"pc", "android", "selfhost"} {
		t.Run(mode, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, mode, 1)
			unlisted := assetdata.SIFACStagePackName("st013", 1, strings.Repeat("3", 64))
			writePack(t, packPath(unlisted), "older version kept on disk")
			if response := env.get("/static/" + unlisted); response.Code != http.StatusOK || response.Body.String() != "older version kept on disk" {
				t.Fatalf("unlisted on disk: status %d", response.Code)
			}
			names := []string{"sifacstage_st013_v9_" + strings.Repeat("4", 16), "SIFACSTAGE_missing", "ſifacstage_missing"}
			// Aliases of the listed stage are unknown names in the reserved namespace: disk only.
			for _, name := range append(names, sifacCaseFoldAliases(env.stages[0].PackName)...) {
				if response := env.get("/static/" + url.PathEscape(name)); response.Code != http.StatusNotFound {
					t.Fatalf("%s: status %d", name, response.Code)
				}
				if _, err := os.Stat(packPath(name)); !os.IsNotExist(err) {
					t.Fatalf("%s: a file was stored under the alias: %v", name, err)
				}
			}
			env.expectCounts(0, 0)
		})
	}
}

func TestSourceCDNURLRefusesSIFACStageNames(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	names := []string{stage.PackName, "x/" + stage.PackName, "SifacStage_x", "ſifacstage_x", "nested/dir/SIFACSTAGE_y"}
	for _, name := range append(names, sifacCaseFoldAliases(stage.PackName)...) {
		if _, err := sourceCDNURL(*config.Conf.CdnServer, name, nil); !errors.Is(err, errSIFACStageNotFromCDN) {
			t.Errorf("%s: %v", name, err)
		}
	}
	for _, name := range []string{"abc", "x/abc", "redirect-check", "source-check", "sifac_stage_x"} {
		if _, err := sourceCDNURL(*config.Conf.CdnServer, name, nil); err != nil {
			t.Errorf("%s refused: %v", name, err)
		}
	}
	if err := downloadPack(stage.PackName, packPath(stage.PackName), nil); !errors.Is(err, errSIFACStageNotFromCDN) {
		t.Fatalf("downloadPack: %v", err)
	}
	var progress int64
	if err := downloadSelectedPack(context.Background(), *config.Conf.CdnServer, stage.PackName, &progress); !errors.Is(err, errSIFACStageNotFromCDN) {
		t.Fatalf("downloadSelectedPack: %v", err)
	}
	ensureLocalFile(stage.PackName, nil)
	env.expectCounts(0, 0)
	env.expectStored(stage, false)
}

func TestCDNBulkAndArchivePlanSkipSIFACStages(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	if plan := planArchiveRequirement(map[string]struct{}{stage.PackName: {}, "abc": {}}); fmt.Sprint(plan.Names) != "[abc]" {
		t.Fatalf("archive plan %v", plan.Names)
	}
	var paths []string
	var mu sync.Mutex
	env.cdn.set(func(w http.ResponseWriter, r *http.Request) {
		mu.Lock()
		paths = append(paths, r.URL.Path)
		mu.Unlock()
		io.WriteString(w, "pack bytes")
	})
	err := downloadMissingFilesWithTimeout(context.Background(), 2, map[string]struct{}{stage.PackName: {}, "mvstudio_261b76ff9895fe59_db9b6ab70c88_i": {}, "abc": {}}, nil, time.Minute)
	if err != nil || fmt.Sprint(paths) != "[/static/abc]" {
		t.Fatalf("CDN bulk requested %v: %v", paths, err)
	}
	if env.archive.count() != 0 || env.github.count() != 0 {
		t.Fatal("the CDN bulk download fetched a stage")
	}
	env.expectStored(stage, false)
}

func TestSIFACStageMapAndVirtualRoutesRefuse(t *testing.T) {
	env := newSIFACStageTestEnv(t, "pc", 1)
	stage := env.stages[0]
	sliced, metapack, stockSlice := sifacTestCatalogEntries(t)
	for _, name := range []string{stage.PackName, sliced, metapack, stockSlice, "SIFACSTAGE_x"} {
		for _, route := range []string{"/static_map/", "/static_virtual/"} {
			if response := env.get(route + name); response.Code != http.StatusBadRequest {
				t.Errorf("%s%s: status %d", route, name, response.Code)
			}
		}
	}
	env.expectCounts(0, 0)
}

func TestDownloadSIFACStagesReusesRepairsAndDownloads(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 3)
	reused, repaired, missing := env.stages[0], env.stages[1], env.stages[2]
	writePack(t, packPath(reused.PackName), string(env.data(reused)))
	writePack(t, packPath(repaired.PackName), string(bytes.Repeat([]byte{7}, int(repaired.Size))))
	// Files this run must keep: a superseded version, other packs, a recent temp file.
	superseded := assetdata.SIFACStagePackName(reused.ID, 0, strings.Repeat("5", 64))
	kept := []string{superseded, "mvstudio_0123456789abcdef_0123456789ab", "abc", ".sifacstage-recent.tmp"}
	for _, name := range kept {
		writePack(t, filepath.Join(env.root, name), "keep")
	}
	abandoned := filepath.Join(env.root, ".sifacstage-abandoned.tmp")
	writePack(t, abandoned, "abandoned")
	old := time.Now().Add(-48 * time.Hour)
	if err := os.Chtimes(abandoned, old, old); err != nil {
		t.Fatal(err)
	}
	var events []DownloadProgress
	if err := DownloadSIFACStagesContext(context.Background(), 0, nil, func(p DownloadProgress) { events = append(events, p) }); err != nil {
		t.Fatal(err)
	}
	for _, stage := range env.stages {
		data, err := os.ReadFile(packPath(stage.PackName))
		if err != nil || !bytes.Equal(data, env.data(stage)) {
			t.Fatalf("%s not verified on disk: %v", stage.ID, err)
		}
	}
	env.expectCounts(2, 0)
	last := events[len(events)-1]
	if events[0].Stage != "preparing" || last.Stage != "finished" || last.TotalFiles != 2 || last.CompletedFiles != 2 ||
		last.TotalBytes != repaired.Size+missing.Size || last.CompletedBytes != repaired.Size+missing.Size {
		t.Fatalf("progress %+v", events)
	}
	for _, name := range kept {
		if _, err := os.Stat(filepath.Join(env.root, name)); err != nil {
			t.Fatalf("%s was removed: %v", name, err)
		}
	}
	if _, err := os.Stat(abandoned); !os.IsNotExist(err) {
		t.Fatal("an abandoned temp file was kept")
	}
	// Rerunning verifies everything and downloads nothing.
	if err := DownloadSIFACStages(4, []string{missing.ID}); err != nil {
		t.Fatal(err)
	}
	env.expectCounts(2, 0)
}

func TestDownloadSIFACStagesReportsFailure(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 2)
	broken, good := env.stages[0], env.stages[1]
	for _, server := range []*sifacTestServer{env.archive, env.github} {
		serve := server.handler
		server.set(func(w http.ResponseWriter, r *http.Request) {
			if strings.HasSuffix(r.URL.Path, broken.File) {
				http.NotFound(w, r)
				return
			}
			serve(w, r)
		})
	}
	abandoned := filepath.Join(env.root, ".sifacstage-abandoned.tmp")
	writePack(t, abandoned, "abandoned")
	old := time.Now().Add(-48 * time.Hour)
	os.Chtimes(abandoned, old, old)
	var final DownloadProgress
	err := DownloadSIFACStagesContext(context.Background(), 1, nil, func(p DownloadProgress) { final = p })
	if err == nil || !strings.Contains(err.Error(), "1 of 2 SIFAC stage downloads failed") || final.Stage != "failed" {
		t.Fatalf("error %v, progress %+v", err, final)
	}
	env.expectStored(good, true)
	if _, err := os.Stat(packPath(broken.PackName)); !os.IsNotExist(err) {
		t.Fatal("a failed stage was published")
	}
	if _, err := os.Stat(abandoned); !os.IsNotExist(err) {
		t.Fatal("abandoned temp files must be swept even when a stage fails")
	}
}

// A full disk stops the whole bulk download. Each failed temp is removed, which frees the space
// again, so every later stage would download about the free space and fail the same way. No worker
// starts another stage, and the error names the cause.
func TestDownloadSIFACStagesStopsOnFullDisk(t *testing.T) {
	for _, workers := range []int{1, 2} {
		t.Run(fmt.Sprint(workers), func(t *testing.T) {
			env := newSIFACStageTestEnv(t, "android", 6)
			previous := sifacStageTempWriter
			t.Cleanup(func() { sifacStageTempWriter = previous })
			sifacStageTempWriter = func(tmp *os.File) io.Writer { return &fullDiskWriter{file: tmp, room: 1000} }
			var final DownloadProgress
			err := DownloadSIFACStagesContext(context.Background(), workers, nil, func(p DownloadProgress) { final = p })
			if !errors.Is(err, syscall.ENOSPC) || !strings.Contains(err.Error(), "SIFAC stage downloads stopped at st0") ||
				!strings.Contains(err.Error(), ": cannot write the pack folder: ") {
				t.Fatalf("bulk error %v", err)
			}
			if requests := env.archive.count(); requests < 1 || requests > workers || env.github.count() != 0 || env.cdn.count() != 0 {
				t.Fatalf("requests archive/github/cdn = %v with %d workers", env.counts(), workers)
			}
			if final.Stage != "failed" || final.TotalFiles != 6 || final.CompletedFiles > int64(workers) {
				t.Fatalf("final progress %+v", final)
			}
			for _, stage := range env.stages {
				env.expectStored(stage, false)
			}
		})
	}
}

// A full disk can also show at fsync, close or rename time (NFS, SMB, FUSE with a writeback cache
// allocate space late). That is the pack folder failing too: the bulk download stops after the
// first stage instead of downloading every other stage only to fail the same way.
func TestDownloadSIFACStagesStopsOnFullDiskAtPublish(t *testing.T) {
	full := func(op, path string) error { return &os.PathError{Op: op, Path: path, Err: syscall.ENOSPC} }
	for name, fail := range map[string]func(){
		"sync": func() { sifacStageSync = func(tmp *os.File) error { return full("sync", tmp.Name()) } },
		"close": func() {
			sifacStageClose = func(tmp *os.File) error { tmp.Close(); return full("close", tmp.Name()) }
		},
		"rename": func() {
			sifacStageRename = func(from, to string) error {
				return &os.LinkError{Op: "rename", Old: from, New: to, Err: syscall.ENOSPC}
			}
		},
	} {
		t.Run(name, func(t *testing.T) {
			env := newSIFACStageTestEnv(t, "android", 6)
			previousSync, previousClose, previousRename := sifacStageSync, sifacStageClose, sifacStageRename
			t.Cleanup(func() {
				sifacStageSync, sifacStageClose, sifacStageRename = previousSync, previousClose, previousRename
			})
			fail()
			var final DownloadProgress
			err := DownloadSIFACStagesContext(context.Background(), 1, nil, func(p DownloadProgress) { final = p })
			if !errors.Is(err, syscall.ENOSPC) || !strings.Contains(err.Error(), "SIFAC stage downloads stopped at st011 v1: "+
				"cannot write the pack folder: store "+env.stages[0].PackName+": "+name+" ") {
				t.Fatalf("bulk error %v", err)
			}
			env.expectCounts(1, 0)
			if final.Stage != "failed" || final.TotalFiles != 6 || final.CompletedFiles != 1 {
				t.Fatalf("final progress %+v", final)
			}
			for _, stage := range env.stages {
				env.expectStored(stage, false)
			}
		})
	}
}

// A folder sitting where one stage's file belongs is specific to that stage: rename(2) cannot replace
// it, and every rerun would stop at the same place. That stage fails before any network access, on
// demand and in a bulk download, and the bulk download still fetches every other stage.
func TestSIFACStageFolderInPlaceOfOneStageFailsOnlyThatStage(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 3)
	blocked := env.stages[1]
	folder := packPath(blocked.PackName)
	if err := os.MkdirAll(filepath.Join(folder, "inside"), 0755); err != nil {
		t.Fatal(err)
	}
	if response := env.get("/static/" + blocked.PackName); response.Code != http.StatusBadGateway {
		t.Fatalf("on demand: status %d", response.Code)
	}
	env.expectCounts(0, 0)
	var final DownloadProgress
	err := DownloadSIFACStagesContext(context.Background(), 1, nil, func(p DownloadProgress) { final = p })
	if err == nil || err.Error() != "1 of 3 SIFAC stage downloads failed" || errors.As(err, new(sifacStageLocalError)) {
		t.Fatalf("bulk error %v", err)
	}
	if final.Stage != "failed" || final.TotalFiles != 3 || final.CompletedFiles != 3 {
		t.Fatalf("final progress %+v", final)
	}
	env.expectCounts(2, 0)
	env.expectStored(env.stages[0], true)
	env.expectStored(env.stages[2], true)
	if info, err := os.Stat(filepath.Join(folder, "inside")); err != nil || !info.IsDir() {
		t.Fatalf("the folder in place of %s was changed: %v", blocked.ID, err)
	}
	fill := fetchSIFACStage(context.Background(), blocked, folder, nil)
	if fill == nil || fill.Error() != "cannot store "+blocked.PackName+": a folder is in its place: "+folder {
		t.Fatalf("fill error %v", fill)
	}
	env.expectCounts(2, 0)
}

// A pack folder that cannot be created stops the bulk download before any network access, with
// the cause in the error instead of "N of N SIFAC stage downloads failed".
func TestDownloadSIFACStagesStopsOnUnwritableFolder(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 3)
	blocker := filepath.Join(t.TempDir(), "file")
	writePack(t, blocker, "not a directory")
	dir := filepath.Join(blocker, "packs")
	config.Conf.CdnCacheDir = &dir
	var final DownloadProgress
	err := DownloadSIFACStagesContext(context.Background(), 1, nil, func(p DownloadProgress) { final = p })
	if !errors.Is(err, syscall.ENOTDIR) || !strings.Contains(err.Error(), "stopped at st011 v1: cannot write the pack folder: mkdir ") {
		t.Fatalf("bulk error %v", err)
	}
	if final.Stage != "failed" || final.CompletedFiles != 1 || final.TotalFiles != 3 {
		t.Fatalf("final progress %+v", final)
	}
	env.expectCounts(0, 0)
}

func TestDownloadSIFACStagesEmptyLibraryRefusesWithoutNetwork(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	transport := &offlinePackTransport{}
	httpClient = &http.Client{Transport: transport}
	sifacStageLibrary = assetdata.SIFACStageLibrary{Schema: 1}
	if err := DownloadSIFACStages(0, nil); !errors.Is(err, ErrNoSIFACStages) {
		t.Fatalf("empty library: %v", err)
	}
	sifacStageLibrary = assetdata.SIFACStageLibrary{Schema: 1, ArchiveItem: "elichika-sifac-test", Stages: env.stages}
	if err := DownloadSIFACStages(0, []string{"st999"}); err == nil {
		t.Fatal("an unknown stage id was accepted")
	}
	if transport.calls != 0 {
		t.Fatalf("network calls: %d", transport.calls)
	}
	env.expectCounts(0, 0)
}

func TestDownloadSIFACStagesCancellation(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	entered := make(chan struct{})
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Length", fmt.Sprint(stage.Size))
		w.Write(env.data(stage)[:100])
		w.(http.Flusher).Flush()
		close(entered)
		select {
		case <-r.Context().Done():
		case <-env.release:
		}
	})
	sifacStageStallTimeout = time.Minute
	ctx, cancel := context.WithCancel(context.Background())
	defer cancel()
	done := make(chan error, 1)
	var final DownloadProgress
	var progressMu sync.Mutex
	go func() {
		done <- DownloadSIFACStagesContext(ctx, 1, nil, func(p DownloadProgress) { progressMu.Lock(); final = p; progressMu.Unlock() })
	}()
	<-entered
	cancel()
	select {
	case err := <-done:
		if !errors.Is(err, context.Canceled) {
			t.Fatalf("cancel returned %v", err)
		}
	case <-time.After(3 * time.Second):
		t.Fatal("cancel did not interrupt the body")
	}
	progressMu.Lock()
	defer progressMu.Unlock()
	if final.Stage != "cancelled" {
		t.Fatalf("final progress %+v", final)
	}
	env.expectStored(stage, false)
	env.expectCounts(1, 0)
}

func TestDownloadSIFACStagesAndRequestShareOneDownload(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	serve := env.serveFrom("/download/elichika-sifac-test/")
	env.archive.set(func(w http.ResponseWriter, r *http.Request) {
		time.Sleep(150 * time.Millisecond)
		serve(w, r)
	})
	var group sync.WaitGroup
	var response *httptest.ResponseRecorder
	var bulkErr error
	group.Add(2)
	go func() { defer group.Done(); bulkErr = DownloadSIFACStages(1, nil) }()
	go func() { defer group.Done(); response = env.get("/static/" + stage.PackName) }()
	group.Wait()
	if bulkErr != nil || response.Code != http.StatusOK || !bytes.Equal(response.Body.Bytes(), env.data(stage)) {
		t.Fatalf("bulk %v, request status %d", bulkErr, response.Code)
	}
	env.expectCounts(1, 0)
	env.expectStored(stage, true)
}

// A server killed mid-fill (pkill -9, or SIGTERM) leaves its temp file. The next server process
// removes it before its own first fill, once, and keeps every other file.
func TestSIFACStageStartupSweepRemovesAbandonedTemps(t *testing.T) {
	env := newSIFACStageTestEnv(t, "android", 1)
	stage := env.stages[0]
	old := time.Now().Add(-2 * sifacStageTempStartupAge)
	abandoned := filepath.Join(env.root, ".sifacstage-killed.tmp")
	kept := []string{".sifacstage-live.tmp", ".tmp-cdn-download", "abc", ".sifacstage-x.part"}
	for _, name := range append([]string{".sifacstage-killed.tmp"}, kept...) {
		writePack(t, filepath.Join(env.root, name), "data")
	}
	for _, name := range []string{".sifacstage-killed.tmp", ".tmp-cdn-download", "abc", ".sifacstage-x.part"} {
		if err := os.Chtimes(filepath.Join(env.root, name), old, old); err != nil {
			t.Fatal(err)
		}
	}
	sifacStageStartupSweep = sync.Once{}
	if response := env.get("/static/" + stage.PackName); response.Code != http.StatusOK {
		t.Fatalf("status %d", response.Code)
	}
	if _, err := os.Stat(abandoned); !os.IsNotExist(err) {
		t.Fatal("the abandoned temp file of a killed fill was kept")
	}
	for _, name := range kept {
		if _, err := os.Stat(filepath.Join(env.root, name)); err != nil {
			t.Fatalf("%s was removed: %v", name, err)
		}
	}
	// Once per process: a later abandoned temp waits for the next start or the bulk command.
	writePack(t, abandoned, "data")
	os.Chtimes(abandoned, old, old)
	SweepSIFACStageTempsAtStartup()
	env.get("/static/" + stage.PackName)
	if _, err := os.Stat(abandoned); err != nil {
		t.Fatalf("the sweep ran twice: %v", err)
	}
	for _, name := range []string{abandoned, filepath.Join(env.root, ".sifacstage-live.tmp"), filepath.Join(env.root, ".sifacstage-x.part")} {
		os.Remove(name)
	}
	env.expectCounts(1, 0)
	env.expectStored(stage, true)
}

func TestParseSIFACStageOptions(t *testing.T) {
	if workers, ids, err := ParseSIFACStageOptions(nil); err != nil || workers != 0 || ids != nil {
		t.Fatalf("defaults: %d %v %v", workers, ids, err)
	}
	if workers, ids, err := ParseSIFACStageOptions([]string{"--workers", "3", "st011", "st101"}); err != nil || workers != 3 || fmt.Sprint(ids) != "[st011 st101]" {
		t.Fatalf("explicit: %d %v %v", workers, ids, err)
	}
	for _, args := range [][]string{{"--workers", "0"}, {"--workers", "5"}, {"--workers"}, {"--workers", "x"},
		{"--workers", "2", "--workers", "2"}, {"st11"}, {"st011", "st011"}, {"--other"}, {"ST011"}, {"--workers=2"}} {
		if _, _, err := ParseSIFACStageOptions(args); err == nil {
			t.Errorf("%v accepted", args)
		}
	}
}
