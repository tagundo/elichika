package userdata_test

import (
	"elichika/client/request"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_account"
	"elichika/tests/gametest"
	"elichika/userdata"
	"elichika/userdata/database"

	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"time"

	"xorm.io/xorm"
)

func unusedAccounts(t *testing.T, server *gametest.Server) []int32 {
	t.Helper()
	accounts, err := userdata.ListUnusedAccounts(server.Engine, time.Now())
	if err != nil {
		t.Fatal(err)
	}
	userIds := []int32{}
	for _, account := range accounts {
		userIds = append(userIds, account.UserId)
	}
	return userIds
}

// setLastLogin moves the last login of an account to the past.
func setLastLogin(server *gametest.Server, userId int32, days int) {
	server.T.Helper()
	server.Exec("UPDATE u_status SET last_login_at = ? WHERE user_id = ?", time.Now().AddDate(0, 0, -days).Unix(), userId)
}

// copyAccount adds the same rows for another user, which is faster than creating the account.
func copyAccount(server *gametest.Server, from, to int32) {
	server.T.Helper()
	for table := range database.UserDataTableNameToInterface {
		columns := []string{}
		rows, err := server.Engine.QueryString("SELECT name FROM pragma_table_info('" + table + "')")
		if err != nil {
			server.T.Fatal(err)
		}
		hasUser := false
		for _, row := range rows {
			if row["name"] == "user_id" {
				hasUser = true
				columns = append(columns, fmt.Sprint(to))
			} else {
				columns = append(columns, "`"+row["name"]+"`")
			}
		}
		if hasUser {
			server.Exec("INSERT INTO "+table+" SELECT "+strings.Join(columns, ", ")+" FROM "+table+" WHERE user_id = ?", from)
		}
	}
}

func TestOnlyUnusedAccountsAreListed(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	// what a new installation does on its own until the home screen
	player.Update(func(session *userdata.Session) { session.Login() })
	player.Call("/bootstrap/fetchBootstrap", map[string]any{"bootstrap_fetch_types": []int32{2, 3, 4, 5, 9, 10, 11}, "device_token": "token"}, nil)
	player.Call("/navi/saveUserNaviVoice", map[string]any{"navi_voice_master_ids": []int32{100010001}}, nil)
	server.Exec("INSERT INTO u_present_item (user_id, id, present_route_type) VALUES (1001, 101, ?)", enum.PresentRouteTypeLoginBonus)
	if found := unusedAccounts(t, server); len(found) != 0 {
		t.Fatal("a new account is listed: ", found)
	}
	setLastLogin(server, 1001, 29)
	if found := unusedAccounts(t, server); len(found) != 0 {
		t.Fatal("an account is listed too early: ", found)
	}
	setLastLogin(server, 1001, 31)
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001}) {
		t.Fatal("the unused account is not listed: ", found)
	}

	check := func(name, change, undo string) {
		t.Helper()
		server.Exec(change)
		if found := unusedAccounts(t, server); len(found) != 0 {
			t.Errorf("%s: the account is listed", name)
		}
		server.Exec(undo)
	}
	for name, change := range map[string][2]string{
		"another day":     {"login_days = 1", "login_days = 0"},
		"no known login":  {"last_login_at = 0", fmt.Sprint("last_login_at = ", time.Now().AddDate(0, 0, -31).Unix())},
		"name":            {"name = 'Honoka'", "name = 'Newcomer'"},
		"nickname":        {"nickname = 'Honoka'", "nickname = 'Newcomer'"},
		"message":         {"message = 'Hi'", "message = 'Hello!'"},
		"rank":            {"rank = 321", "rank = 320"},
		"favorite member": {"favorite_member_id = 2", "favorite_member_id = 1"},
		"partner card":    {"recommend_card_master_id = 100012001", "recommend_card_master_id = 100011001"},
		"title":           {"emblem_id = 10500522", "emblem_id = 10500521"},
		"birthday":        {"birth_month = '5'", "birth_month = 'null'"},
		"gold":            {"game_money = game_money + 1", "game_money = game_money - 1"},
		"gems":            {"free_sns_coin = free_sns_coin - 50", "free_sns_coin = free_sns_coin + 50"},
	} {
		check(name, "UPDATE u_status SET "+change[0], "UPDATE u_status SET "+change[1])
	}
	check("trained card", "UPDATE u_card SET level = 2 WHERE card_master_id = 100011001", "UPDATE u_card SET level = 1")
	check("spent item", "UPDATE u_content SET content_amount = content_amount - 1 WHERE content_type = 13 AND content_id = 1800",
		"UPDATE u_content SET content_amount = content_amount + 1 WHERE content_type = 13 AND content_id = 1800")
	check("squad", "UPDATE u_live_party SET card_master_id_1 = '100012001' WHERE party_id = 1002", "UPDATE u_live_party SET card_master_id_1 = '101041001' WHERE party_id = 1002")
	check("reward", "UPDATE u_mission SET is_received_reward = 1 WHERE mission_m_id = 301100001", "UPDATE u_mission SET is_received_reward = 0")
	check("login of the game", "UPDATE u_authentication SET user_id = -5", "UPDATE u_authentication SET user_id = 1001")
	check("present", "INSERT INTO u_present_item (user_id, id, present_route_type) VALUES (1001, 102, 1)", "DELETE FROM u_present_item WHERE id = 102")
	check("friend", "INSERT INTO u_friend_status (user_id, other_user_id) VALUES (1002, 1001)", "DELETE FROM u_friend_status")

	// a row in any table that a new account doesn't have
	checked := 0
	for table := range database.UserDataTableNameToInterface {
		if userdata.IsTableOfNewAccounts(table) || table == "u_member_guild_daily_coop_point" {
			continue
		}
		rows, err := server.Engine.QueryString("SELECT name, pk FROM pragma_table_info('" + table + "')")
		if err != nil {
			t.Fatal(err)
		}
		columns, values := []string{}, []string{}
		for _, row := range rows {
			if row["name"] == "user_id" {
				columns, values = append(columns, "user_id"), append(values, "1001")
			} else if row["pk"] != "0" {
				columns, values = append(columns, "`"+row["name"]+"`"), append(values, "1")
			}
		}
		check(table, "INSERT INTO "+table+" ("+strings.Join(columns, ", ")+") VALUES ("+strings.Join(values, ", ")+")", "DELETE FROM "+table+" WHERE user_id = 1001")
		checked++
	}
	if checked < 50 {
		t.Fatalf("only %d tables were checked", checked)
	}
	for _, table := range []string{"u_live_difficulty", "u_story_main", "u_lesson", "u_card_training_tree_cell", "u_local_client_credential", "u_friend_status", "u_present_history_item"} {
		if userdata.IsTableOfNewAccounts(table) {
			t.Errorf("%s doesn't count as use", table)
		}
	}

	player.Call("/takeOver/updatePassWord", map[string]any{"pass_word": "MyPassword1"}, nil)
	if found := unusedAccounts(t, server); len(found) != 0 {
		t.Error("an account with a password is listed")
	}
}

