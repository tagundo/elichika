package user_event_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/serverstate"
	"elichika/subsystem/user_event/mining"
	"elichika/tests/gametest"
	"elichika/userdata"

	"slices"
	"testing"
)

func TestVoltageRankingOfVeryHighScores(t *testing.T) {
	server := gametest.NewServer(t)
	best, other := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	gametest.UseEventState(t, []serverstate.EventActive{runningEvent(miningEventId, enum.EventType1Mining)}, nil)
	userdata.ResetRankings()
	clearSongs := func(player *gametest.Player, voltage int32) {
		player.Update(func(session *userdata.Session) {
			topStatus := &session.Gamedata.EventMining[miningEventId].TopStatus
			for _, song := range topStatus.EventMiningCompetitionMasterRows.Slice {
				for i := int32(0); i < topStatus.SelectionAmount; i++ {
					mining.TrackClearVoltage(session, session.Gamedata.Live[song.LiveId].LiveDifficulties[0], voltage)
				}
			}
		})
	}
	clearSongs(best, 150000000) // 15 of them are more than an int32 can hold
	clearSongs(other, 1000000)

	requireRanking := func() {
		t.Helper()
		ranking := response.FetchEventMiningRankingResponse{}
		best.Call("/eventMiningRanking/fetchEventMiningRanking", map[string]any{"event_id": miningEventId}, &ranking)
		got := [][2]int32{}
		for _, cell := range ranking.VoltageTopRankingCells.Slice {
			got = append(got, [2]int32{cell.EventMiningRankingUser.UserId, cell.EventPoint})
		}
		if want := [][2]int32{{1001, 150000000}, {1002, 1000000}}; !slices.Equal(got, want) {
			t.Fatalf("the voltage ranking is %v, want %v", got, want)
		}
	}
	requireRanking()
	userdata.ResetRankings() // it is built again from the stored scores
	requireRanking()
}
