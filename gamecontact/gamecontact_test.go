package gamecontact

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
)

type clock struct {
	mutex sync.Mutex
	value time.Time
}

func (c *clock) now() time.Time { c.mutex.Lock(); defer c.mutex.Unlock(); return c.value }
func (c *clock) add(d time.Duration) {
	c.mutex.Lock()
	defer c.mutex.Unlock()
	c.value = c.value.Add(d)
}

func setup(t *testing.T) (*Memory, *gin.Engine, *clock, string) {
	t.Helper()
	gin.SetMode(gin.ReleaseMode)
	time := &clock{value: time.UnixMilli(1_800_000_000_000)}
	path := filepath.Join(t.TempDir(), "game_contact.json")
	memory := New(path, time.now)
	engine := gin.New()
	engine.Use(gin.RecoveryWithWriter(io.Discard), memory.Middleware())
	return memory, engine, time, path
}

func send(engine *gin.Engine, method, target string) int {
	response := httptest.NewRecorder()
	engine.ServeHTTP(response, httptest.NewRequest(method, target, strings.NewReader("PRIVATE-BODY")))
	return response.Code
}

func newest(t *testing.T, memory *Memory) Failure {
	t.Helper()
	failures := memory.Snapshot().Failures
	if len(failures) == 0 {
		t.Fatal("no failure was remembered")
	}
	return failures[len(failures)-1]
}

func TestRemembersContactAndSuccess(t *testing.T) {
	memory, engine, time, _ := setup(t)
	engine.POST("/login/login", func(ctx *gin.Context) { ctx.String(200, "ok") })
	if record := memory.Snapshot(); record.LastContactAt != 0 || record.StartedAt == 0 {
		t.Fatalf("fresh record: %+v", record)
	}
	time.add(5e9)
	send(engine, "POST", "/login/login?l=ko&u=123456789")
	record := memory.Snapshot()
	if record.LastContactAt != time.now().UnixMilli() || record.LastSuccessAt != record.LastContactAt ||
		record.LastContactPath != "/login/login" || record.Region != "gl" || len(record.Failures) != 0 {
		t.Fatalf("contact: %+v", record)
	}
}

func TestIgnoresManagementReadinessAndBrowserRequests(t *testing.T) {
	memory, engine, _, _ := setup(t)
	engine.POST("/webui/user/login", func(ctx *gin.Context) { ctx.Status(500) })
	engine.GET("/_elichika/ready", func(ctx *gin.Context) { ctx.Status(200) })
	for _, request := range [][2]string{{"POST", "/webui/user/login"}, {"GET", "/_elichika/ready"},
		{"GET", "/"}, {"GET", "/favicon.ico"}, {"HEAD", "/static/a"}} {
		send(engine, request[0], request[1])
	}
	if record := memory.Snapshot(); record.LastContactAt != 0 || len(record.Failures) != 0 {
		t.Fatalf("a non-game request was counted: %+v", record)
	}
}