// The first screens of the game in the way of a new client. The account is as old as an unused one afterwards.
func newInstallation(server *gametest.Server, userId int32, language string) *gametest.Player {
	server.T.Helper()
	player := server.NewPlayer(userId, language)
	player.Update(func(session *userdata.Session) { session.Login() })
	player.Call("/bootstrap/fetchBootstrap", map[string]any{"bootstrap_fetch_types": []int32{2, 3, 4, 5, 9, 10, 11}, "device_token": "token"}, nil)
	setLastLogin(server, userId, 31)
	return player
}

// Somebody can use an account on its first day without finishing anything in it.
func TestAccountsUsedOnTheirFirstDayAreNotListed(t *testing.T) {
	server := gametest.NewServer(t)
	newInstallation(server, 1001, "en")
	newInstallation(server, 1002, "ja")
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001, 1002}) {
		t.Fatal("the unused accounts are not listed: ", found)
	}
	for name, use := range map[string]struct {
		path string
		body any
	}{
		"scouting":          {"/gacha/draw", map[string]any{"gacha_draw_master_id": 22306152}},
		"birthday":          {"/userProfile/setProfileBirthday", request.SetUserProfileBirthDayRequest{Month: 5, Day: 5}},
		"outfit of a deck":  {"/liveDeck/saveSuit", request.SaveLiveDeckMemberSuitRequest{DeckId: 1, CardIndex: 1, SuitMasterId: 100012001, ViewStatus: enum.MemberViewStatusDefault}},
		"outfit":            {"/communicationMember/setTheme", request.SetThemeRequest{MemberMasterId: 1, SuitMasterId: 100012001, CustomBackgroundMasterId: 100100400}},
		"background":        {"/communicationMember/setTheme", request.SetThemeRequest{MemberMasterId: 1, SuitMasterId: 100011001, CustomBackgroundMasterId: 301100100}},
		"bond":              {"/navi/tapLovePoint", request.TapLovePointRequest{MemberMasterId: 1}},
		"name of a deck":    {"/lesson/changeDeckNameLessonDeck", request.ChangeNameLessonDeckRequest{DeckId: 1, DeckName: "Honoka"}},
		"favorite card":     {"/card/changeFavorite", request.ChangeFavoriteRequest{CardMasterId: 100012001, IsFavorite: true}},
		"formation of a MV": {"/liveMv/saveDeck", request.SaveLiveMvDeckRequest{LiveMasterId: 10001, LiveMvDeckType: enum.LiveMvDeckTypeOriginal}},
	} {
		copyAccount(server, 1001, 2001)
		server.Player(2001, "en").Call(use.path, use.body, nil)
		if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001, 1002}) {
			t.Errorf("%s: %v are listed", name, found)
		}
		removeAccount(server, 2001)
	}

	// an account from before the default amounts were stored has no items, or only the ones it received
	server.Exec("DELETE FROM u_content WHERE user_id = 1002")
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001, 1002}) {
		t.Error("an unused account without items is not listed: ", found)
	}
	server.Exec("INSERT INTO u_content (user_id, content_type, content_id, content_amount) VALUES (1002, 13, 1800, 1073741826)")
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001}) {
		t.Error("an account that received an item is listed: ", found)
	}

	// this leaves nothing behind, as the page says
	server.Player(1001, "en").Call("/liveMv/start", request.StartLiveMvRequest{LiveMasterId: 10001, LiveMvDeckType: generic.NewNullable(enum.LiveMvDeckTypeOriginal)}, nil)
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001}) {
		t.Error("watching a MV changed the account: ", found)
	}
}

