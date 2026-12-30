package user_test

import (
	"elichika/config"
	"elichika/enum"
	"elichika/tests/gametest"
	"elichika/userdata"

	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net"
	"net/http"
	"os"
	"path/filepath"
	"testing"
	"time"

	"xorm.io/xorm"
)

// webui sends a form of the user WebUI as the logged in player
func webui(player *gametest.Player, path, fileName string, file []byte) (int, []byte) {
	player.T.Helper()
	body, contentType := webuiForm(player, fileName, file)
	response, err := http.Post(player.URL()+"/webui/user/"+path, contentType, body)
	if err != nil {
		player.T.Fatal(err)
	}
	defer response.Body.Close()
	contents, err := io.ReadAll(response.Body)
	if err != nil {
		player.T.Fatal(err)
	}
	return response.StatusCode, contents
}

func webuiForm(player *gametest.Player, fileName string, file []byte) (*bytes.Buffer, string) {
	player.T.Helper()
	body := &bytes.Buffer{}
	form := multipart.NewWriter(body)
	form.WriteField("user_id", fmt.Sprint(player.UserId))
	form.WriteField("user_session_key", base64.StdEncoding.EncodeToString(player.Authentication().SessionKey))
	if fileName != "" {
		part, err := form.CreateFormFile("file", fileName)
		if err != nil {
			player.T.Fatal(err)
		}
		part.Write(file)
	}
	form.Close()
	return body, form.FormDataContentType()
}

func importResult(t *testing.T, status int, contents []byte) (response, failure string) {
	t.Helper()
	result := struct{ Response, Error *string }{}
	if status != http.StatusOK {
		t.Fatalf("import returned HTTP %d", status)
	}
	if err := json.Unmarshal(contents, &result); err != nil {
		t.Fatal(err, string(contents))
	}
	if result.Response != nil {
		response = *result.Response
	}
	if result.Error != nil {
		failure = *result.Error
	}
	return
}

// changeUploadedDatabase edits an exported database with SQL
func changeUploadedDatabase(t *testing.T, contents []byte, statements ...string) []byte {
	t.Helper()
	path := filepath.Join(t.TempDir(), "upload.db")
	if err := os.WriteFile(path, contents, 0o600); err != nil {
		t.Fatal(err)
	}
	engine, err := xorm.NewEngine("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	for _, statement := range statements {
		if _, err := engine.Exec(statement); err != nil {
			t.Fatal(statement, err)
		}
	}
	engine.Close()
	contents, err = os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	return contents
}

func TestImportOfAnUnusableFileChangesNothing(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	cards := server.Count("u_card", "user_id = 1001")
	_, exported := webui(player, "export_db", "", nil)
	empty := changeUploadedDatabase(t, exported, "DELETE FROM u_status", "DELETE FROM u_card")
	for _, upload := range []struct {
		name, fileName string
		contents       []byte
	}{
		{"empty object", "a.json", []byte("{}")},
		{"other settings", "config.json", []byte(`{"server_address":"0.0.0.0:8080"}`)},
		{"model without an account", "a.json", []byte(`{"user_model":{}}`)},
		{"no model", "a.json", []byte(`{"user_model":null}`)},
		{"broken json", "a.json", []byte("{")},
		{"empty file", "a.json", nil},
		{"list", "a.json", []byte("[1]")},
		{"database without an account", "a.db", empty},
		{"not a database", "a.db", []byte("this is a text file, not a database")},
		{"empty database file", "a.db", nil},
		{"database with text for a number", "a.db", changeUploadedDatabase(t, exported, "UPDATE u_card SET level = 'text'")},
		{"wrong type", "a.txt", []byte("text")},
	} {
		t.Run(upload.name, func(t *testing.T) {
			status, contents := webui(player, "transfer", upload.fileName, upload.contents)
			response, failure := importResult(t, status, contents)
			if failure == "" && upload.name != "wrong type" {
				t.Errorf("no error was reported: %q", response)
			}
			if got := server.Count("u_card", "user_id = 1001"); got != cards {
				t.Fatalf("%d of %d cards are left", got, cards)
			}
			if server.Count("u_status", "user_id = 1001 AND rank > 1") != 1 {
				t.Fatal("the status of the account is gone")
			}
		})
	}
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
}