func TestReasonsForFailedAnswers(t *testing.T) {
	missing := &fs.PathError{Op: "open", Path: "/private/path", Err: fs.ErrNotExist}
	denied := &fs.PathError{Op: "open", Path: "/private/path", Err: fs.ErrPermission}
	for _, test := range []struct {
		name, method, route, target string
		handler                     gin.HandlerFunc
		reason                      Reason
		status                      int
	}{
		{"stated", "POST", "/a", "/a", func(ctx *gin.Context) { Set(ctx, AccountMissing); Set(ctx, WrongGame); panic("x") }, AccountMissing, 500},
		{"stated without an error", "POST", "/a", "/a?l=en", func(ctx *gin.Context) { Set(ctx, WrongRegion); ctx.String(200, "x") }, WrongRegion, 200},
		{"nil pointer", "POST", "/a", "/a", func(ctx *gin.Context) { var p *Record; p.Version++ }, ServerError, 500},
		{"disk full", "POST", "/a", "/a", func(ctx *gin.Context) { panic(errors.New("database or disk is full (13)")) }, DiskFull, 500},
		{"locked", "POST", "/a", "/a", func(ctx *gin.Context) { panic(errors.New("database is locked (5) (SQLITE_BUSY)")) }, Busy, 500},
		{"damaged", "POST", "/a", "/a", func(ctx *gin.Context) { panic(errors.New("database disk image is malformed (11)")) }, DataBroken, 500},
		{"unknown route", "POST", "/a", "/b/c", nil, Unsupported, 404},
		{"refused CDN setting", "POST", "/asset/getPackUrl", "/asset/getPackUrl", func(ctx *gin.Context) { ctx.Status(400) }, FileSource, 400},
		{"file 404", "GET", "/static/*fileName", "/static/abc", func(ctx *gin.Context) { ctx.Status(404) }, FileMissing, 404},
		{"file 502", "GET", "/static/*fileName", "/static/abc", func(ctx *gin.Context) { ctx.Status(502) }, FileSource, 502},
		{"file open", "GET", "/static_map/:fileName", "/static_map/abc", func(ctx *gin.Context) { panic(missing) }, FileMissing, 500},
		{"file denied", "GET", "/static_map/:fileName", "/static_map/abc", func(ctx *gin.Context) { panic(denied) }, StorageDenied, 500},
		{"short file", "GET", "/static_map/:fileName", "/static_map/abc", func(ctx *gin.Context) { panic("wrong requested range") }, FileBroken, 500},
		{"cut file", "GET", "/static_virtual/:fileName", "/static_virtual/abc", func(ctx *gin.Context) {
			ctx.Header("Content-Length", "10")
			ctx.Writer.Write([]byte("12345"))
		}, FileCut, 200},
	} {
		t.Run(test.name, func(t *testing.T) {
			memory, engine, _, _ := setup(t)
			if test.handler == nil {
				test.handler = func(*gin.Context) {}
			}
			engine.Handle(test.method, test.route, test.handler)
			if status := send(engine, test.method, test.target); status != test.status {
				t.Fatalf("the answer changed: %d", status)
			}
			failure := newest(t, memory)
			if failure.Reason != test.reason || failure.Status != test.status || failure.Count != 1 {
				t.Fatalf("%+v", failure)
			}
			if test.method == "GET" && (failure.File != "abc" || strings.ContainsAny(failure.Path, ":*") || failure.Region != "") {
				t.Fatalf("file route: %+v", failure)
			}
			if memory.Snapshot().LastSuccessAt != 0 {
				t.Fatal("a failure counted as a success")
			}
		})
	}
}

func TestSlowAnswerIsAFailureBecauseTheGameGaveUp(t *testing.T) {
	memory, engine, time, _ := setup(t)
	wait := GameTimeout
	engine.POST("/login/login", func(ctx *gin.Context) { time.add(wait); ctx.String(200, "ok") })
	send(engine, "POST", "/login/login")
	if newest(t, memory).Reason != TooSlow {
		t.Fatalf("%+v", memory.Snapshot())
	}
	wait = GameTimeout - 1e6
	send(engine, "POST", "/login/login")
	if !newest(t, memory).Resolved {
		t.Fatal("a quick answer did not clear the slow one")
	}
}

func TestAClosedGameIsNotACutFile(t *testing.T) {
	memory, _, _, _ := setup(t)
	engine := gin.New()
	engine.Use(memory.Middleware())
	started, finished := make(chan struct{}), make(chan struct{})
	engine.GET("/static/*fileName", func(ctx *gin.Context) {
		ctx.Header("Content-Length", "10")
		ctx.Writer.Write([]byte("1"))
		ctx.Writer.Flush()
		close(started)
		<-ctx.Request.Context().Done()
	})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer close(finished)
		engine.ServeHTTP(w, r)
	}))
	defer server.Close()
	response, err := http.Get(server.URL + "/static/abc")
	if err != nil {
		t.Fatal(err)
	}
	<-started
	response.Body.Close()
	<-finished
	if record := memory.Snapshot(); len(record.Failures) != 0 || record.LastContactAt == 0 {
		t.Fatalf("%+v", record)
	}
}

