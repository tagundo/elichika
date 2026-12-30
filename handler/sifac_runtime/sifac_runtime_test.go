package sifac_runtime

import (
	"elichika/config"
	"elichika/router"

	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

const set = "set-0123456789abcdef"

// The router expects at least one WebUI template.
func TestMain(m *testing.M) {
	page, err := os.CreateTemp("", "page-*.html")
	if err != nil {
		panic(err)
	}
	page.Close()
	router.AddTemplates(page.Name())
	code := m.Run()
	os.Remove(page.Name())
	os.Exit(code)
}

func server(t *testing.T) (string, func(path, bytes string) *httptest.ResponseRecorder) {
	t.Helper()
	root, previous := t.TempDir(), config.RootPath
	config.RootPath = root
	t.Cleanup(func() { config.RootPath = previous })
	gin.SetMode(gin.TestMode)
	engine := gin.New()
	router.InProcessRouter(engine, "", "")
	return filepath.Join(root, "sifac-runtime"), func(path, bytes string) *httptest.ResponseRecorder {
		request := httptest.NewRequest(http.MethodGet, "http://server/x", nil)
		request.URL.Path = path
		if bytes != "" {
			request.Header.Set("Range", "bytes="+bytes)
		}
		response := httptest.NewRecorder()
		engine.ServeHTTP(response, request)
		return response
	}
}

func write(t *testing.T, root string, files map[string]string) {
	t.Helper()
	for name, content := range files {
		path := filepath.Join(root, name)
		if err := os.MkdirAll(filepath.Dir(path), 0755); err != nil {
			t.Fatal(err)
		}
		if err := os.WriteFile(path, []byte(content), 0644); err != nil {
			t.Fatal(err)
		}
	}
}

func publish(t *testing.T, root string) {
	index := "effects/a.rgb 10 " + strings.Repeat("0", 64) + "\nclient.idx 4 " + strings.Repeat("0", 64) + "\n"
	write(t, root, map[string]string{
		"current": set + "\n", "sets/" + set + "/index": index, "sets/" + set + "/stage-links.tsv": "# links\n",
		"sets/" + set + "/effects/a.rgb": "0123456789", "sets/" + set + "/client.idx": "SFMI",
		"sets/" + set + "/not-listed": "secret", "outside": "secret",
	})
}

func TestNothingPublished(t *testing.T) {
	_, get := server(t)
	for _, path := range []string{"current", "index", "stage-links.tsv", "files/client.idx"} {
		if code := get("/sifac/runtime/"+path, "").Code; code != http.StatusNotFound {
			t.Errorf("%s: %d", path, code)
		}
	}
}

func TestServesTheActiveSet(t *testing.T) {
	root, get := server(t)
	publish(t, root)
	response := get("/sifac/runtime/current", "")
	var value map[string]string
	if err := json.Unmarshal(response.Body.Bytes(), &value); err != nil || response.Code != http.StatusOK {
		t.Fatal(response.Code, err)
	}
	index, links := get("/sifac/runtime/index", "").Body.Bytes(), get("/sifac/runtime/stage-links.tsv", "").Body.Bytes()
	if value["set"] != set || value["index"] != digest(index) || value["links"] != digest(links) || len(value) != 3 {
		t.Error(value)
	}
	if body := get("/sifac/runtime/files/effects/a.rgb", "").Body.String(); body != "0123456789" {
		t.Error(body)
	}
	response = get("/sifac/runtime/files/effects/a.rgb", "4-")
	if response.Code != http.StatusPartialContent || response.Body.String() != "456789" ||
		response.Header().Get("Content-Range") != "bytes 4-9/10" {
		t.Error(response.Code, response.Header(), response.Body)
	}
	if code := get("/sifac/runtime/files/effects/a.rgb", "10-").Code; code != http.StatusRequestedRangeNotSatisfiable {
		t.Error(code)
	}
}

// The Japanese game has its own set beside the Global one.
func TestServesEachRegionItsOwnSet(t *testing.T) {
	root, get := server(t)
	publish(t, root)
	if code := get("/sifac/runtime/jp/current", "").Code; code != http.StatusNotFound {
		t.Error(code)
	}
	publish(t, filepath.Join(root, "jp"))
	write(t, filepath.Join(root, "jp"), map[string]string{"sets/" + set + "/stage-links.tsv": "# jp links\n"})
	for path, links := range map[string]string{"": "# links\n", "jp/": "# jp links\n"} {
		if body := get("/sifac/runtime/"+path+"stage-links.tsv", "").Body.String(); body != links {
			t.Errorf("%q: %q", path, body)
		}
		if body := get("/sifac/runtime/"+path+"files/client.idx", "").Body.String(); body != "SFMI" {
			t.Errorf("%q: %q", path, body)
		}
		if body := get("/sifac/runtime/"+path+"current", "").Body.String(); !strings.Contains(body, digest([]byte(links))) {
			t.Errorf("%q: %q", path, body)
		}
	}
	if code := get("/sifac/runtime/jp/files/not-listed", "").Code; code != http.StatusNotFound {
		t.Error(code)
	}
}

func TestServesNothingElse(t *testing.T) {
	root, get := server(t)
	publish(t, root)
	for _, key := range []string{"", "not-listed", "index", "../../outside", "effects/../not-listed", "effects",
		"/client.idx", "client.idx ", "effects\\a.rgb", "client.idx 4"} {
		response := get("/sifac/runtime/files/"+key, "")
		if response.Code != http.StatusNotFound || strings.Contains(response.Body.String(), "secret") {
			t.Errorf("%q: %d %q", key, response.Code, response.Body)
		}
	}
	link := filepath.Join(root, "sets", set, "client.idx")
	if err := os.Remove(link); err != nil {
		t.Fatal(err)
	}
	if err := os.Symlink(filepath.Join(root, "outside"), link); err != nil {
		t.Fatal(err)
	}
	if code := get("/sifac/runtime/files/client.idx", "").Code; code != http.StatusNotFound {
		t.Error(code)
	}
	for _, name := range []string{"../sets/" + set, "set-0123456789abcde", "", set + "\n" + set} {
		write(t, root, map[string]string{"current": name})
		if code := get("/sifac/runtime/current", "").Code; code != http.StatusNotFound {
			t.Errorf("%q: %d", name, code)
		}
	}
}
