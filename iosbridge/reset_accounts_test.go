//go:build elichika_inprocess

package iosbridge

import (
	"elichika/config"
	"elichika/runtimeinit"
	"elichika/subsystem/user_authentication"
	"elichika/tests/gametest"

	"os"
	"testing"
)

// The app can be closed at any time during a reset. No account may be left without its data then.
func TestResetAccountsIsCompleteOrNothing(t *testing.T) {
	gametest.RequireRuntime(t)
	root, err := os.Getwd()
	if err != nil {
		t.Fatal(err)
	}
	if err = config.ConfigureRoot(root); err != nil {
		t.Fatal(err)
	}
	defer runtimeinit.Close()
	if err = runtimeinit.Initialize(); err != nil {
		t.Fatal(err)
	}

	server := gametest.NewServer(t)
	first, second := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	logins := string(first.Authentication().AuthorizationKey) + string(second.Authentication().AuthorizationKey)
	cards := server.Count("u_card", "user_id = 1002")
	session := first.Session()
	user_authentication.SetPassWord(session, "MyPassword1")
	session.Finalize()
	session.Close()
	server.Exec("UPDATE u_status SET rank = 7")
	server.Exec("CREATE TRIGGER stop BEFORE INSERT ON u_card WHEN NEW.user_id = 1002 BEGIN SELECT RAISE(ABORT, 'stop'); END")
	func() {
		defer func() { recover() }()
		if resetAccounts() == nil {
			t.Fatal("the reset was not stopped")
		}
	}()
	for _, userId := range []int32{1001, 1002} {
		if server.Count("u_status", "user_id = ? AND rank = 7", userId) != 1 || server.Count("u_card", "user_id = ?", userId) != cards {
			t.Errorf("the account %d is damaged", userId)
		}
	}

	server.Exec("DROP TRIGGER stop")
	if err = resetAccounts(); err != nil {
		t.Fatal(err)
	}
	if server.Count("u_status", "rank != 7") != 2 || server.Count("u_card", "user_id = 1002") != cards {
		t.Error("the accounts were not reset")
	}
	if string(first.Authentication().AuthorizationKey)+string(second.Authentication().AuthorizationKey) != logins {
		t.Error("the game can not log in anymore")
	}
	session = first.Session()
	defer session.Close()
	if !user_authentication.CheckPassWord(session, "MyPassword1") {
		t.Error("the take-over password was changed")
	}
}
