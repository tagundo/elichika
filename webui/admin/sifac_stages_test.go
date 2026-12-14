package admin

import (
	"context"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"html/template"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"reflect"
	"runtime"
	"strings"
	"testing"

	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/i18n"

	"github.com/gin-gonic/gin"
)

func sifacPageSHA(text string) string {
	sum := sha256.Sum256([]byte(text))
	return hex.EncodeToString(sum[:])
}

func sifacPageStage(t *testing.T, id, base string) assetdata.SIFACStage {
	t.Helper()
	sha := sifacPageSHA("stage " + id)
	stage := assetdata.SIFACStage{ID: id, Source: id + "_hall", Version: 1, Platform: "android",
		PackName: assetdata.SIFACStagePackName(id, 1, sha), Size: 100, SHA256: sha}
	stage.File = stage.PackName + ".bin"
	if base == "" {
		return stage
	}
	link, err := json.Marshal(map[string]any{"format": assetdata.SIFACStageLinkFormat, "stage_sha256": sha, "songs": []any{
		map[string]any{"live_id": 93580, "base": base, "gates": sifacPageSHA("gates"), "assets": []any{
			[]any{"stage", "mvstage_c3846dfc4003c049", "mvstudio_6d4e4505ec0d48f1_2b5576671960", 10, sifacPageSHA(id), 20, []string{}}}}}})
	if err != nil {
		t.Fatal(err)
	}
	stage.Link = link
	return stage
}

func sifacPageEnv(t *testing.T) (string, *gin.Engine) {
	t.Helper()
	dir := t.TempDir()
	gl := filepath.Join(dir, "db", "gl")
	if err := os.MkdirAll(gl, 0o700); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite", filepath.Join(gl, "masterdata.db"))
	if err != nil {
		t.Fatal(err)
	}
	receipt := sifacPageSHA("installed")
	for _, statement := range []string{
		"CREATE TABLE _elichika_mv_song_pack_receipt (live_id INTEGER PRIMARY KEY, digest TEXT NOT NULL)",
		"CREATE TABLE _elichika_mv_studio_song (live_id INTEGER PRIMARY KEY, title TEXT)",
		"INSERT INTO _elichika_mv_song_pack_receipt VALUES (93580, '" + receipt + "'), (93220, '" + receipt + "')",
		"INSERT INTO _elichika_mv_studio_song VALUES (93580, 'Koi no Signal <SIFAC 0580>')",
	} {
		if _, err := db.Exec(statement); err != nil {
			t.Fatal(err)
		}
	}
	db.Close()
	library := assetdata.SIFACStageLibrary{Schema: 1, GitHubReleaseTag: "sifac-stages", Stages: []assetdata.SIFACStage{
		sifacPageStage(t, "st001", ""), sifacPageStage(t, "st004", receipt), sifacPageStage(t, "st019", sifacPageSHA("older"))}}
	// st004 pins a thumbnail; its fake host copy is a file in dir.
	picture := []byte("\x89PNG\r\n\x1a\nst004")
	pictureSHA := sifacPageSHA(string(picture))
	library.Stages[1].Thumbnail = &assetdata.SIFACStageThumbnail{File: assetdata.SIFACStageThumbnailName("st004", pictureSHA) + ".png",
		Size: int64(len(picture)), SHA256: pictureSHA}
	if err := os.WriteFile(filepath.Join(dir, "st004-thumbnail"), picture, 0o600); err != nil {
		t.Fatal(err)
	}
	previous := []any{sifacStageLibrary, sifacStageChoicesPath, sifacStageGLDir, sifacStageThumbnailPath}
	sifacStageLibrary = func() assetdata.SIFACStageLibrary { return library }
	sifacStageChoicesPath = func() string { return filepath.Join(dir, upgrades.SIFACStageChoicesFile) }
	sifacStageGLDir = func() string { return gl + string(filepath.Separator) }
	sifacStageThumbnailPath = func(_ context.Context, id string) (string, error) {
		if id != "st004" {
			return "", os.ErrNotExist
		}
		return filepath.Join(dir, "st004-thumbnail"), nil
	}
	t.Cleanup(func() {
		sifacStageLibrary = previous[0].(func() assetdata.SIFACStageLibrary)
		sifacStageChoicesPath = previous[1].(func() string)
		sifacStageGLDir = previous[2].(func() string)
		sifacStageThumbnailPath = previous[3].(func(context.Context, string) (string, error))
	})
	gin.SetMode(gin.TestMode)
	engine := gin.New()
	// The router's template functions (router/router.go).
	engine.SetFuncMap(template.FuncMap{"noescape": func(s string) template.HTML { return template.HTML(s) },
		"T": func(lang, text string) string { return i18n.T(lang, text) }})
	// CI launches the test binary from the initialized server directory.
	_, source, _, ok := runtime.Caller(0)
	if !ok {
		t.Fatal("cannot locate the test source")
	}
	engine.LoadHTMLFiles(filepath.Join(filepath.Dir(source), "logged_in_admin.html"))
	engine.GET("/webui/admin/sifac_stages", SIFACStages)
	engine.GET("/webui/admin/sifac_stage_thumbnail", SIFACStageThumbnail)
	engine.POST("/webui/admin/set_sifac_stage", SetSIFACStage)
	return dir, engine
}

