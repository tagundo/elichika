package user_live_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/enum"
	"elichika/generic"
	"elichika/tests/gametest"

	"reflect"
)

const deckId = int32(1)

// deckCards returns the cards of the deck in the order of their positions.
func deckCards(player *gametest.Player) []int32 {
	player.T.Helper()
	deck := client.UserLiveDeck{}
	exist, err := player.Engine.Table("u_live_deck").Where("user_id = ? AND user_live_deck_id = ?", player.UserId, deckId).Get(&deck)
	if err != nil || !exist {
		player.T.Fatal("no deck: ", err)
	}
	cards := []int32{}
	for position := 1; position <= 9; position++ {
		cards = append(cards, reflect.ValueOf(deck).Field(1+position).Interface().(generic.Nullable[int32]).Value)
	}
	return cards
}

// cardStats is what the client reports about the cards of the deck, with the card ids as keys.
func cardStats(player *gametest.Player) generic.Dictionary[int32, client.LiveCardStat] {
	player.T.Helper()
	stats := generic.Dictionary[int32, client.LiveCardStat]{}
	for _, cardMasterId := range deckCards(player) {
		stats.Set(cardMasterId, client.LiveCardStat{CardMasterId: cardMasterId, AppealCount: 1})
	}
	return stats
}

func startLive(player *gametest.Player, start request.StartLiveRequest) client.Live {
	player.T.Helper()
	start.DeckId = deckId
	started := struct {
		Live client.Live `json:"live"`
	}{}
	player.Call("/live/start", start, &started)
	return started.Live
}

func finishRequest(live client.Live, score, target int32, stats generic.Dictionary[int32, client.LiveCardStat]) request.FinishLiveRequest {
	finish := request.FinishLiveRequest{
		LiveId:           live.LiveId,
		LiveFinishStatus: enum.LiveFinishStatusSucceeded,
		LiveScore:        client.LiveScore{CurrentScore: score, TargetScore: target, CardStatDict: stats},
	}
	for _, note := range live.LiveStage.LiveNotes.Slice {
		finish.LiveScore.ResultDict.Set(note.Id, client.LiveNoteScore{JudgeType: enum.JudgeTypeGreat})
	}
	return finish
}

const towerId = int32(33041)

// The last normal floor and the three bonus floors of the tower.
var floorLiveDifficultyIds = map[int32]int32{20: 51049012, 21: 50017008, 22: 51081004, 23: 52062006}

func startFloor(player *gametest.Player, floorNo int32) client.Live {
	player.T.Helper()
	return startLive(player, request.StartLiveRequest{
		LiveDifficultyId: floorLiveDifficultyIds[floorNo],
		LiveTowerStatus:  generic.NewNullable(client.LiveTowerStatus{TowerId: towerId, FloorNo: floorNo}),
	})
}

func clearFloor(player *gametest.Player, floorNo, voltage int32) {
	player.T.Helper()
	live := startFloor(player, floorNo)
	player.Call("/live/finish", finishRequest(live, voltage, live.TowerLive.Value.TargetVoltage, cardStats(player)), nil)
}
