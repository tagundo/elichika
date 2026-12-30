package user_present_test

import (
	"elichika/client"
	"elichika/enum"
	"elichika/item"
	"elichika/subsystem/user_present"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

func TestReceivingKeepsOnlyTheHistoryThatCanBeShown(t *testing.T) {
	const oldItems = user_present.PresentsPerPageCount + 50
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	server.NewPlayer(1002, "en")
	for _, userId := range []int32{1001, 1002} {
		// history_created_at goes from 1 to oldItems
		server.Exec(`INSERT INTO u_present_history_item (user_id, content_type, content_id, content_amount, present_route_type,
			present_route_id, param_server, param_client, history_created_at)
			WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < ?)
			SELECT ?, 28, 16001, i, 2, 'null', 'null', 'null', i FROM n`, oldItems, userId)
	}
	player.Update(func(session *userdata.Session) {
		for i := int32(1); i <= 2; i++ {
			user_present.AddPresent(session, client.PresentItem{Content: item.SkipTicket.Amount(1000 + i), PresentRouteType: enum.PresentRouteTypeAdminPresent})
		}
	})

	shown := receive(player, 1, 2).PresentHistoryItems.Slice
	if len(shown) != user_present.PresentsPerPageCount || shown[0].Content.ContentAmount <= 1000 || shown[1].Content.ContentAmount <= 1000 {
		t.Fatalf("%d history items are shown, the first is %+v", len(shown), shown[0])
	}
	if count := server.Count("u_present_history_item", "user_id = 1001"); count != user_present.PresentsPerPageCount {
		t.Errorf("%d history items are stored", count)
	}
	// 2 new ones and the newest 198 old ones
	if count := server.Count("u_present_history_item", "user_id = 1001 AND content_amount > ?", oldItems-198); count != user_present.PresentsPerPageCount {
		t.Errorf("%d of the newest history items are stored", count)
	}
	if count := server.Count("u_present_history_item", "user_id = 1002"); count != oldItems {
		t.Errorf("the other player has %d history items instead of %d", count, oldItems)
	}
	// account files are read with this, it fails if it doesn't understand an index
	tables, err := server.Engine.DBMetas()
	if err != nil {
		t.Fatal(err)
	}
	for _, table := range tables {
		if table.Name == "u_present_history_item" && len(table.Indexes) != 1 {
			t.Error("the history has no index: ", table.Indexes)
		}
	}
}