func removeAccount(server *gametest.Server, userId int32) {
	server.T.Helper()
	for table := range database.UserDataTableNameToInterface {
		if table != "u_member_guild_daily_coop_point" {
			server.Exec("DELETE FROM "+table+" WHERE user_id = ?", userId)
		}
	}
}

func TestDeletingUnusedAccountsKeepsTheOthers(t *testing.T) {
	server := gametest.NewServer(t)
	server.NewPlayer(1001, "en")
	user_account.CreateNewAccount(server.Context("en"), 1002, "password")
	for _, userId := range []int32{2001, 2002, 2003, 2004} {
		copyAccount(server, 1001, userId)
		setLastLogin(server, userId, 40)
	}
	setLastLogin(server, 1002, 40)
	listed := unusedAccounts(t, server)
	if !slices.Equal(listed, []int32{2001, 2002, 2003, 2004}) {
		t.Fatal("listed ", listed)
	}
	backupDir := t.TempDir()
	for day := 1; day <= 5; day++ {
		if err := os.WriteFile(filepath.Join(backupDir, fmt.Sprintf("userdata_before_deleting_%d_2026010%d_010203.db", day, day)), nil, 0o600); err != nil {
			t.Fatal(err)
		}
	}
	backups := func() []string {
		t.Helper()
		files, err := filepath.Glob(filepath.Join(backupDir, "*"))
		if err != nil {
			t.Fatal(err)
		}
		return files
	}

	// none of these is unused, one doesn't exist
	if deleted, _, err := userdata.DeleteUnusedAccounts(server.Engine, []int32{1001, 1002, 3001}, backupDir, time.Now()); err != userdata.ErrAccountNotFound {
		t.Fatalf("deleted %v, %v", deleted, err)
	}
	if len(backups()) != 5 {
		t.Fatal("a copy was made although nothing was deleted")
	}

	// 2002 logged in after the page was shown, 2004 was not a part of it
	setLastLogin(server, 2002, 0)
	cards := server.Count("u_card", "user_id = 1001")
	deleted, backup, err := userdata.DeleteUnusedAccounts(server.Engine, []int32{1001, 1002, 2001, 2002, 2003}, backupDir, time.Now())
	if err != nil || !slices.Equal(deleted, []int32{2001, 2003}) {
		t.Fatalf("deleted %v, %v", deleted, err)
	}
	for table := range database.UserDataTableNameToInterface {
		if table != "u_member_guild_daily_coop_point" && server.Count(table, "user_id IN (2001, 2003)") != 0 {
			t.Errorf("%s still has rows of a deleted account", table)
		}
	}
	for _, userId := range []int32{1001, 1002, 2002, 2004} {
		if server.Count("u_card", "user_id = ?", userId) != cards || server.Count("u_authentication", "user_id = ?", userId) != 1 {
			t.Errorf("the account %d lost data", userId)
		}
	}
	// one copy for both, and it only takes the place of the oldest one
	files := backups()
	if len(files) != 5 || !slices.Contains(files, backup) || strings.Contains(strings.Join(files, " "), "20260101") {
		t.Fatalf("the copies are %v, the new one is %s", files, backup)
	}
	snapshot, err := xorm.NewEngine("sqlite", backup)
	if err != nil {
		t.Fatal(err)
	}
	defer snapshot.Close()
	if count, err := snapshot.Table("u_card").In("user_id", 2001, 2003).Count(); err != nil || int(count) != 2*cards {
		t.Fatalf("the copy has %d cards of the deleted accounts, %v", count, err)
	}
}

func TestFailedCleanUpKeepsEveryAccount(t *testing.T) {
	server := gametest.NewServer(t)
	server.NewPlayer(1001, "en")
	copyAccount(server, 1001, 1002)
	setLastLogin(server, 1001, 40)
	setLastLogin(server, 1002, 40)
	server.Exec("CREATE TRIGGER t_test BEFORE DELETE ON u_status WHEN OLD.user_id = 1002 BEGIN SELECT RAISE(ABORT, 'test failure'); END")
	backupDir := t.TempDir()
	if deleted, _, err := userdata.DeleteUnusedAccounts(server.Engine, []int32{1001, 1002}, backupDir, time.Now()); err == nil {
		t.Fatal("the clean-up must fail, but it deleted ", deleted)
	}
	if files, _ := filepath.Glob(filepath.Join(backupDir, "*")); len(files) != 0 {
		t.Fatal("nothing was deleted, but there are copies: ", files)
	}
	if found := unusedAccounts(t, server); !slices.Equal(found, []int32{1001, 1002}) {
		t.Fatal("only these accounts are left: ", found)
	}
}
