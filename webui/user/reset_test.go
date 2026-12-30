package user_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/managedcredential"
	"elichika/subsystem/user_account"
	"elichika/subsystem/user_authentication"
	"elichika/tests/gametest"
	"elichika/userdata"

	"bytes"
	"encoding/base64"
	"io"
	"mime/multipart"
	"net/http"
	"path/filepath"
	"strings"
	"testing"

	"xorm.io/xorm"
)

func requireCompleteAccount(t *testing.T, server *gametest.Server, userId int32) {
	t.Helper()
	for _, table := range []string{"u_status", "u_authentication", "u_pass_word", "u_card", "u_member", "u_suit", "u_live_deck", "u_lesson_deck"} {
		if server.Count(table, "user_id = ?", userId) == 0 {
			t.Fatalf("the account has no rows in %s", table)
		}
	}
}

func TestResetAccount(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	authorization := string(player.Authentication().AuthorizationKey)
	player.Update(func(session *userdata.Session) { session.UserStatus.Rank = 7 })
	if status, contents := webui(player, "reset_account", "", nil); status != http.StatusOK {
		t.Fatalf("HTTP %d: %s", status, contents)
	}
	requireCompleteAccount(t, server, 1001)
	if server.Count("u_status", "user_id = 1001 AND rank = 7") != 0 {
		t.Fatal("the account was not reset")
	}
	if string(player.Authentication().AuthorizationKey) != authorization {
		t.Fatal("the login of the game must stay valid")
	}
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
}

// If the server stops in the middle there must be either no account or a complete one.
func TestAccountIsCreatedInOneTransaction(t *testing.T) {
	server := gametest.NewServer(t)
	create := func(finish func(*xorm.Session) error) {
		db := userdata.Engine.NewSession()
		defer db.Close()
		if err := db.Begin(); err != nil {
			t.Fatal(err)
		}
		user_account.CreateNewAccountInTransaction(server.Context("en"), db, 1001, "")
		if err := finish(db); err != nil {
			t.Fatal(err)
		}
	}
	create((*xorm.Session).Rollback)
	for _, table := range []string{"u_status", "u_authentication", "u_card", "u_member"} {
		if rows := server.Count(table, "user_id = 1001"); rows != 0 {
			t.Fatalf("%d rows of an unfinished account are left in %s", rows, table)
		}
	}
	create((*xorm.Session).Commit)
	requireCompleteAccount(t, server, 1001)
}

// Both sides of a friendship have a row.
func TestResetAndImportEndFriendshipsForBothUsers(t *testing.T) {
	server := gametest.NewServer(t)
	player, friend := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	_, backup := webui(player, "export_db", "", nil)
	for name, replace := range map[string]func() (int, []byte){
		"reset":  func() (int, []byte) { return webui(player, "reset_account", "", nil) },
		"import": func() (int, []byte) { return webui(player, "transfer", "backup.db", backup) },
	} {
		t.Run(name, func(t *testing.T) {
			player.Call("/friend/apply", map[string]any{"user_id": 1002}, nil)
			friend.Call("/friend/approve", map[string]any{"user_ids": []int32{1001}, "is_mass": false}, nil)
			if rows := server.Count("u_friend_status", "true"); rows != 2 {
				t.Fatalf("a friendship has %d rows", rows)
			}
			if status, contents := replace(); status != http.StatusOK {
				t.Fatalf("HTTP %d: %s", status, contents)
			}
			if rows := server.Count("u_friend_status", "true"); rows != 0 {
				t.Fatalf("%d rows of the friendship are left", rows)
			}
			// they can become friends again
			player.Call("/friend/apply", map[string]any{"user_id": 1002}, nil)
			player.Call("/friend/cancel", map[string]any{"user_ids": []int32{1002}, "is_mass": false}, nil)
		})
	}
}

func setPassword(t *testing.T, player *gametest.Player, password, keyPath string) {
	t.Helper()
	db := userdata.Engine.NewSession()
	defer db.Close()
	if err := db.Begin(); err != nil {
		t.Fatal(err)
	}
	if err := managedcredential.Set(db, player.UserId, password, keyPath); err != nil {
		t.Fatal(err)
	}
	if err := db.Commit(); err != nil {
		t.Fatal(err)
	}
}