func TestClosingTheGameWhileItSendsIsNotAServerFault(t *testing.T) {
	memory, engine, _, _ := setup(t)
	engine.POST("/a", func(ctx *gin.Context) {
		if _, err := io.ReadAll(ctx.Request.Body); err != nil {
			panic(err)
		}
		ctx.String(200, "ok")
	})
	server := httptest.NewServer(engine)
	defer server.Close()
	connection, err := net.Dial("tcp", server.Listener.Addr().String())
	if err != nil {
		t.Fatal(err)
	}
	fmt.Fprintf(connection, "POST /a HTTP/1.1\r\nHost: x\r\nContent-Length: 100\r\n\r\npartial")
	connection.Close()
	for deadline := time.Now().Add(5 * time.Second); memory.Snapshot().LastContactAt == 0 && time.Now().Before(deadline); {
		time.Sleep(10 * time.Millisecond)
	}
	if record := memory.Snapshot(); record.LastContactAt == 0 || record.LastSuccessAt != 0 || len(record.Failures) != 0 {
		t.Fatalf("%+v", record)
	}
}

func TestAnAnswerNobodyWaitedForIsAFailure(t *testing.T) {
	memory, _, _, _ := setup(t)
	engine := gin.New()
	engine.Use(memory.Middleware())
	started, finished := make(chan struct{}), make(chan struct{})
	engine.POST("/login/login", func(ctx *gin.Context) {
		io.ReadAll(ctx.Request.Body)
		close(started)
		<-ctx.Request.Context().Done()
		ctx.String(200, "ok")
	})
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		defer close(finished)
		engine.ServeHTTP(w, r)
	}))
	defer server.Close()
	client := &http.Client{Timeout: 200 * time.Millisecond}
	if _, err := client.Post(server.URL+"/login/login", "application/json", strings.NewReader("{}")); err == nil {
		t.Fatal("the game should have given up")
	}
	<-started
	<-finished
	if newest(t, memory).Reason != TooSlow {
		t.Fatalf("%+v", memory.Snapshot())
	}
}

func TestLaterSuccessClearsWhatItDisproves(t *testing.T) {
	memory, engine, _, _ := setup(t)
	reason := Reason("")
	handler := func(ctx *gin.Context) {
		if reason != "" {
			Set(ctx, reason)
			panic("refused")
		}
		ctx.String(200, "ok")
	}
	for _, path := range []string{"/login/startup", "/login/login", "/bootstrap/fetchBootstrap"} {
		engine.POST(path, handler)
	}
	open := func() (result []Reason) {
		for _, failure := range memory.Snapshot().Failures {
			if !failure.Resolved {
				result = append(result, failure.Reason)
			}
		}
		return
	}
	expect := func(step string, want ...Reason) {
		t.Helper()
		if fmt.Sprint(open()) != fmt.Sprint(want) {
			t.Fatalf("%s: open %v, want %v", step, open(), want)
		}
	}
	reason = WrongRegion
	send(engine, "POST", "/login/login?l=ko&u=1")
	reason = AccountMissing
	send(engine, "POST", "/login/login?l=ja&u=1")
	reason = ServerError
	send(engine, "POST", "/bootstrap/fetchBootstrap?l=ja&u=1")
	reason = ""
	send(engine, "POST", "/login/startup?l=ja")
	expect("a Japanese sign-up says nothing about the Global game or a saved account", WrongRegion, AccountMissing, ServerError)
	send(engine, "POST", "/login/login?l=en&u=1")
	expect("a Global login clears the region and the account", ServerError)
	send(engine, "POST", "/bootstrap/fetchBootstrap?l=en&u=1")
	expect("the same request worked")
}

