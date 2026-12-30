// Package gametest runs game requests against the real router with a throwaway
// account database. Only tests import it, and because it imports every handler
// they must be external tests (package something_test). They need the initialized,
// disposable installation that tests/run_go_tests.py prepares.
package gametest

import (
	"elichika/config"
	"elichika/encrypt"
	"elichika/gamedata"
	_ "elichika/handler"
	"elichika/locale"
	"elichika/log"
	"elichika/router"
	"elichika/serverstate"
	_ "elichika/subsystem"
	"elichika/subsystem/user_account"
	"elichika/userdata"
	"elichika/userdata/database"
	_ "elichika/webui"

	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"sync/atomic"
	"testing"

	"github.com/gin-gonic/gin"
	"xorm.io/xorm"
)

type Server struct {
	T      testing.TB
	Engine *xorm.Engine
	// WriteBuffer is the size of the send buffer of new connections, 0 is the default
	WriteBuffer atomic.Int32
	http        *httptest.Server
}

type Player struct {
	*Server
	UserId   int32
	Language string
}

// NewServer serves the registered routes from an empty account database.
func NewServer(t testing.TB) *Server {
	t.Helper()
	RequireRuntime(t)
	log.SetOutput(io.Discard)
	t.Cleanup(func() { log.SetOutput(os.Stderr) })
	engine, err := xorm.NewEngine("sqlite", filepath.Join(t.TempDir(), "userdata.db"))
	if err != nil {
		t.Fatal(err)
	}
	// The production engine has a single connection: a request that needs a
	// second one hangs, and it must hang here too.
	engine.SetMaxOpenConns(1)
	database.InitTables(engine)
	previousEngine, previousDatabaseEngine := userdata.Engine, database.Engine
	userdata.Engine, database.Engine = engine, engine
	gin.SetMode(gin.TestMode)
	r := gin.New()
	r.Use(gin.CustomRecoveryWithWriter(io.Discard, func(ctx *gin.Context, _ any) {
		ctx.AbortWithStatus(http.StatusInternalServerError)
	}))
	router.Router(r)
	server := &Server{T: t, Engine: engine, http: httptest.NewUnstartedServer(r)}
	server.http.Config.ConnState = func(connection net.Conn, state http.ConnState) {
		if size := server.WriteBuffer.Load(); size > 0 && state == http.StateNew {
			connection.(*net.TCPConn).SetWriteBuffer(int(size))
		}
	}
	server.http.Start()
	t.Cleanup(func() {
		server.http.Close()
		userdata.Engine, database.Engine = previousEngine, previousDatabaseEngine
		engine.Close()
	})
	return server
}

func (server *Server) URL() string { return server.http.URL }

func (server *Server) Address() string { return server.http.Listener.Addr().String() }

func RequireRuntime(t testing.TB) {
	t.Helper()
	if os.Getenv("ELICHIKA_TEST_RUNTIME") == "" {
		t.Skip("requires a disposable initialized ELICHIKA_TEST_RUNTIME")
	}
}

// UseConfig changes the server settings for one test.
func UseConfig(t testing.TB, change func(*config.RuntimeConfig)) {
	t.Helper()
	previous := config.Conf
	changed := *previous
	// the settings are pointers, change must replace them instead of writing through them
	change(&changed)
	config.Conf = &changed
	t.Cleanup(func() { config.Conf = previous })
}

// UseResourceConfig selects "free", "comfortable" or "original" for one test.
func UseResourceConfig(t testing.TB, name string) {
	t.Helper()
	UseConfig(t, func(conf *config.RuntimeConfig) { conf.ResourceConfigType = &name })
}

// UseEventState replaces the active event and the scheduled tasks for one test.
// The server state is one file for the whole test run, so it is put back afterwards.
func UseEventState(t testing.TB, active []serverstate.EventActive, tasks []serverstate.ScheduledTask) {
	t.Helper()
	previousActive, previousTasks := []serverstate.EventActive{}, []serverstate.ScheduledTask{}
	serverstate.Database.Do(func(session *xorm.Session) {
		if err := session.Table("s_event_active").Find(&previousActive); err != nil {
			t.Error(err)
		}
		if err := session.Table("s_scheduled_task").Find(&previousTasks); err != nil {
			t.Error(err)
		}
	})
	setEventState(t, active, tasks)
	t.Cleanup(func() { setEventState(t, previousActive, previousTasks) })
}

func setEventState(t testing.TB, active []serverstate.EventActive, tasks []serverstate.ScheduledTask) {
	serverstate.Database.Do(func(session *xorm.Session) {
		for _, table := range []string{"s_event_active", "s_event_scheduled", "s_scheduled_task"} {
			if _, err := session.Exec("DELETE FROM " + table); err != nil {
				t.Error(err)
			}
		}
		for _, event := range active {
			if _, err := session.Table("s_event_active").Insert(event); err != nil {
				t.Error(err)
			}
		}
		for _, task := range tasks {
			if _, err := session.Table("s_scheduled_task").Insert(task); err != nil {
				t.Error(err)
			}
		}
		if err := session.Commit(); err != nil {
			t.Error(err)
		}
		if err := session.Begin(); err != nil {
			t.Error(err)
		}
	})
	gamedata.InvalidateActiveEvent()
}

