package voltage_ranking_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/subsystem/voltage_ranking"
	"elichika/tests/gametest"
	"elichika/userdata"
	"elichika/userdata/database"

	"encoding/json"
	"fmt"
	"path/filepath"
	"reflect"
	"strings"
	"testing"

	"xorm.io/xorm"
)

const (
	rankedSong = int32(10001101)
	otherSong  = int32(10001201)
	rivalDeck  = `{"deck":{"card_ids":[100011001]}}`
)

func query(t *testing.T, engine *xorm.Engine, sql string, args ...any) []map[string]string {
	t.Helper()
	rows, err := engine.QueryString(append([]any{sql}, args...)...)
	if err != nil {
		t.Fatal(err)
	}
	return rows
}

// addRival adds a player who only has what the ranking shows, and a record with a deck.
func addRival(server *gametest.Server, userId, voltage int32) {
	server.T.Helper()
	server.Exec("INSERT INTO u_status (user_id, name, rank, recommend_card_master_id, emblem_id) VALUES (?, 'rival', 1, 100011001, 10500521)", userId)
	server.Exec("INSERT INTO u_card (user_id, card_master_id, level, is_awakening_image, is_all_training_activated) VALUES (?, 100011001, 1, 0, 0)", userId)
	for _, songId := range []int32{rankedSong, otherSong} {
		server.Exec("INSERT INTO u_voltage_ranking (user_id, live_difficulty_id, voltage_point, deck_detail) VALUES (?, ?, ?, ?)", userId, songId, voltage, rivalDeck)
	}
}

func playSong(player *gametest.Player, score int32) {
	player.T.Helper()
	started := struct {
		Live client.Live `json:"live"`
	}{}
	player.Call("/live/start", request.StartLiveRequest{LiveDifficultyId: rankedSong, DeckId: 1}, &started)
	finish := request.FinishLiveRequest{
		LiveId:           started.Live.LiveId,
		LiveFinishStatus: enum.LiveFinishStatusSucceeded,
		LiveScore:        client.LiveScore{CurrentScore: score},
	}
	for _, note := range started.Live.LiveStage.LiveNotes.Slice {
		finish.LiveScore.ResultDict.Set(note.Id, client.LiveNoteScore{JudgeType: enum.JudgeTypeGreat})
	}
	player.Call("/live/finish", finish, nil)
}

func shownRanking(player *gametest.Player) []client.VoltageRankingCell {
	player.T.Helper()
	ranking := response.GetVoltageRankingResponse{}
	player.Call("/voltageRanking/getVoltageRanking", map[string]any{"live_difficulty_id": rankedSong}, &ranking)
	return ranking.VoltageRankingCells.Slice
}

func shownDeck(player *gametest.Player, userId int32) client.OtherUserDeckDetail {
	player.T.Helper()
	deck := response.GetVoltageRankingDeckResponse{}
	player.Call("/voltageRanking/getVoltageRankingDeck", map[string]any{"live_difficulty_id": rankedSong, "user_id": userId}, &deck)
	return deck.DeckDetail
}

func hasDeck(server *gametest.Server, userId, songId int32) bool {
	server.T.Helper()
	return server.Count("u_voltage_ranking", "user_id = ? AND live_difficulty_id = ? AND deck_detail IS NOT NULL", userId, songId) == 1
}

func TestOnlyTheShownPlacesKeepTheirDeck(t *testing.T) {
	server := gametest.NewServer(t)
	low, high := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	userdata.ResetRankings()
	// an existing server: 53 records with decks, and three players share the places 49 to 51
	scores := map[int32]int32{}
	for i := int32(1); i <= 53; i++ {
		scores[2000+i] = 100000 - i*100
	}
	scores[2049], scores[2050], scores[2051] = 95000, 95000, 95000
	for userId, score := range scores {
		addRival(server, userId, score)
	}

	playSong(low, 50) // the last place
	scores[1001] = 50
	expectDecks := func(hidden ...int32) {
		t.Helper()
		isHidden := map[int32]bool{}
		for _, userId := range hidden {
			isHidden[userId] = true
		}
		stored := query(t, server.Engine, "SELECT user_id, voltage_point, deck_detail FROM u_voltage_ranking WHERE live_difficulty_id = ?", rankedSong)
		if len(stored) != len(scores) {
			t.Errorf("%d records instead of %d", len(stored), len(scores))
		}
		for userId, score := range scores {
			if server.Count("u_voltage_ranking", "live_difficulty_id = ? AND user_id = ? AND voltage_point = ?", rankedSong, userId, score) != 1 {
				t.Errorf("player %d lost the score %d", userId, score)
			}
			if hasDeck(server, userId, rankedSong) == isHidden[userId] {
				t.Errorf("player %d: hidden %t, but the deck is stored: %t", userId, isHidden[userId], isHidden[userId])
			}
			if userId > 2000 && !isHidden[userId] && server.Count("u_voltage_ranking", "live_difficulty_id = ? AND user_id = ? AND deck_detail = ?", rankedSong, userId, rivalDeck) != 1 {
				t.Errorf("the deck of player %d changed", userId)
			}
		}
		cells := shownRanking(low)
		if len(cells) != 50 {
			t.Fatalf("the ranking has %d places", len(cells))
		}
		for _, cell := range cells {
			if isHidden[cell.VoltageRankingUser.UserId] {
				t.Errorf("player %d on place %d has no deck", cell.VoltageRankingUser.UserId, cell.Order)
			}
		}
	}
	expectDecks(2051, 2052, 2053, 1001)

	playSong(high, 97050) // place 30
	scores[1002] = 97050
	expectDecks(2050, 2051, 2052, 2053, 1001)
	if count := server.Count("u_voltage_ranking", "live_difficulty_id = ? AND deck_detail = ?", otherSong, rivalDeck); count != 53 {
		t.Errorf("only %d records of another song still have their deck", count)
	}

	// accounts above are deleted: the player moves up and shows the deck of the present
	server.Exec("DELETE FROM u_voltage_ranking WHERE live_difficulty_id = ? AND user_id > 2000 AND user_id <= 2010", rankedSong)
	userdata.ResetRankings()
	cells := shownRanking(high)
	if last := cells[len(cells)-1]; len(cells) != 45 || last.VoltageRankingUser.UserId != 1001 {
		t.Fatalf("%d places, the last one is %+v", len(cells), last)
	}
	if deck := shownDeck(high, 1001); deck.Deck.Cards.Size() != 9 || deck.Deck.Parties.Size() != 3 {
		t.Errorf("the deck of the player who moved up is %+v", deck)
	}
	if deck := shownDeck(high, 2050); deck.Deck.Cards.Size() != 0 {
		t.Errorf("a player without cards shows %+v", deck)
	}
}