func TestRepeatsAreCountedAndTheListIsBounded(t *testing.T) {
	memory, engine, _, _ := setup(t)
	engine.GET("/static/*fileName", func(ctx *gin.Context) { ctx.Status(404) })
	for index := 0; index < 5; index++ {
		send(engine, "GET", "/static/same")
	}
	if failure := newest(t, memory); failure.Count != 5 || len(memory.Snapshot().Failures) != 1 {
		t.Fatalf("%+v", memory.Snapshot().Failures)
	}
	for index := 0; index < maxFailures+7; index++ {
		send(engine, "GET", fmt.Sprintf("/static/pack%d", index))
	}
	failures := memory.Snapshot().Failures
	if len(failures) != maxFailures || failures[len(failures)-1].File != fmt.Sprintf("pack%d", maxFailures+6) {
		t.Fatalf("%d %+v", len(failures), failures[len(failures)-1])
	}
}

func TestFileKeepsNoAccountDataAndSurvivesARestart(t *testing.T) {
	memory, engine, time, path := setup(t)
	engine.POST("/login/login", func(ctx *gin.Context) {
		Set(ctx, AccountMissing)
		panic("PRIVATE-ERROR for 987654321")
	})
	request := httptest.NewRequest("POST", "/login/login?l=ko&u=987654321&id=4&t=PRIVATE-QUERY", strings.NewReader(`["PRIVATE-BODY","PRIVATE-SIGN"]`))
	request.Header.Set("Authorization", "PRIVATE-HEADER")
	request.RemoteAddr = "192.0.2.77:5000"
	engine.ServeHTTP(httptest.NewRecorder(), request)
	send(engine, "POST", "/x/%E2%80%AE<PRIVATE-MARKUP>")
	memory.Save()
	data, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	for _, secret := range []string{"987654321", "PRIVATE", "192.0.2.77", "?l", "&"} {
		if strings.Contains(string(data), secret) {
			t.Fatalf("%q is in the file: %s", secret, data)
		}
	}
	info, _ := os.Stat(path)
	if info.Mode().Perm() != 0o600 {
		t.Fatalf("mode %v", info.Mode())
	}
	time.add(9e9)
	next := New(path, time.now).Snapshot()
	if len(next.Failures) != 2 || next.Failures[0].Reason != AccountMissing || next.StartedAt != time.now().UnixMilli() ||
		next.LastContactAt == 0 || next.LastContactAt >= next.StartedAt {
		t.Fatalf("%+v", next)
	}
}

func TestDamagedForeignOrHugeFilesStartEmpty(t *testing.T) {
	for name, content := range map[string]string{
		"damaged": `{"version":1,`, "other version": `{"version":9,"last_contact_at":5}`,
		"huge": `{"version":1,"last_contact_path":"` + strings.Repeat("a", maxRecordSize) + `"}`,
	} {
		path := filepath.Join(t.TempDir(), "contact.json")
		os.WriteFile(path, []byte(content), 0o600)
		record := New(path, time.Now).Snapshot()
		if record.LastContactAt != 0 || record.LastContactPath != "" || record.Failures == nil || record.Version != recordVersion {
			t.Fatalf("%s: %+v", name, record)
		}
	}
}

func TestSavesSoonAfterARequestWithoutAnExplicitCall(t *testing.T) {
	memory, engine, _, path := setup(t)
	memory.Save()
	engine.POST("/a", func(ctx *gin.Context) { ctx.String(200, "ok") })
	send(engine, "POST", "/a")
	for deadline := time.Now().Add(5 * time.Second); time.Now().Before(deadline); time.Sleep(20 * time.Millisecond) {
		record := Record{}
		data, _ := os.ReadFile(path)
		if json.Unmarshal(data, &record) == nil && record.LastContactAt != 0 {
			return
		}
	}
	t.Fatal("the record was not saved")
}

func TestOffWithoutTheLauncher(t *testing.T) {
	t.Setenv(Environment, "")
	if FromEnvironment() != nil {
		t.Fatal("recording must be opt-in")
	}
}
