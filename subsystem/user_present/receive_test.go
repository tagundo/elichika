package user_present_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/item"
	"elichika/subsystem/user_card"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_present"
	"elichika/tests/gametest"
	"elichika/userdata"

	"math"
	"testing"
)

const urCardMasterId = int32(400083003)

func fetch(player *gametest.Player) response.FetchPresentResponse {
	player.T.Helper()
	result := response.FetchPresentResponse{}
	player.Call("/present/fetch", nil, &result)
	return result
}

func receive(player *gametest.Player, ids ...int32) response.ReceivePresentResponse {
	player.T.Helper()
	result := response.ReceivePresentResponse{}
	player.Call("/present/receive", map[string]any{"ids": ids}, &result)
	return result
}

func TestCardPresentIsReceivedWhenItsReplacementIsFull(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) {
		card := user_card.GetUserCard(session, urCardMasterId)
		card.Grade = enum.CardMaxGrade
		user_card.UpdateUserCard(session, card)
		user_content.UpdateUserContent(session, item.SchoolIdolRadianceUR.Amount(math.MaxInt32))
		for _, content := range []client.Content{
			{ContentType: enum.ContentTypeCard, ContentId: urCardMasterId, ContentAmount: 1},
			item.SchoolIdolRadianceUR.Amount(10),
			item.SkipTicket.Amount(3),
		} {
			user_present.AddPresent(session, client.PresentItem{Content: content, PresentRouteType: enum.PresentRouteTypeAdminPresent})
		}
	})

	result := receive(player, 1, 2, 3)
	received := map[int32]int32{}
	for _, content := range result.ReceivedPresentItems.Slice {
		received[content.ContentType] += content.ContentAmount
	}
	if len(received) != 2 || received[enum.ContentTypeCard] != 1 || received[enum.ContentTypeLiveSkipTicket] != 3 {
		t.Error("the card and the skip tickets were not received: ", result.ReceivedPresentItems.Slice)
	}
	if result.CardGradeUpResult.Size() != 1 {
		t.Error("the result of the card is not shown")
	}
	if len(result.LimitExceededItems.Slice) != 1 || result.LimitExceededItems.Slice[0].Content != item.SchoolIdolRadianceUR.Amount(10) {
		t.Error("only the present that is over the limit must be reported: ", result.LimitExceededItems.Slice)
	}
	// what the card turned into waits in the present box, next to the present that was already there
	amounts := map[int32]int{}
	for _, present := range result.PresentItems.Slice {
		if present.Content.ContentType != item.SchoolIdolRadianceUR.ContentType || present.Content.ContentId != item.SchoolIdolRadianceUR.ContentId {
			t.Error("still in the present box: ", present)
		}
		amounts[present.Content.ContentAmount]++
	}
	if len(result.PresentItems.Slice) != 2 || amounts[10] != 1 || amounts[25] != 1 {
		t.Error("unexpected present box: ", result.PresentItems.Slice)
	}
}