func TestImportDatabaseFromAnotherVersion(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) { session.UserStatus.Rank = 123 })
	_, exported := webui(player, "export_db", "", nil)
	for name, contents := range map[string][]byte{
		"same version":           exported,
		"without a newer table":  changeUploadedDatabase(t, exported, "DROP TABLE u_live_daily", "DROP TABLE u_beginner_challenge_cell"),
		"without a newer column": changeUploadedDatabase(t, exported, "ALTER TABLE u_status DROP COLUMN gdpr_version"),
		"with an unknown column": changeUploadedDatabase(t, exported, "ALTER TABLE u_status ADD COLUMN from_the_future INTEGER"),
		"saved by another program": changeUploadedDatabase(t, exported, "DROP TABLE u_member_guild_support_item",
			"CREATE TABLE \"u_member_guild_support_item\" (\n\t\"user_id\"\tINTEGER,\n\t\"support_item_id\"\tINTEGER,\n\t\"amount\"\tINTEGER,\n\t\"support_item_reset_at\"\tINTEGER,\n\tPRIMARY KEY(\"user_id\",\"support_item_id\")\n)"),
		"copied from a server": changeUploadedDatabase(t, exported, "INSERT INTO u_member_guild_daily_coop_point (member_master_id, reset_at, total_point) VALUES (1, 2, 3)"),
		// older versions saved the scores of the bonus stages of a tower for nobody
		"with a score of nobody": changeUploadedDatabase(t, exported, "INSERT INTO u_tower_voltage_ranking_score (user_id, tower_id, floor_no, voltage) VALUES (0, 33041, 21, 5)"),
	} {
		t.Run(name, func(t *testing.T) {
			player.Update(func(session *userdata.Session) { session.UserStatus.Rank = 5 })
			status, answer := webui(player, "transfer", "backup.db", contents)
			if _, failure := importResult(t, status, answer); failure != "" {
				t.Fatal(failure)
			}
			if server.Count("u_status", "user_id = 1001 AND rank = 123") != 1 {
				t.Fatal("the status was not imported")
			}
			player.Call("/live/fetchLiveMusicSelect", nil, nil)
		})
	}
}

// A copy of the userdata.db of a server has every account of it, and at least the two that come with the server.
func TestImportFromTheDatabaseOfAWholeServer(t *testing.T) {
	server := gametest.NewServer(t)
	for userId, rank := range map[int32]int32{1001: 11, 1002: 22, 1003: 33} {
		server.NewPlayer(userId, "en").Update(func(session *userdata.Session) { session.UserStatus.Rank = rank })
	}
	path := filepath.Join(t.TempDir(), "userdata.db")
	server.Exec("VACUUM INTO ?", path)
	copied, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	cards := server.Count("u_card", "user_id = 1002")
	server.Exec("UPDATE u_status SET rank = 5")
	status, answer := webui(server.Player(1002, "en"), "transfer", "userdata.db", copied)
	if _, failure := importResult(t, status, answer); failure != "" {
		t.Fatal(failure)
	}
	if server.Count("u_status", "user_id = 1002 AND rank = 22") != 1 || server.Count("u_card", "user_id = 1002") != cards {
		t.Fatal("the account was not imported")
	}
	if server.Count("u_status", "rank = 5") != 2 {
		t.Fatal("another account was changed")
	}

	// nobody can tell which account a player wants who is not in the file
	stranger := server.NewPlayer(1004, "en")
	status, answer = webui(stranger, "transfer", "userdata.db", copied)
	if _, failure := importResult(t, status, answer); failure == "" {
		t.Fatal("an account was picked without asking")
	}
	requireCompleteAccount(t, server, 1004)
}

func TestExportedDatabaseHasNoLogin(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	_, exported := webui(player, "export_db", "", nil)
	path := filepath.Join(t.TempDir(), "export.db")
	if err := os.WriteFile(path, exported, 0o600); err != nil {
		t.Fatal(err)
	}
	engine, err := xorm.NewEngine("sqlite", path)
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	for _, table := range []string{"u_pass_word", "u_authentication"} {
		if count, err := engine.Table(table).Count(); err != nil || count != 0 {
			t.Fatalf("%s has %d rows: %v", table, count, err)
		}
	}
	leftover, err := filepath.Glob(filepath.Join(config.RootPath, "account_transfer_*"))
	if err != nil || len(leftover) != 0 {
		t.Fatal("temporary files were left behind: ", leftover, err)
	}
}

func TestFilesOfAnInterruptedTransferAreRemoved(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	old := filepath.Join(config.RootPath, "account_transfer_1001_1.db")
	recent := filepath.Join(config.RootPath, "account_transfer_1001_2.db")
	for path, age := range map[string]time.Duration{old: 2 * time.Hour, recent: 0} {
		if err := os.WriteFile(path, nil, 0o600); err != nil {
			t.Fatal(err)
		}
		defer os.Remove(path)
		if err := os.Chtimes(path, time.Now().Add(-age), time.Now().Add(-age)); err != nil {
			t.Fatal(err)
		}
	}
	webui(player, "export_db", "", nil)
	if _, err := os.Stat(old); !os.IsNotExist(err) {
		t.Error("the old file is still there: ", err)
	}
	if _, err := os.Stat(recent); err != nil {
		t.Error("the file of a transfer that can still be running is gone: ", err)
	}
}