// ScheduledTasks returns the names of the tasks that are waiting.
func ScheduledTasks(t testing.TB) []string {
	t.Helper()
	names := []string{}
	serverstate.Database.Do(func(session *xorm.Session) {
		if err := session.Table("s_scheduled_task").OrderBy("time, priority").Cols("task_name").Find(&names); err != nil {
			t.Error(err)
		}
	})
	return names
}

func (server *Server) Context(language string) *gin.Context {
	ctx, _ := gin.CreateTestContext(httptest.NewRecorder())
	ctx.Set("gamedata", locale.Locales[language].Gamedata)
	ctx.Set("dictionary", locale.Locales[language].Dictionary)
	return ctx
}

// NewPlayer creates a complete account, the way a new client does.
func (server *Server) NewPlayer(userId int32, language string) *Player {
	server.T.Helper()
	user_account.CreateNewAccount(server.Context(language), userId, "")
	return server.Player(userId, language)
}

// Player continues an existing account with its current session key.
func (server *Server) Player(userId int32, language string) *Player {
	return &Player{Server: server, UserId: userId, Language: language}
}

// Authentication returns the keys that are stored for the account.
func (player *Player) Authentication() database.UserAuthentication {
	player.T.Helper()
	auth := database.UserAuthentication{}
	exist, err := player.Engine.Table("u_authentication").Where("user_id = ?", player.UserId).Get(&auth)
	if err != nil || !exist {
		player.T.Fatalf("no authentication for user %d: %v", player.UserId, err)
	}
	return auth
}

// Request sends one signed game request. It returns the HTTP status, the game
// response type (0 is success, 1 is the alternative response) and the body.
func (player *Player) Request(path string, body any) (int, int, json.RawMessage) {
	player.T.Helper()
	payload, err := json.Marshal(body)
	if err != nil {
		player.T.Fatal(err)
	}
	auth := player.Authentication()
	endpoint := fmt.Sprintf("%s?u=%d&id=%d&l=%s", path, player.UserId, auth.CommandId+1, player.Language)
	signature := encrypt.HMAC_SHA1_Encrypt([]byte(endpoint+" "+string(payload)), auth.SessionKey)
	response, err := http.Post(player.http.URL+endpoint, "application/json",
		bytes.NewReader([]byte(fmt.Sprintf("[%s,%q]", payload, signature))))
	if err != nil {
		player.T.Fatal(err)
	}
	defer response.Body.Close()
	contents, err := io.ReadAll(response.Body)
	if err != nil {
		player.T.Fatal(err)
	}
	if response.StatusCode != http.StatusOK {
		return response.StatusCode, -1, nil
	}
	var envelope []json.RawMessage
	responseType := -1
	if err = json.Unmarshal(contents, &envelope); err != nil || len(envelope) != 5 {
		player.T.Fatalf("invalid game response from %s: %v", path, err)
	}
	if err = json.Unmarshal(envelope[2], &responseType); err != nil {
		player.T.Fatal(err)
	}
	return response.StatusCode, responseType, envelope[3]
}

// Call sends a request that must succeed, and decodes its body into result
// unless result is nil.
func (player *Player) Call(path string, body, result any) {
	player.T.Helper()
	status, responseType, contents := player.Request(path, body)
	if status != http.StatusOK || responseType != 0 {
		player.T.Fatalf("%s returned HTTP %d, response type %d", path, status, responseType)
	}
	if result == nil {
		return
	}
	if err := json.Unmarshal(contents, result); err != nil {
		player.T.Fatalf("%s: %v", path, err)
	}
}

// Session opens a server-side session for the account. The caller must
// Finalize and Close it before the next request: there is one connection.
func (player *Player) Session() *userdata.Session {
	player.T.Helper()
	session := userdata.GetSession(player.Context(player.Language), player.UserId)
	if session == nil {
		player.T.Fatalf("user %d does not exist", player.UserId)
	}
	return session
}

// Update runs change in one committed session.
func (player *Player) Update(change func(*userdata.Session)) {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	change(session)
	session.Finalize()
}

// Count returns the number of rows that match a condition.
func (server *Server) Count(table, condition string, args ...any) int {
	server.T.Helper()
	count, err := server.Engine.Table(table).Where(condition, args...).Count()
	if err != nil {
		server.T.Fatal(err)
	}
	return int(count)
}

// Exec changes the stored data directly, for states that take days to reach.
func (server *Server) Exec(query string, args ...any) {
	server.T.Helper()
	if _, err := server.Engine.Exec(append([]any{query}, args...)...); err != nil {
		server.T.Fatal(err)
	}
}
