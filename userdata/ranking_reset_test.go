package userdata_test

import (
	"elichika/subsystem/user_tower"
	"elichika/subsystem/voltage_ranking"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

const rankedLiveDifficultyId = int32(10001101)

func setVoltage(session *userdata.Session, score int32) {
	voltage_ranking.SetVoltageRanking(session, voltage_ranking.UserVoltageRanking{
		UserId: session.UserId, LiveDifficultyId: rankedLiveDifficultyId, VoltagePoint: score,
	})
}

func voltageRanking(player *gametest.Player) map[int32]int32 {
	player.T.Helper()
	result := struct {
		Cells []struct {
			VoltagePoint int32 `json:"voltage_point"`
			User         struct {
				UserId int32 `json:"user_id"`
			} `json:"voltage_ranking_user"`
		} `json:"voltage_ranking_cells"`
	}{}
	player.Call("/voltageRanking/getVoltageRanking", map[string]any{"live_difficulty_id": rankedLiveDifficultyId}, &result)
	scores := map[int32]int32{}
	for _, cell := range result.Cells {
		scores[cell.User.UserId] = cell.VoltagePoint
	}
	return scores
}

func TestRankingOfAFailedRequestIsDropped(t *testing.T) {
	server := gametest.NewServer(t)
	userdata.ResetRankings()
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) { setVoltage(session, 100) })
	session := player.Session()
	setVoltage(session, 999999)
	session.Close() // the request failed after the score was set
	if scores := voltageRanking(player); len(scores) != 1 || scores[1001] != 100 {
		t.Fatal("the ranking has a score that was never saved: ", scores)
	}
}

func TestRankingsStillOpenAfterAnAccountIsDeleted(t *testing.T) {
	server := gametest.NewServer(t)
	userdata.ResetRankings()
	player, deleted := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	for _, each := range []*gametest.Player{player, deleted} {
		each.Update(func(session *userdata.Session) { setVoltage(session, each.UserId) })
		server.Exec("INSERT INTO u_tower_voltage_ranking_score (user_id, tower_id, floor_no, voltage) VALUES (?, 33041, 21, 1000)", each.UserId)
	}
	fetchTower := func() { player.Call("/towerRanking/fetchTowerRanking", map[string]any{"tower_id": 33041}, nil) }
	fetchTower()
	if scores := voltageRanking(player); len(scores) != 2 {
		t.Fatal("unexpected ranking: ", scores)
	}
	if _, err := userdata.DeleteAccount(server.Engine, 1002, t.TempDir(), time.Now()); err != nil {
		t.Fatal(err)
	}
	if scores := voltageRanking(player); len(scores) != 1 || scores[1001] != 1001 {
		t.Fatal("unexpected ranking after the deletion: ", scores)
	}
	fetchTower()
	session := player.Session()
	defer session.Close()
	if _, ranked := user_tower.GetRankingByTowerId(session, 33041).RankOf(1002); ranked {
		t.Fatal("the deleted account is still ranked")
	}
}
