package user_tower_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const (
	towerId    = int32(33041)
	bonusFloor = int32(21)
)

// addRankedPlayer stores only what the ranking shows of another player.
func addRankedPlayer(server *gametest.Server, userId, voltage int32) {
	server.T.Helper()
	server.Exec("INSERT INTO u_status (user_id, name, rank, recommend_card_master_id, emblem_id) VALUES (?, 'player', 1, 100011001, 10500521)", userId)
	server.Exec("INSERT INTO u_card (user_id, card_master_id, level, is_awakening_image, is_all_training_activated) VALUES (?, 100011001, 1, 0, 0)", userId)
	addTowerScore(server, userId, voltage)
}

func addTowerScore(server *gametest.Server, userId, voltage int32) {
	server.T.Helper()
	server.Exec("INSERT INTO u_tower_voltage_ranking_score (user_id, tower_id, floor_no, voltage) VALUES (?, ?, ?, ?)", userId, towerId, bonusFloor, voltage)
}

func checkCells(t *testing.T, name string, cells []client.TowerRankingCell, voltages map[int32]int32, firstRank, count int) {
	t.Helper()
	if len(cells) != count {
		t.Fatalf("%s shows %d players instead of %d", name, len(cells), count)
	}
	for i, cell := range cells {
		userId := cell.TowerRankingUser.UserId
		if cell.SumVoltage != voltages[userId] {
			t.Fatalf("%s shows %d for player %d who has %d", name, cell.SumVoltage, userId, voltages[userId])
		}
		order, before := int32(1), 1
		for otherId, voltage := range voltages {
			if voltage > cell.SumVoltage {
				order++
				before++
			} else if voltage == cell.SumVoltage && otherId < userId {
				before++
			}
		}
		if before != firstRank+i {
			t.Fatalf("%s shows place %d at row %d, which must be place %d", name, before, i, firstRank+i)
		}
		if cell.Order != order {
			t.Fatalf("%s shows order %d for place %d, which must be %d", name, cell.Order, before, order)
		}
	}
}

func TestTowerRankingWithMoreThanAHundredPlayers(t *testing.T) {
	server := gametest.NewServer(t)
	userdata.ResetRankings()
	player := server.NewPlayer(1001, "en")
	voltages := map[int32]int32{}
	for i := int32(1); i <= 250; i++ {
		userId := 2000 + i
		voltages[userId] = 1000000 - i/3*100 // three players share every score
	}
	voltages[1001] = voltages[2129] + 1
	for userId, voltage := range voltages {
		if userId == player.UserId {
			addTowerScore(server, userId, voltage)
		} else {
			addRankedPlayer(server, userId, voltage)
		}
	}
	ranking := response.FetchTowerRankingResponse{}
	player.Call("/towerRanking/fetchTowerRanking", map[string]any{"tower_id": towerId}, &ranking)
	if ranking.MyOrder.Value != 129 {
		t.Fatal("unexpected own order: ", ranking.MyOrder.Value)
	}
	checkCells(t, "the top ranking", ranking.TopRankingCells.Slice, voltages, 1, 100)
	// place 29 has the same score as the places 27 and 28, which are not in this list
	checkCells(t, "the ranking around the player", ranking.MyRankingCells.Slice, voltages, 29, 200)
}