func TestDeckOfTheMomentLooksLikeTheStoredOne(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	viewer := server.NewPlayer(1002, "en")
	userdata.ResetRankings()
	server.Exec("INSERT INTO u_accessory (user_id, user_accessory_id, accessory_master_id, level, exp, grade, attribute, passive_skill_1_id, passive_skill_1_level, passive_skill_2_id, passive_skill_2_level, is_lock, is_new, acquired_at) VALUES (1001, 77, 101001001, 5, 0, 1, 1, '10000001', '2', 'null', 'null', 0, 0, 1)")
	server.Exec("UPDATE u_live_party SET user_accessory_id_2 = '77' WHERE user_id = 1001 AND party_id = 102")
	server.Exec("UPDATE u_member SET love_level = 12 WHERE user_id = 1001 AND member_master_id = 3")
	playSong(player, 1000)
	text := func(deck client.OtherUserDeckDetail) string {
		contents, err := json.Marshal(deck)
		if err != nil {
			t.Fatal(err)
		}
		return string(contents)
	}
	stored := shownDeck(viewer, 1001)
	if stored.Deck.Parties.Size() != 3 || stored.Deck.Parties.Slice[1].Accessories.Size() != 1 {
		t.Fatalf("the record has the parties %+v", stored.Deck.Parties)
	}
	server.Exec("UPDATE u_voltage_ranking SET deck_detail = NULL")
	if current := shownDeck(viewer, 1001); text(current) != text(stored) {
		t.Errorf("the deck without a stored one is %s instead of %s", text(current), text(stored))
	}

	// the deck that was used for the song counts, also when another one is used now
	player.Update(func(session *userdata.Session) { session.UserStatus.LatestLiveDeckId = 2 })
	if current := shownDeck(viewer, 1001); !reflect.DeepEqual(current.Deck.CardIds, stored.Deck.CardIds) {
		t.Errorf("the cards are %v instead of %v", current.Deck.CardIds, stored.Deck.CardIds)
	}
	// without it, or when one of its cards does not exist any more, it is the latest deck
	latest := client.UserLiveDeck{}
	if _, err := server.Engine.Table("u_live_deck").Where("user_id = 1001 AND user_live_deck_id = 2").Get(&latest); err != nil {
		t.Fatal(err)
	}
	for name, change := range map[string]string{
		"unknown card": "UPDATE u_last_play_live_difficulty_deck SET card_with_suit_dict = replace(card_with_suit_dict, '100031001', '999999999')",
		"no last deck": "DELETE FROM u_last_play_live_difficulty_deck",
	} {
		server.Exec(change)
		current := shownDeck(viewer, 1001)
		if cards := current.Deck.CardIds.Slice; len(cards) != 9 || cards[0] != latest.CardMasterId1.Value || cards[8] != latest.CardMasterId9.Value ||
			cards[0] == stored.Deck.CardIds.Slice[0] {
			t.Errorf("%s: the cards are %v instead of the ones of the latest deck", name, cards)
		}
	}
	// an accessory can be used up since then
	server.Exec("DELETE FROM u_accessory WHERE user_id = 1001")
	shownDeck(viewer, 1001)
}

func TestExistingRecordsStayWhenTheIndexIsAdded(t *testing.T) {
	engine, err := xorm.NewEngine("sqlite", filepath.Join(t.TempDir(), "userdata.db"))
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	engine.SetMaxOpenConns(1)
	session := engine.NewSession()
	database.InitTable(session, "u_voltage_ranking", database.UserDataTableNameToInterface["u_voltage_ranking"])
	session.Close()
	for userId := 1; userId <= 60; userId++ {
		if _, err := engine.Exec("INSERT INTO u_voltage_ranking VALUES (?, ?, ?, ?)", userId, rankedSong, 1000-userId, rivalDeck); err != nil {
			t.Fatal(err)
		}
	}
	const all = "SELECT rowid, * FROM u_voltage_ranking NOT INDEXED"
	before := query(t, engine, all)
	for start := 0; start < 2; start++ {
		database.InitTables(engine)
		if !reflect.DeepEqual(before, query(t, engine, all)) {
			t.Fatal("the records changed when the server started")
		}
	}
	plan := fmt.Sprint(query(t, engine, "EXPLAIN QUERY PLAN SELECT user_id, voltage_point FROM u_voltage_ranking WHERE live_difficulty_id = 1 ORDER BY voltage_point DESC, user_id LIMIT 50"))
	if !strings.Contains(plan, "USING COVERING INDEX i_u_voltage_ranking") || strings.Contains(plan, "TEMP B-TREE") {
		t.Error("the ranking of a song reads or sorts more than its places: ", plan)
	}
	if voltage_ranking.VoltageRankingLimit != 50 {
		t.Error("the ranking has another size than its decks")
	}
}
