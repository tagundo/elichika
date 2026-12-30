package user_gacha_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/item"
	"elichika/locale"
	"elichika/subsystem/user_content"
	"elichika/tests/gametest"
	"elichika/userdata"

	"strings"
	"testing"
)

const ticketGacha = int32(20009)

func TestMenuListsOneTicketGachaInEveryLanguage(t *testing.T) {
	server := gametest.NewServer(t)
	for i, texts := range []struct{ language, title, prices string }{
		{"en", "Normal Scouting Ticket", "Scout 1 (Normal Scouting Ticket x1)\nNo guaranteed cards\n\nScout 10 (Normal Scouting Ticket x10)"},
		{"ja", "通常ガチャチケット", "1回ガチャ（通常ガチャチケット1枚）\n確定枠なし\n\n10回ガチャ（通常ガチャチケット10枚）"},
		{"ko", "일반 스카우트 티켓", "1회 스카우트 (일반 스카우트 티켓 1장)\n확정 카드 없음\n\n10회 스카우트 (일반 스카우트 티켓 10장)"},
		{"zh", "普通星探券", "挖掘1次（普通星探券1張）\n無保證卡片\n\n挖掘10次（普通星探券10張）"},
	} {
		player := server.NewPlayer(int32(1001+i), texts.language)
		menu := response.FetchGachaMenuResponse{}
		player.Call("/gacha/fetchGachaMenu", nil, &menu)
		if menu.GachaList.Size() != 4 || menu.GachaList.Slice[0].GachaMasterId != museGacha {
			t.Fatalf("%s: unexpected menu: %+v", texts.language, menu.GachaList)
		}
		noticeIds := map[int32]bool{}
		for _, gacha := range menu.GachaList.Slice {
			noticeIds[gacha.NoticeId] = true
			for _, draw := range gacha.GachaDraws.Slice {
				usesTicket := draw.GachaPaymentType == enum.GachaPaymentTypeGachaTicket &&
					draw.GachaPaymentMasterId == item.NormalScoutingTicket.ContentId && draw.GachaPaymentAmount == draw.DrawCount
				if usesTicket != (gacha.GachaMasterId == ticketGacha) {
					t.Errorf("%s: unexpected payment: %+v", texts.language, draw)
				}
			}
		}
		gacha := menu.GachaList.Slice[3]
		if len(noticeIds) != 4 || gacha.GachaMasterId != ticketGacha || gacha.Title.DotUnderText != texts.title ||
			gacha.GachaDraws.Size() != 2 || gacha.GachaDraws.Slice[0].DrawCount != 1 || gacha.GachaDraws.Slice[1].DrawCount != 10 {
			t.Errorf("%s: unexpected gacha: %+v", texts.language, gacha)
		}
		detail := response.FetchNoticeDetailResponse{}
		player.Call("/notice/fetchNoticeDetail", map[string]any{"notice_id": gacha.NoticeId}, &detail)
		if !strings.Contains(detail.Notice.DetailText.DotUnderText, texts.prices) {
			t.Errorf("%s: unexpected details: %s", texts.language, detail.Notice.DetailText.DotUnderText)
		}
	}
}

func TestTicketGachaDraws(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	groups := map[int32]bool{}
	for _, group := range locale.Locales["en"].Gamedata.Gacha[ticketGacha].GachaGroups {
		groups[group] = true
	}
	if len(groups) != 9 {
		t.Fatal("not every card group is in the gacha: ", groups)
	}
	for _, resource := range []struct {
		name string
		left []int32 // of 12 tickets after each draw
	}{
		{"free", []int32{12, 12, 12, 12}},
		{"comfortable", []int32{12, 12, 12, 12}},
		// like gems, the last draw takes what is left when that is not enough
		{"original", []int32{11, 1, 0, 0}},
	} {
		gametest.UseResourceConfig(t, resource.name)
		player.Update(func(session *userdata.Session) {
			session.UserStatus.FreeSnsCoin = 1000
			user_content.UpdateUserContent(session, item.NormalScoutingTicket.Amount(12))
		})
		for i, count := range []int{1, 10, 10, 1} {
			drawId := ticketGacha * 10
			if count == 10 {
				drawId++
			}
			if cards := draw(player, drawId); len(cards) != count {
				t.Fatalf("%s: %d cards instead of %d", resource.name, len(cards), count)
			}
			player.Update(func(session *userdata.Session) {
				tickets := user_content.GetUserContentByContent(session, item.NormalScoutingTicket).ContentAmount
				if tickets != resource.left[i] || session.UserStatus.FreeSnsCoin != 1000 {
					t.Errorf("%s: %d tickets and %d gems are left after draw %d", resource.name, tickets, session.UserStatus.FreeSnsCoin, i)
				}
			})
		}
	}
}

func TestTutorialStillStartsWithItsOwnGacha(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "ja")
	player.Update(func(session *userdata.Session) { session.UserStatus.TutorialPhase = enum.TutorialPhaseGacha })
	menu := response.FetchGachaMenuResponse{}
	player.Call("/gacha/fetchGachaMenu", nil, &menu)
	ids := []int32{}
	for _, gacha := range menu.GachaList.Slice {
		ids = append(ids, gacha.GachaMasterId)
	}
	if len(ids) != 5 || ids[4] != ticketGacha {
		t.Error("unexpected menu: ", ids)
	}
}