func TestImportWithoutTheConfirmedLesson(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) {
		session.UserStatus.LessonResumeStatus = enum.TopPriorityProcessStatusLesson
	})
	_, exported := webui(player, "export_json", "", nil)
	status, answer := webui(player, "transfer", "login.json", exported)
	if _, failure := importResult(t, status, answer); failure != "" {
		t.Fatal(failure)
	}
	if server.Count("u_status", "user_id = 1001 AND lesson_resume_status = ?", enum.TopPriorityProcessStatusNone) != 1 {
		t.Fatal("the client would ask for the result of a lesson that is gone")
	}
}

// The browser that receives the file must not keep everybody else waiting.
func TestSlowDownloadDoesNotBlockOtherPlayers(t *testing.T) {
	server := gametest.NewServer(t)
	server.WriteBuffer.Store(4096) // otherwise the whole file fits into the buffers of the connection
	player := server.NewPlayer(1001, "en")
	other := server.NewPlayer(1002, "en")
	for _, path := range []string{"export_json", "export_db"} {
		connection, err := net.Dial("tcp", server.Address())
		if err != nil {
			t.Fatal(err)
		}
		// a browser that lost its connection: it takes the first bytes and then nothing
		connection.(*net.TCPConn).SetReadBuffer(1024)
		body, contentType := webuiForm(player, "", nil)
		fmt.Fprintf(connection, "POST /webui/user/%s HTTP/1.1\r\nHost: test\r\nContent-Type: %s\r\nContent-Length: %d\r\n\r\n%s",
			path, contentType, body.Len(), body.Bytes())
		if _, err := io.ReadFull(connection, make([]byte, 16)); err != nil {
			t.Fatal(err)
		}
		done := make(chan struct{})
		go func() {
			defer close(done)
			other.Call("/live/fetchLiveMusicSelect", nil, nil)
		}()
		select {
		case <-done:
			connection.Close()
		case <-time.After(20 * time.Second):
			connection.Close()
			t.Fatal(path, ": another player is blocked by the download")
		}
		<-done
	}
}

func TestTransferValidationKeepsSessionForLocalizedRetry(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	for _, tc := range []struct {
		lang, format, rejected, accepted string
	}{
		{"ko", "json", "계정은 변경되지 않았습니다", "가져왔습니다"},
		{"ja", "json", "変更されていません", "読み込みました"},
		{"ko", "db", "계정은 변경되지 않았습니다", "가져왔습니다"},
		{"ja", "db", "変更されていません", "読み込みました"},
	} {
		t.Run(tc.lang+"_"+tc.format, func(t *testing.T) {
			status, data := webui(player, "export_"+tc.format, "", nil)
			if status != http.StatusOK || len(data) == 0 {
				t.Fatal("export failed")
			}
			path, name := "transfer?l="+tc.lang, "backup."+tc.format
			status, reply := webui(player, path, name, []byte("{private!"))
			_, failure := importResult(t, status, reply)
			var flags struct{ Recoverable bool }
			if err := json.Unmarshal(reply, &flags); err != nil || !flags.Recoverable ||
				!bytes.Contains([]byte(failure), []byte(tc.rejected)) || bytes.Contains(reply, []byte("private")) {
				t.Fatal("expected a localized, recoverable validation error without file contents")
			}
			status, reply = webui(player, path, name, data)
			result, failure := importResult(t, status, reply)
			if failure != "" || !bytes.Contains([]byte(result), []byte(tc.accepted)) || bytes.Contains(reply, []byte("recoverable")) {
				t.Errorf("retry did not return localized success: %s %s", result, failure)
			}
		})
	}
	body, contentType := webuiForm(player, "bad.json", nil)
	key := base64.StdEncoding.EncodeToString(player.Authentication().SessionKey)
	invalid := bytes.Replace(body.Bytes(), []byte(key), []byte("!"), 1)
	resp, err := http.Post(player.URL()+"/webui/user/transfer", contentType, bytes.NewReader(invalid))
	if err != nil {
		t.Fatal(err)
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusForbidden {
		t.Fatalf("invalid session should be rejected before validating the file, got %d", resp.StatusCode)
	}
}
