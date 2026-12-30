package user_event_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverstate"
	"elichika/tests/gametest"
	"elichika/userdata"

	"strings"
	"testing"
)

const rankedPlayers = int32(1200)

// playerScore is the score of the player in this place, everyone has a different one.
func playerScore(place int32) int32 { return 1000000 - place }

func addRankedPlayers(server *gametest.Server) {
	server.T.Helper()
	liveId := gamedata.Instance.EventMining[miningEventId].TopStatus.EventMiningCompetitionMasterRows.Slice[0].LiveId
	insert := func(query, row string, argsOf func(userId, score int32) []any) {
		const batch = int32(200)
		for first := int32(1); first <= rankedPlayers; first += batch {
			args := []any{}
			for place := first; place < first+batch; place++ {
				args = append(args, argsOf(1000+place, playerScore(place))...)
			}
			server.Exec("INSERT INTO "+query+" VALUES "+strings.TrimSuffix(strings.Repeat(row+",", int(batch)), ","), args...)
		}
	}
	insert("u_event_marathon (user_id, event_master_id, event_point)", "(?, ?, ?)", func(userId, score int32) []any {
		return []any{userId, marathonEventId, score}
	})
	insert("u_event_mining (user_id, event_master_id, event_point)", "(?, ?, ?)", func(userId, score int32) []any {
		return []any{userId, miningEventId, score}
	})
	insert("u_event_mining_music_best_score (user_id, live_id, live_difficulty_id, score)", "(?, ?, 1, ?)", func(userId, score int32) []any {
		return []any{userId, liveId, score * 15} // the ranking has the average of the 15 best clears
	})
	// what the lists show of the players near the top, 1001 is a complete account
	for userId := int32(1002); userId < 1200; userId++ {
		server.Exec("INSERT INTO u_status (user_id, name, rank, recommend_card_master_id, emblem_id) VALUES (?, 'player', 1, 100011001, 10500521)", userId)
		server.Exec("INSERT INTO u_card (user_id, card_master_id, level, is_awakening_image, is_all_training_activated) VALUES (?, 100011001, 1, 0, 0)", userId)
	}
}

// The lists have 100 places, or 81 around the own one, and each reward group shows the score of its last place.
func TestEventRankingsShowEveryPlaceAndTheBorders(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	addRankedPlayers(server)
	checkScores := func(name string, scores []int32, count int32) {
		t.Helper()
		if int32(len(scores)) != count {
			t.Errorf("%s has %d places, want %d", name, len(scores), count)
			return
		}
		for i, score := range scores {
			if score != playerScore(int32(i+1)) {
				t.Errorf("%s has %d in place %d, want %d", name, score, i+1, playerScore(int32(i+1)))
				return
			}
		}
	}
	checkBorder := func(name string, place, points int32) {
		t.Helper()
		want := int32(0)
		if place != 0 && place <= rankedPlayers {
			want = playerScore(place)
		}
		if points != want {
			t.Errorf("%s has the border %d for place %d, want %d", name, points, place, want)
		}
	}

	userdata.ResetRankings()
	gametest.UseEventState(t, []serverstate.EventActive{runningEvent(marathonEventId, enum.EventType1Marathon)}, nil)
	marathon := response.FetchEventMarathonRankingResponse{}
	player.Call("/eventMarathonRanking/fetchEventMarathonRanking", map[string]any{"event_id": marathonEventId}, &marathon)
	top, around := []int32{}, []int32{}
	for _, cell := range marathon.TopRankingCells.Slice {
		top = append(top, cell.EventPoint)
	}
	for _, cell := range marathon.MyRankingCells.Slice {
		around = append(around, cell.EventPoint)
	}
	checkScores("the story event", top, 100)
	checkScores("the story event around the player", around, 81)
	for _, border := range marathon.RankingBorderInfo.Slice {
		checkBorder("the story event", border.RankingBorderMasterRow.LowerRank.Value, border.RankingBorderPoint)
	}

	gametest.UseEventState(t, []serverstate.EventActive{runningEvent(miningEventId, enum.EventType1Mining)}, nil)
	mining := response.FetchEventMiningRankingResponse{}
	player.Call("/eventMiningRanking/fetchEventMiningRanking", map[string]any{"event_id": miningEventId}, &mining)
	points, pointsAround, voltages, voltagesAround := []int32{}, []int32{}, []int32{}, []int32{}
	for _, cell := range mining.PointTopRankingCells.Slice {
		points = append(points, cell.EventPoint)
	}
	for _, cell := range mining.PointMyRankingCells.Slice {
		pointsAround = append(pointsAround, cell.EventPoint)
	}
	for _, cell := range mining.VoltageTopRankingCells.Slice {
		voltages = append(voltages, cell.EventPoint)
	}
	for _, cell := range mining.VoltageMyRankingCells.Slice {
		voltagesAround = append(voltagesAround, cell.EventPoint)
	}
	checkScores("the exchange event", points, 100)
	checkScores("the exchange event around the player", pointsAround, 81)
	checkScores("the voltage ranking", voltages, 100)
	checkScores("the voltage ranking around the player", voltagesAround, 81)
	for _, border := range mining.PointRankingBorderInfo.Slice {
		checkBorder("the exchange event", border.RankingBorderMasterRow.LowerRank.Value, border.RankingBorderPoint)
	}
	for _, border := range mining.VoltageRankingBorderInfo.Slice {
		checkBorder("the voltage ranking", border.RankingBorderMasterRow.LowerRank.Value, border.RankingBorderPoint)
	}
}
