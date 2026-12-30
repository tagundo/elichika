package user_live_test

import (
	"elichika/client"
	"elichika/tests/gametest"
	"elichika/userdata"

	"slices"
	"testing"
)

// towerScores returns the total voltage of every ranked player.
func towerScores(player *gametest.Player) map[int32]int32 {
	player.T.Helper()
	result := struct {
		Cells []client.TowerRankingCell `json:"top_ranking_cells"`
	}{}
	player.Call("/towerRanking/fetchTowerRanking", map[string]any{"tower_id": towerId}, &result)
	scores := map[int32]int32{}
	for _, cell := range result.Cells {
		scores[cell.TowerRankingUser.UserId] = cell.SumVoltage
	}
	return scores
}

func bonusVoltage(player *gametest.Player) []int32 {
	player.T.Helper()
	result := struct {
		EachBonusLiveVoltage []int32 `json:"each_bonus_live_voltage"`
	}{}
	player.Call("/tower/fetchTowerTop", map[string]any{"tower_id": towerId}, &result)
	return result.EachBonusLiveVoltage[20:]
}

func TestBonusFloorScoresBelongToTheirPlayer(t *testing.T) {
	server := gametest.NewServer(t)
	userdata.ResetRankings()
	first, second := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	// a score that was saved without its player, no account can own it
	server.Exec("INSERT INTO u_tower_voltage_ranking_score (user_id, tower_id, floor_no, voltage) VALUES (0, ?, 21, 9000000)", towerId)

	clearFloor(first, 21, 2000000)
	clearFloor(second, 21, 1900000)
	clearFloor(first, 21, 2500000)
	clearFloor(second, 21, 1850000) // lower than the best score of the player
	clearFloor(first, 22, 1200000)

	if voltage := bonusVoltage(first); !slices.Equal(voltage, []int32{2500000, 1200000, 0}) {
		t.Fatal("wrong best scores of the first player: ", voltage)
	}
	if voltage := bonusVoltage(second); !slices.Equal(voltage, []int32{1900000, 0, 0}) {
		t.Fatal("wrong best scores of the second player: ", voltage)
	}
	for _, built := range []string{"while playing", "from the database"} {
		if scores := towerScores(second); len(scores) != 2 || scores[1001] != 3700000 || scores[1002] != 1900000 {
			t.Fatalf("wrong ranking built %s: %v", built, scores)
		}
		userdata.ResetRankings()
	}
	if server.Count("u_tower_voltage_ranking_score", "user_id = 0 AND voltage = 9000000") != 1 {
		t.Fatal("the score without a player was changed")
	}
}

func setTowerFloors(player *gametest.Player, clearedFloor, readFloor int32) {
	player.T.Helper()
	player.Exec("DELETE FROM u_tower WHERE user_id = ?", player.UserId)
	player.Exec("INSERT INTO u_tower (user_id, tower_id, cleared_floor, read_floor, voltage) VALUES (?, ?, ?, ?, 0)",
		player.UserId, towerId, clearedFloor, readFloor)
}

func readFloor(player *gametest.Player) int32 {
	player.T.Helper()
	tower := client.UserTower{}
	exist, err := player.Engine.Table("u_tower").Where("user_id = ? AND tower_id = ?", player.UserId, towerId).Get(&tower)
	if err != nil || !exist {
		player.T.Fatal("no tower: ", err)
	}
	return tower.ReadFloor
}

func TestStartingABonusFloorKeepsTheOthersOpen(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	openTower := func() { player.Call("/tower/fetchTowerTop", map[string]any{"tower_id": towerId}, nil) }

	setTowerFloors(player, 20, 20)
	openTower()
	if floor := readFloor(player); floor != 23 {
		t.Fatal("clearing the last normal floor must open all bonus floors, but not floors after ", floor)
	}
	startFloor(player, 21)
	if floor := readFloor(player); floor != 23 {
		t.Fatal("starting floor 21 closed the floors after ", floor)
	}

	// accounts that already lost bonus floors
	for _, floor := range []int32{21, 22} {
		setTowerFloors(player, 20, floor)
		openTower()
		if opened := readFloor(player); opened != 23 {
			t.Fatalf("the tower was open up to floor %d and is now open up to %d", floor, opened)
		}
	}

	// normal floors are still opened one by one
	setTowerFloors(player, 18, 18)
	openTower()
	if floor := readFloor(player); floor != 19 {
		t.Fatal("unexpected open floor: ", floor)
	}
	openTower()
	if floor := readFloor(player); floor != 19 {
		t.Fatal("opening the tower again opened floor ", floor)
	}
	startFloor(player, 20)
	if floor := readFloor(player); floor != 20 {
		t.Fatal("starting the next floor must open it, but the open floor is ", floor)
	}
}