func sifacPagePost(t *testing.T, engine *gin.Engine, live, stage string) string {
	t.Helper()
	form := url.Values{"live_id": {live}, "stage_id": {stage}}
	request := httptest.NewRequest("POST", "/webui/admin/set_sifac_stage", strings.NewReader(form.Encode()))
	request.Header.Set("Content-Type", "application/x-www-form-urlencoded")
	recorder := httptest.NewRecorder()
	engine.ServeHTTP(recorder, request)
	var response struct {
		Response *string `json:"response"`
		Error    *string `json:"error"`
	}
	if recorder.Code != http.StatusOK || json.Unmarshal(recorder.Body.Bytes(), &response) != nil || response.Response == nil {
		t.Fatalf("POST %s %s: %d %s", live, stage, recorder.Code, recorder.Body.String())
	}
	return *response.Response
}

func TestSIFACStagesPageOffersOnlyGatePassingBuildsOfTheInstalledVersion(t *testing.T) {
	dir, engine := sifacPageEnv(t)
	recorder := httptest.NewRecorder()
	engine.ServeHTTP(recorder, httptest.NewRequest("GET", "/webui/admin/sifac_stages", nil))
	page := recorder.Body.String()
	if recorder.Code != http.StatusOK {
		t.Fatalf("status %d", recorder.Code)
	}
	for _, want := range []string{`Koi no Signal &lt;SIFAC 0580&gt; (93580)`,
		`<label class="sifac-stage-choice"><input type="radio" name="stage_id" value="" checked/><span>Own stage</span></label>`,
		`<label class="sifac-stage-choice"><input type="radio" name="stage_id" value="st004"/>` +
			`<img src="./sifac_stage_thumbnail?stage=st004" alt="" loading="lazy" width="240" height="135" onerror="this.remove()"/>` +
			`<span>st004 · st004_hall</span></label>`,
		`Built for another version of this MV: st019`} {
		if !strings.Contains(page, want) {
			t.Fatalf("the page lacks %q:\n%s", want, page)
		}
	}
	// st001 has no build of the song; 93220 has no linked stage at all.
	if strings.Contains(page, `value="st001"`) || strings.Contains(page, `value="st019"`) || strings.Contains(page, "93220") {
		t.Fatalf("the page offers a stage without a gate-passing build of the installed MV:\n%s", page)
	}
	if _, err := os.Stat(filepath.Join(dir, upgrades.SIFACStageChoicesFile)); !os.IsNotExist(err) {
		t.Fatal("showing the page wrote a choice file")
	}
}

func TestSetSIFACStageSavesOnlyOfferedChoices(t *testing.T) {
	dir, engine := sifacPageEnv(t)
	path := filepath.Join(dir, upgrades.SIFACStageChoicesFile)
	for _, refused := range [][2]string{{"93580", "st001"}, {"93580", "st019"}, {"93220", "st004"}, {"x", "st004"}, {"93580", "../st004"}} {
		if message := sifacPagePost(t, engine, refused[0], refused[1]); strings.HasPrefix(message, "Saved") {
			t.Fatalf("%v was saved", refused)
		}
	}
	if _, err := os.Stat(path); !os.IsNotExist(err) {
		t.Fatal("a refused choice wrote the choice file")
	}
	if message := sifacPagePost(t, engine, "93580", "st004"); !strings.HasPrefix(message, "Saved") {
		t.Fatal(message)
	}
	if choices, err := upgrades.ReadSIFACStageChoices(path); err != nil || !reflect.DeepEqual(choices, upgrades.SIFACStageChoices{93580: "st004"}) {
		t.Fatalf("choices %v %v", choices, err)
	}
	recorder := httptest.NewRecorder()
	engine.ServeHTTP(recorder, httptest.NewRequest("GET", "/webui/admin/sifac_stages", nil))
	if page := recorder.Body.String(); !strings.Contains(page, `value="st004" checked/>`) || !strings.Contains(page, "changes after a restart") {
		t.Fatalf("the page does not show the saved choice:\n%s", page)
	}
	if message := sifacPagePost(t, engine, "93580", ""); !strings.HasPrefix(message, "Saved") {
		t.Fatal(message)
	}
	if choices, err := upgrades.ReadSIFACStageChoices(path); err != nil || len(choices) != 0 {
		t.Fatalf("own stage: %v %v", choices, err)
	}
}

func TestSIFACStageThumbnailRoute(t *testing.T) {
	dir, engine := sifacPageEnv(t)
	want, err := os.ReadFile(filepath.Join(dir, "st004-thumbnail"))
	if err != nil {
		t.Fatal(err)
	}
	recorder := httptest.NewRecorder()
	engine.ServeHTTP(recorder, httptest.NewRequest("GET", "/webui/admin/sifac_stage_thumbnail?stage=st004", nil))
	if recorder.Code != http.StatusOK || recorder.Header().Get("Content-Type") != "image/png" || recorder.Body.String() != string(want) {
		t.Fatalf("st004: %d %q %d bytes", recorder.Code, recorder.Header().Get("Content-Type"), recorder.Body.Len())
	}
	// No pinned thumbnail, an unknown or malformed id: 404, so the page shows the name only.
	for _, query := range []string{"stage=st001", "stage=st999", "stage=../st004", "stage=", ""} {
		recorder := httptest.NewRecorder()
		engine.ServeHTTP(recorder, httptest.NewRequest("GET", "/webui/admin/sifac_stage_thumbnail?"+query, nil))
		if recorder.Code != http.StatusNotFound {
			t.Fatalf("%q: status %d", query, recorder.Code)
		}
	}
}
