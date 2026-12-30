package member_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/locale"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_member"
	"elichika/tests/gametest"
	"elichika/userdata"

	"slices"
	"testing"
)

const memberId = int32(1)

// the first two boards of the member
var openTiles = []int32{1001, 2001, 3001, 4001, 5001, 11001, 12001, 13001, 14001, 15001}

func tiles(cellIds ...int32) generic.Array[int32] {
	return generic.Array[int32]{Slice: slices.Clone(cellIds)}
}

func storedTiles(server *gametest.Server, memberId int32) []int32 {
	server.T.Helper()
	panel := client.MemberLovePanel{}
	if _, err := server.Engine.Table("u_member_love_panel").Where("user_id = 1001 AND member_id = ?", memberId).Get(&panel); err != nil {
		server.T.Fatal(err)
	}
	return panel.MemberLovePanelCellIds.Slice
}

func openTile(player *gametest.Player, memberId int32, cellIds ...int32) []int32 {
	player.T.Helper()
	cell := locale.Locales[player.Language].Gamedata.MemberLovePanelCell[cellIds[0]]
	resp := response.OpenMemberLovePanelResponse{}
	player.Call("/member/openMemberLovePanel", request.OpenMemberLovePanelRequest{
		MemberId: memberId, MemberLovePanelId: *cell.MemberLovePanelMasterId, MemberLovePanelCellIds: tiles(cellIds...),
	}, &resp)
	if resp.MemberLovePanels.Size() != 1 {
		player.T.Fatalf("%d boards in the response", resp.MemberLovePanels.Size())
	}
	return resp.MemberLovePanels.Slice[0].MemberLovePanelCellIds.Slice
}

// The game can still show a tile as closed after the WebUI opened it.
func TestOpenTileIsNotOpenedAgain(t *testing.T) {
	gametest.UseResourceConfig(t, "original")
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	cells := locale.Locales["en"].Gamedata.MemberLovePanelCell
	const newTile = int32(21001)
	player.Update(func(session *userdata.Session) {
		user_member.UpdateMemberLovePanel(session, client.MemberLovePanel{MemberId: memberId, MemberLovePanelCellIds: tiles(openTiles...)})
		// an item is only stored once its amount changes
		for _, cellId := range []int32{openTiles[0], openTiles[9], newTile} {
			for _, resource := range cells[cellId].Resources {
				user_content.AddContent(session, resource)
			}
		}
	})
	items := func() map[client.Content]int32 {
		t.Helper()
		contents := []client.Content{}
		if err := server.Engine.Table("u_content").Where("user_id = 1001").Find(&contents); err != nil {
			t.Fatal(err)
		}
		result := map[client.Content]int32{}
		for _, content := range contents {
			result[content.Amount(0)] = content.ContentAmount
		}
		return result
	}
	expected := items()
	expect := func(shown, open []int32) {
		t.Helper()
		if !slices.Equal(shown, open) || !slices.Equal(storedTiles(server, memberId), open) {
			t.Fatalf("shown %v, stored %v, expected %v", shown, storedTiles(server, memberId), open)
		}
		for content, amount := range items() {
			if amount != expected[content] {
				t.Errorf("%d left of item %+v, expected %d", amount, content, expected[content])
			}
		}
	}

	expect(openTile(player, memberId, openTiles[0]), openTiles)
	if server.Count("u_info_trigger_basic", "user_id = 1001 AND info_trigger_type = ?", enum.InfoTriggerTypeMemberLovePanelNew) != 0 {
		t.Error("a new board was announced")
	}

	paid := 0
	for _, resource := range cells[newTile].Resources {
		if _, exist := expected[resource.Amount(0)]; exist {
			expected[resource.Amount(0)] -= resource.ContentAmount
			paid++
		}
	}
	if paid == 0 {
		t.Fatal("the new tile must cost items")
	}
	expect(openTile(player, memberId, openTiles[9], newTile, newTile), append(slices.Clone(openTiles), newTile))
}

func TestBoardWithDuplicateTilesIsKept(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) {
		user_member.UpdateMemberLovePanel(session, client.MemberLovePanel{
			MemberId: memberId, MemberLovePanelCellIds: tiles(2001, 1001, 2001, 3001, 3001, 3001),
		})
	})
	if stored := storedTiles(server, memberId); !slices.Equal(stored, []int32{1001, 2001, 3001}) {
		t.Fatal("unexpected tiles: ", stored)
	}
}
