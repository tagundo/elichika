package user_gacha_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/item"
	"elichika/locale"
	"elichika/serverdata"
	"elichika/subsystem/user_content"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const (
	museGacha  = int32(2230615)
	singleDraw = museGacha*10 + 1
)

func draw(player *gametest.Player, drawId int32) []client.AddedGachaCardResult {
	player.T.Helper()
	result := response.DrawGachaResponse{}
	player.Call("/gacha/draw", map[string]any{"gacha_draw_master_id": drawId}, &result)
	return result.ResultCards.Slice
}

func TestTicketDrawIsPaidWithTickets(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	draws := locale.Locales["en"].Gamedata.GachaDraw
	original := draws[singleDraw]
	t.Cleanup(func() { draws[singleDraw] = original })
	for _, paymentType := range []int32{enum.GachaPaymentTypeGachaTicket, enum.GachaPaymentTypePremiumGachaTicket} {
		ticketDraw := *original
		ticketDraw.GachaPaymentType = paymentType
		ticketDraw.GachaPaymentMasterId = item.NormalScoutingTicket.ContentId
		ticketDraw.GachaPaymentAmount = 1
		draws[singleDraw] = &ticketDraw
		player.Update(func(session *userdata.Session) {
			session.UserStatus.FreeSnsCoin = 1000
			user_content.UpdateUserContent(session, item.NormalScoutingTicket.Amount(5))
		})
		if cards := draw(player, singleDraw); len(cards) != 1 {
			t.Fatal("unexpected draw: ", cards)
		}
		player.Update(func(session *userdata.Session) {
			tickets := user_content.GetUserContentByContent(session, item.NormalScoutingTicket).ContentAmount
			if tickets != 4 || session.UserStatus.FreeSnsCoin != 1000 {
				t.Errorf("payment type %d: %d tickets and %d gems are left", paymentType, tickets, session.UserStatus.FreeSnsCoin)
			}
		})
	}
}

// The card installer adds a card to the Japanese masterdata, and to the scouting groups that both regions use.
func TestScoutingWithACardOfTheOtherRegion(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gamedata := locale.Locales["en"].Gamedata
	notice := func() string {
		result := response.FetchNoticeDetailResponse{}
		player.Call("/notice/fetchNoticeDetail", map[string]any{"notice_id": gamedata.Gacha[museGacha].ClientGacha.NoticeId}, &result)
		return result.Notice.DetailText.DotUnderText
	}
	before := notice()

	const otherRegionCard = 900000001
	original := gamedata.GachaGroup[300]
	changed := *original
	changed.Cards = append([]serverdata.GachaCard{{GroupMasterId: 300, CardMasterId: otherRegionCard}}, original.Cards...)
	gamedata.GachaGroup[300] = &changed
	t.Cleanup(func() { gamedata.GachaGroup[300] = original })

	if after := notice(); after != before {
		t.Errorf("the rates changed from %q to %q", before, after)
	}
	// a new account has every card, so the unknown one would be the only new card
	if cards := draw(player, newCardsDraw); len(cards) != 10 {
		t.Error("unexpected draw: ", cards)
	}
}
