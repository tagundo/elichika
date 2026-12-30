//go:build !embedded

package main

import (
	"elichika/subsystem/managedcredential"
	"elichika/subsystem/user_authentication"
	"elichika/tests/gametest"
	"elichika/userdata"

	"fmt"
	"path/filepath"
	"strings"
	"testing"
)

func TestResetAllAccountsKeepsTheLoginsAndPasswords(t *testing.T) {
	server := gametest.NewServer(t)
	keyPath := filepath.Join(t.TempDir(), "key")
	passwords := map[int32]string{1001: "MyPassword1", 1002: ""}
	keys := map[int32]string{}
	for userId, password := range passwords {
		player := server.NewPlayer(userId, "en")
		keys[userId] = string(player.Authentication().AuthorizationKey)
		if password != "" {
			db := userdata.Engine.NewSession()
			if err := managedcredential.Set(db, userId, password, keyPath); err != nil {
				t.Fatal(err)
			}
			db.Close()
		}
	}
	server.Exec("UPDATE u_status SET rank = 7")

	resetAllAccounts()

	if server.Count("u_status", "rank = 7") != 0 || server.Count("u_status", "true") != 2 {
		t.Fatal("the accounts were not reset")
	}
	for userId, password := range passwords {
		player := server.Player(userId, "en")
		if string(player.Authentication().AuthorizationKey) != keys[userId] {
			t.Errorf("the login of %d was changed", userId)
		}
		session := player.Session()
		if !user_authentication.CheckPassWord(session, password) || user_authentication.CheckPassWord(session, "another") {
			t.Errorf("the password of %d was changed", userId)
		}
		if revealed, err := managedcredential.Reveal(session.Db, userId, keyPath); password != "" && (err != nil || revealed != password) {
			t.Errorf("the password of %d can't be shown any more: %v", userId, err)
		}
		session.Close()
		if rows := server.Count("u_pass_word", "user_id = ?", userId); rows != 1 {
			t.Errorf("%d has %d passwords", userId, rows)
		}
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
	}
}

// Exercise the command shared by Mac and Android. Fail on the second
// account regardless of the order in which SQLite returned the logins.
func TestResetAllAccountsRollsBackBeforeRetry(t *testing.T) {
	server := gametest.NewServer(t)
	keys := map[int32]string{}
	cards := map[int32]int{}
	ids := []int32{1001, 1002}
	for _, id := range ids {
		player := server.NewPlayer(id, "en")
		keys[id] = string(player.Authentication().AuthorizationKey)
		cards[id] = server.Count("u_card", "user_id = ?", id)
		if cards[id] == 0 {
			t.Fatal("fixture has no cards")
		}
	}
	server.Exec("UPDATE u_status SET rank = 7")
	server.Exec(`CREATE TRIGGER stop_second AFTER INSERT ON u_status
        WHEN (SELECT count(*) FROM u_status) = 2
        BEGIN SELECT RAISE(ABORT, 'second account interrupted'); END`)
	func() {
		defer func() {
			if failure := recover(); !strings.Contains(fmt.Sprint(failure), "second account interrupted") {
				t.Fatalf("expected the second account to interrupt the reset, got %v", failure)
			}
		}()
		resetAllAccounts()
	}()
	for _, id := range ids {
		if server.Count("u_status", "user_id = ? AND rank = 7", id) != 1 ||
			server.Count("u_card", "user_id = ?", id) != cards[id] ||
			string(server.Player(id, "en").Authentication().AuthorizationKey) != keys[id] {
			t.Errorf("account %d changed on a failed reset", id)
		}
	}
	server.Exec("DROP TRIGGER stop_second")
	resetAllAccounts()
	for _, id := range ids {
		if server.Count("u_status", "user_id = ? AND rank != 7", id) != 1 ||
			string(server.Player(id, "en").Authentication().AuthorizationKey) != keys[id] {
			t.Errorf("retry failed to reset progress and preserve login for %d", id)
		}
	}
}