func hasPassword(player *gametest.Player, password string) bool {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	return user_authentication.CheckPassWord(session, password)
}

// Without the password anyone who knows the user id could take over the account.
func TestResetAccountKeepsTheTakeOverPassword(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	keyPath := filepath.Join(t.TempDir(), "key")
	setPassword(t, player, "MyPassword1", keyPath)
	if status, contents := webui(player, "reset_account", "", nil); status != http.StatusOK {
		t.Fatalf("HTTP %d: %s", status, contents)
	}
	requireCompleteAccount(t, server, 1001)
	if !hasPassword(player, "MyPassword1") || hasPassword(player, "") {
		t.Fatal("the password was changed")
	}
	if rows := server.Count("u_pass_word", "user_id = 1001"); rows != 1 {
		t.Fatalf("there are %d passwords", rows)
	}
	session := player.Session()
	defer session.Close()
	if password, err := managedcredential.Reveal(session.Db, 1001, keyPath); err != nil || password != "MyPassword1" {
		t.Fatalf("the password can't be shown on the device any more: %q, %v", password, err)
	}
}

func TestNewAccountStoresTheGivenPassword(t *testing.T) {
	server := gametest.NewServer(t)
	user_account.CreateNewAccount(server.Context("en"), 1001, "first")
	player := server.Player(1001, "en")
	if !hasPassword(player, "first") || hasPassword(player, "") {
		t.Fatal("the password of a new account is wrong")
	}
	// the account data is gone, but the password is still there
	server.Exec("DELETE FROM u_status")
	for _, table := range []string{"u_card", "u_member", "u_suit", "u_live_deck", "u_live_party", "u_lesson_deck", "u_content",
		"u_emblem", "u_custom_background", "u_unlock_scenes", "u_reference_book", "u_mission", "u_beginner_challenge_cell"} {
		server.Exec("DELETE FROM " + table)
	}
	user_account.CreateNewAccount(server.Context("en"), 1001, "second")
	if !hasPassword(player, "second") || hasPassword(player, "first") {
		t.Fatal("a given password must replace the old one")
	}
	if !hasPassword(server.NewPlayer(1002, "en"), "") {
		t.Fatal("an account without a password must have the empty one")
	}
}

const towerId = int32(33041)

