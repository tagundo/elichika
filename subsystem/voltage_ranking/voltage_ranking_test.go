package voltage_ranking_test

import (
	"elichika/client/response"
	"elichika/subsystem/voltage_ranking"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

func TestRankingDeckIsTheOneOfTheCurrentRecord(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	for score, name := range []string{"first deck", "better deck"} {
		player.Update(func(session *userdata.Session) {
			record := voltage_ranking.UserVoltageRanking{UserId: 1001, LiveDifficultyId: 10001101, VoltagePoint: int32(score + 1)}
			record.DeckDetail.Deck.Name.DotUnderText = name
			record.DeckDetail.Deck.CardIds.Append(100011001)
			voltage_ranking.SetVoltageRanking(session, record)
		})
		result := struct {
			DeckDetail struct {
				Deck struct {
					Name struct {
						Text string `json:"dot_under_text"`
					} `json:"name"`
				} `json:"deck"`
			} `json:"deck_detail"`
		}{}
		player.Call("/voltageRanking/getVoltageRankingDeck", map[string]any{"live_difficulty_id": 10001101, "user_id": 1001}, &result)
		if result.DeckDetail.Deck.Name.Text != name {
			t.Fatalf("got the deck %q instead of %q", result.DeckDetail.Deck.Name.Text, name)
		}
	}
}

func TestRankingShowsAllFiftyPlaces(t *testing.T) {
	const songId = 10001101
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	userdata.ResetRankings()
	for place := 1; place <= 60; place++ {
		server.Exec("INSERT INTO u_voltage_ranking (user_id, live_difficulty_id, voltage_point) VALUES (?, ?, ?)", 1000+place, songId, 1000-place)
		if place > 1 {
			server.Exec("INSERT INTO u_status (user_id, name, rank, recommend_card_master_id, emblem_id) VALUES (?, 'player', 1, 100011001, 10500521)", 1000+place)
			server.Exec("INSERT INTO u_card (user_id, card_master_id, level, is_awakening_image, is_all_training_activated) VALUES (?, 100011001, 1, 0, 0)", 1000+place)
		}
	}
	ranking := response.GetVoltageRankingResponse{}
	player.Call("/voltageRanking/getVoltageRanking", map[string]any{"live_difficulty_id": songId}, &ranking)
	cells := ranking.VoltageRankingCells.Slice
	if len(cells) != 50 || cells[49].Order != 50 || cells[49].VoltagePoint != 950 {
		t.Fatalf("the ranking has %d places: %+v", len(cells), cells[len(cells)-1])
	}
}
