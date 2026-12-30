package common_test

import (
	"bytes"
	"elichika/client"
	"elichika/config"
	"elichika/encrypt"
	"elichika/gamecontact"
	"elichika/generic"
	"elichika/handler/common"
	_ "elichika/handler/login"
	"elichika/locale"
	"elichika/log"
	"elichika/requestlog"
	"elichika/router"
	"elichika/userdata"
	"elichika/userdata/database"
	_ "elichika/webui"
	"encoding/json"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"sync"
	"testing"
	"time"

	"github.com/gin-gonic/gin"
	"xorm.io/xorm"
)

type safeBuffer struct {
	mutex sync.Mutex
	data  bytes.Buffer
}

func (b *safeBuffer) Write(data []byte) (int, error) {
	b.mutex.Lock()
	defer b.mutex.Unlock()
	return b.data.Write(data)
}

func (b *safeBuffer) String() string {
	b.mutex.Lock()
	defer b.mutex.Unlock()
	return b.data.String()
}

// Sends requests signed the way the game signs them, and checks which reason the
// launcher will read. Run through tests/run_go_tests.py.
func TestRefusedGameRequestsLeaveTheirReason(t *testing.T) {
	if os.Getenv("ELICHIKA_TEST_RUNTIME") == "" {
		t.Skip("requires a disposable initialized ELICHIKA_TEST_RUNTIME")
	}
	const userID, otherID = 123456789, 987654321
	engine, err := xorm.NewEngine("sqlite", filepath.Join(t.TempDir(), "synthetic-account.db"))
	if err != nil {
		t.Fatal(err)
	}
	engine.SetMaxOpenConns(1)
	database.InitTables(engine)
	previous := userdata.Engine
	userdata.Engine = engine
	t.Cleanup(func() { userdata.Engine = previous; engine.Close() })
	status := client.UserStatus{Rank: 1, TutorialPhase: 99, TutorialEndAt: 1234}
	auth := database.UserAuthentication{AuthorizationKey: []byte("synthetic authorization"), SessionKey: []byte("synthetic session")}
	if _, err = engine.Table("u_status").Insert(generic.UserIdWrapper[client.UserStatus]{UserId: userID, Object: &status}); err != nil {
		t.Fatal(err)
	}
	if _, err = engine.Table("u_authentication").Insert(generic.UserIdWrapper[database.UserAuthentication]{UserId: userID, Object: &auth}); err != nil {
		t.Fatal(err)
	}

	file := filepath.Join(t.TempDir(), "game_contact.json")
	t.Setenv(gamecontact.Environment, file)
	router.AddHandler("/", "POST", "/gameContactTest/ok", func(ctx *gin.Context) { common.JsonResponse(ctx, struct{}{}) })
	gin.SetMode(gin.TestMode)
	// Everything the server prints ends up in the log that players share.
	var output safeBuffer
	previousWriter, previousErrors := gin.DefaultWriter, gin.DefaultErrorWriter
	gin.DefaultWriter, gin.DefaultErrorWriter = &output, &output
	log.SetOutput(&output)
	t.Cleanup(func() {
		gin.DefaultWriter, gin.DefaultErrorWriter = previousWriter, previousErrors
		log.SetOutput(os.Stderr)
	})
	r := requestlog.Engine()
	router.Router(r)
	server := httptest.NewServer(r)
	defer server.Close()

	send := func(endpoint string, key []byte) int {
		t.Helper()
		signature := encrypt.HMAC_SHA1_Encrypt([]byte(endpoint+" {}"), key)
		response, err := http.Post(server.URL+endpoint, "application/json", bytes.NewReader([]byte(fmt.Sprintf("[{},%q]", signature))))
		if err != nil {
			t.Fatal(err)
		}
		response.Body.Close()
		return response.StatusCode
	}
	// The middleware saves within about a second; the launcher only ever sees the file.
	read := func(ready func(gamecontact.Record) bool) gamecontact.Record {
		t.Helper()
		record := gamecontact.Record{}
		for deadline := time.Now().Add(5 * time.Second); time.Now().Before(deadline); time.Sleep(25 * time.Millisecond) {
			data, _ := os.ReadFile(file)
			if json.Unmarshal(data, &record) == nil && ready(record) {
				return record
			}
		}
		t.Fatalf("the expected record was not saved: %+v", record)
		return record
	}

	korean := locale.Locales["ko"]
	defer func() { locale.Locales["ko"] = korean }()
	account := fmt.Sprintf("u=%d", userID)
	for _, test := range []struct {
		name, endpoint, key string
		prepare             func()
		reason              gamecontact.Reason
		status              int
	}{
		{"account of another server", fmt.Sprintf("/gameContactTest/ok?u=%d&id=1&l=ko", otherID), "x", nil, gamecontact.AccountMissing, 500},
		{"old saved login", "/login/login?" + account + "&id=1&l=ko", "wrong", nil, gamecontact.AccountRefused, 500},
		{"another device took over", "/gameContactTest/ok?" + account + "&id=1&l=ko", "wrong", nil, gamecontact.SessionReplaced, 500},
		{"repeated request", "/gameContactTest/ok?" + account + "&id=7&l=ko", "synthetic session", nil, gamecontact.OutOfOrder, 500},
		{"unsupported client", "/login/startup?l=ko", "wrong", nil, gamecontact.WrongGame, 500},
		{"Thai game", "/login/startup?l=th", config.GlStartupKey, nil, gamecontact.UnknownLanguage, 500},
		// config "locales": "ja" makes every other language an alias of the Japanese data.
		{"new Global player on Japanese data", "/login/startup?l=ko", config.GlStartupKey,
			func() { locale.Locales["ko"] = locale.Locales["ja"] }, gamecontact.WrongRegion, 500},
		{"existing Global player on Japanese data", "/gameContactTest/ok?" + account + "&id=1&l=ko", "synthetic session",
			nil, gamecontact.WrongRegion, 200},
	} {
		if test.prepare != nil {
			test.prepare()
		}
		if got := send(test.endpoint, []byte(test.key)); got != test.status {
			t.Fatalf("%s: HTTP %d, want %d", test.name, got, test.status)
		}
		read(func(record gamecontact.Record) bool {
			last := len(record.Failures) - 1
			return last >= 0 && record.Failures[last].Reason == test.reason && record.Failures[last].Status == test.status &&
				!record.Failures[last].Resolved && record.LastSuccessAt == 0
		})
	}

	locale.Locales["ko"] = korean
	if got := send("/gameContactTest/ok?"+account+"&id=2&l=ko", []byte("synthetic session")); got != 200 {
		t.Fatalf("a correct request: HTTP %d", got)
	}
	record := read(func(record gamecontact.Record) bool { return record.LastSuccessAt != 0 })
	for _, failure := range record.Failures {
		if !failure.Resolved {
			t.Errorf("still reported after the game worked: %+v", failure)
		}
	}
	printed := output.String()
	for _, account := range []int{userID, otherID} {
		for _, form := range []string{fmt.Sprint(account), fmt.Sprintf("%#x", account)} {
			if at := strings.Index(printed, form); at >= 0 {
				t.Errorf("the log has an account number: %.200s", printed[max(0, at-100):])
			}
		}
	}
	for _, useful := range []string{"Accepting:  /login/login?u=*&id=1&l=ko", "wrong session key", "| 500 |", "handler/common/initial.go:"} {
		if !strings.Contains(printed, useful) {
			t.Errorf("the log lost %q", useful)
		}
	}
	data, _ := os.ReadFile(file)
	for _, private := range []string{fmt.Sprint(userID), fmt.Sprint(otherID), "synthetic", "u=", "l=ko"} {
		if strings.Contains(string(data), private) {
			t.Errorf("%q reached the record", private)
		}
	}
}
