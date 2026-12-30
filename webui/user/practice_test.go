package user_test

import (
	"elichika/tests/gametest"

	"net/http"
	"testing"
)

// Older versions counted cells that were activated twice, so a card with every cell was never complete.
func TestPracticeMarksAFullCardAsComplete(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	practice := func() {
		t.Helper()
		if status, _ := webuiPost(player, player.URL()+"/webui/user/builder/practice_cards", map[string]string{"filter": "1"}); status != http.StatusOK { // Honoka
			t.Fatalf("HTTP %d", status)
		}
	}
	const card = "user_id = 1001 AND card_master_id = 100011001"
	practice()
	if server.Count("u_card", card+" AND is_all_training_activated = 1") != 1 {
		t.Fatal("the card was not practiced")
	}
	cells := server.Count("u_card_training_tree_cell", card)
	server.Exec("UPDATE u_card SET is_all_training_activated = 0, training_activated_cell_count = training_activated_cell_count + 1 WHERE " + card)
	practice()
	if server.Count("u_card", card+" AND is_all_training_activated = 1") != 1 {
		t.Fatal("the card is still not complete")
	}
	if after := server.Count("u_card_training_tree_cell", card); after != cells {
		t.Fatalf("%d cells became %d", cells, after)
	}
}