func TestResetTower(t *testing.T) {
	server := gametest.NewServer(t)
	userdata.ResetRankings()
	player, other := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	for _, userId := range []int32{1001, 1002} {
		server.Exec("INSERT INTO u_tower (user_id, tower_id, cleared_floor, read_floor, voltage) VALUES (?, ?, 20, 23, 0)", userId, towerId)
		server.Exec("INSERT INTO u_tower_voltage_ranking_score (user_id, tower_id, floor_no, voltage) VALUES (?, ?, 21, ?)", userId, towerId, 2000000+userId)
		server.Exec("INSERT INTO u_tower_card_used_count (user_id, tower_id, card_master_id, used_count, recovered_count, last_used_at) VALUES (?, ?, 100011001, 3, 0, 1)", userId, towerId)
	}
	type topResponse struct {
		UsedCards            []client.TowerCardUsedCount `json:"tower_card_used_count_rows"`
		EachBonusLiveVoltage []int32                     `json:"each_bonus_live_voltage"`
		Order                generic.Nullable[int32]     `json:"order"`
		UserModelDiff        client.UserModel            `json:"user_model_diff"`
	}
	top := func(player *gametest.Player) (result topResponse) {
		t.Helper()
		player.Call("/tower/fetchTowerTop", map[string]any{"tower_id": towerId}, &result)
		return
	}
	ranked := func() map[int32]int32 {
		t.Helper()
		result := struct {
			Cells []client.TowerRankingCell `json:"top_ranking_cells"`
		}{}
		other.Call("/towerRanking/fetchTowerRanking", map[string]any{"tower_id": towerId}, &result)
		scores := map[int32]int32{}
		for _, cell := range result.Cells {
			scores[cell.TowerRankingUser.UserId] = cell.SumVoltage
		}
		return scores
	}
	// the ranking is in memory from now on
	if scores := ranked(); len(scores) != 2 {
		t.Fatal("unexpected ranking before the reset: ", scores)
	}

	reset := func(form map[string]string) string {
		t.Helper()
		body := &bytes.Buffer{}
		writer := multipart.NewWriter(body)
		writer.WriteField("user_id", "1001")
		writer.WriteField("user_session_key", base64.StdEncoding.EncodeToString(player.Authentication().SessionKey))
		for name, value := range form {
			writer.WriteField(name, value)
		}
		writer.Close()
		response, err := http.Post(player.URL()+"/webui/user/reset", writer.FormDataContentType(), body)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		contents, _ := io.ReadAll(response.Body)
		if response.StatusCode != http.StatusOK {
			t.Fatalf("HTTP %d: %s", response.StatusCode, contents)
		}
		return string(contents)
	}
	reset(map[string]string{"StoryLinkage": "on"})
	if scores := ranked(); len(scores) != 2 || server.Count("u_tower_card_used_count", "true") != 2 {
		t.Fatal("another reset changed the tower: ", scores)
	}
	if answer := reset(map[string]string{"Tower": "on"}); !strings.Contains(answer, "DLP") {
		t.Fatal("unexpected answer: ", answer)
	}

	if scores := ranked(); len(scores) != 1 || scores[1002] != 2001002 {
		t.Fatal("wrong ranking after the reset: ", scores)
	}
	fresh := top(player)
	tower, exist := fresh.UserModelDiff.UserTowerByTowerId.Get(towerId)
	if !exist || tower.ClearedFloor != 0 || tower.ReadFloor != 1 || len(fresh.UsedCards) != 0 || fresh.EachBonusLiveVoltage[20] != 0 || fresh.Order.Value != 0 {
		t.Fatalf("the tower was not reset: %+v, %+v", tower, fresh)
	}
	kept := top(other)
	if len(kept.UsedCards) != 1 || kept.UsedCards[0].UsedCount != 3 || kept.EachBonusLiveVoltage[20] != 2001002 || kept.Order.Value != 1 ||
		server.Count("u_tower", "user_id = 1002 AND cleared_floor = 20") != 1 {
		t.Fatalf("the other player lost something: %+v", kept)
	}

	// it can be played again from the first floor
	clearFloor := func(floorNo, liveDifficultyId, voltage int32) {
		t.Helper()
		started := struct {
			Live client.Live `json:"live"`
		}{}
		player.Call("/live/start", request.StartLiveRequest{LiveDifficultyId: liveDifficultyId, DeckId: 1,
			LiveTowerStatus: generic.NewNullable(client.LiveTowerStatus{TowerId: towerId, FloorNo: floorNo})}, &started)
		stats := generic.Dictionary[int32, client.LiveCardStat]{}
		stats.Set(100011001, client.LiveCardStat{CardMasterId: 100011001, AppealCount: 1})
		player.Call("/live/finish", request.FinishLiveRequest{LiveId: started.Live.LiveId, LiveFinishStatus: enum.LiveFinishStatusSucceeded,
			LiveScore: client.LiveScore{CurrentScore: voltage, TargetScore: started.Live.TowerLive.Value.TargetVoltage, CardStatDict: stats}}, nil)
	}
	clearFloor(1, 50013012, 200000)
	again := top(player)
	tower, _ = again.UserModelDiff.UserTowerByTowerId.Get(towerId)
	if tower.ClearedFloor != 1 || len(again.UsedCards) != 1 || again.UsedCards[0].UsedCount != 1 {
		t.Fatalf("the first floor was not cleared again: %+v, %+v", tower, again.UsedCards)
	}
	clearFloor(21, 50017008, 1900000)
	if scores := ranked(); len(scores) != 2 || scores[1001] != 1900000 || scores[1002] != 2001002 {
		t.Fatal("wrong ranking after playing again: ", scores)
	}
}
