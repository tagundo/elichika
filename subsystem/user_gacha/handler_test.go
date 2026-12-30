package user_gacha_test

import (
	"elichika/enum"
	"elichika/serverdata"
	"elichika/subsystem/user_card"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const newCardsDraw = museGacha * 10 // 10 cards, all of them new

func cardPool(session *userdata.Session) []serverdata.GachaCard {
	pool := []serverdata.GachaCard{}
	for _, groupId := range session.Gamedata.Gacha[museGacha].GachaGroups {
		pool = append(pool, session.Gamedata.GachaGroup[groupId].Cards...)
	}
	return pool
}

func TestNewCardsDrawGivesEveryNewCardOnce(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	missing := map[int32]bool{}
	// a new account has every card: take away one R card, that is far more likely, and nine UR cards
	player.Update(func(session *userdata.Session) {
		wanted := map[int32]int{enum.CardRarityTypeRare: 1, enum.CardRarityTypeURare: 9}
		for _, card := range cardPool(session) {
			rarity := session.Gamedata.Card[card.CardMasterId].CardRarityType
			if wanted[rarity] > 0 {
				wanted[rarity]--
				missing[card.CardMasterId] = true
			}
		}
	})
	for cardMasterId := range missing {
		server.Exec("DELETE FROM u_card WHERE user_id = 1001 AND card_master_id = ?", cardMasterId)
	}
	if len(missing) != 10 {
		t.Fatal("unexpected preparation: ", missing)
	}
	for _, card := range draw(player, newCardsDraw) {
		if !missing[card.CardMasterId] {
			t.Errorf("card %d is not new or was drawn twice", card.CardMasterId)
		}
		delete(missing, card.CardMasterId)
	}
}

func TestNewCardsDrawStopsAtTheMaximumGrade(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	unfinished := map[int32]bool{}
	player.Update(func(session *userdata.Session) {
		for _, card := range cardPool(session) {
			userCard := user_card.GetUserCard(session, card.CardMasterId)
			userCard.Grade = enum.CardMaxGrade
			if session.Gamedata.Card[card.CardMasterId].CardRarityType == enum.CardRarityTypeURare && len(unfinished) < 2 {
				userCard.Grade--
				unfinished[card.CardMasterId] = true
			}
			user_card.UpdateUserCard(session, userCard)
		}
	})
	copies := 0
	for _, card := range draw(player, newCardsDraw) {
		if unfinished[card.CardMasterId] {
			copies++
		}
	}
	// each one is guaranteed once, the other cards of the draw are random
	if copies < 2 || copies > 5 {
		t.Errorf("%d copies of the two cards that were not complete", copies)
	}
}
