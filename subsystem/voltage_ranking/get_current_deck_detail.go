package voltage_ranking

import (
	"elichika/client"
	"elichika/generic"
	"elichika/subsystem/user_card"
	"elichika/userdata"
	"elichika/utils"

	"reflect"
)

type rankingDeck struct {
	cardMasterIds []int32
	suitMasterIds []int32
	parties       []client.LiveSquad
}

// getCurrentDeckDetail is for a record that has no deck, because it was not in the shown part of the ranking before.
// It shows the deck that the player used last for the song, or else the latest deck, the way the cards are now.
func getCurrentDeckDetail(session *userdata.Session, liveDifficultyId, userId int32) client.OtherUserDeckDetail {
	latestDeckId := int32(0)
	_, err := session.Db.Table("u_status").Where("user_id = ?", userId).Cols("latest_live_deck_id").Get(&latestDeckId)
	utils.CheckErr(err)
	liveDeck := client.UserLiveDeck{}
	exist, err := session.Db.Table("u_live_deck").Where("user_id = ? AND user_live_deck_id = ?", userId, latestDeckId).Get(&liveDeck)
	utils.CheckErr(err)

	deck := getLastPlayDeck(session, liveDifficultyId, userId)
	if !deck.isUsable(session, userId) {
		if exist {
			deck = getLiveDeck(session, liveDeck, userId)
		}
		if !deck.isUsable(session, userId) {
			return client.OtherUserDeckDetail{}
		}
	}

	detail := client.OtherUserDeckDetail{}
	detail.Deck.Name = liveDeck.Name
	for i, party := range deck.parties {
		otherUserParty := client.OtherUserParty{
			Id:      latestDeckId*100 + int32(i+1),
			CardIds: party.CardMasterIds,
		}
		for _, userAccessoryId := range party.UserAccessoryIds.Slice {
			accessory := client.UserAccessory{}
			if !userAccessoryId.HasValue {
				continue
			}
			exist, err := session.Db.Table("u_accessory").
				Where("user_id = ? AND user_accessory_id = ?", userId, userAccessoryId.Value).Get(&accessory)
			utils.CheckErr(err)
			if exist { // it can be used up since then
				otherUserParty.Accessories.Append(accessory.ToOtherUserAccessory())
			}
		}
		detail.Deck.Parties.Append(otherUserParty)
	}
	for i, cardMasterId := range deck.cardMasterIds {
		memberId := session.Gamedata.Card[cardMasterId].Member.Id
		if !detail.MemberLoveLevels.Has(memberId) {
			loveLevel := int32(1)
			_, err := session.Db.Table("u_member").Where("user_id = ? AND member_master_id = ?", userId, memberId).
				Cols("love_level").Get(&loveLevel)
			utils.CheckErr(err)
			detail.MemberLoveLevels.Set(memberId, loveLevel)
		}
		otherUserCard := user_card.GetOtherUserCard(session, userId, cardMasterId)
		for j := otherUserCard.AdditionalPassiveSkillIds.Size(); j < 9; j++ {
			otherUserCard.AdditionalPassiveSkillIds.Append(0) // the same as in the stored decks
		}
		otherUserCard.LoveLevel = *detail.MemberLoveLevels.GetOnly(memberId)
		detail.Deck.Cards.Append(otherUserCard)
		detail.Deck.CardIds.Append(cardMasterId)
		detail.Deck.SuitMasterIds.Append(deck.suitMasterIds[i])
	}
	return detail
}

func getLastPlayDeck(session *userdata.Session, liveDifficultyId, userId int32) rankingDeck {
	lastPlayDeck := client.LastPlayLiveDifficultyDeck{}
	_, err := session.Db.Table("u_last_play_live_difficulty_deck").
		Where("user_id = ? AND live_difficulty_id = ?", userId, liveDifficultyId).Get(&lastPlayDeck)
	utils.CheckErr(err)
	deck := rankingDeck{}
	for _, cardMasterId := range lastPlayDeck.CardWithSuitDict.OrderedKey {
		deck.cardMasterIds = append(deck.cardMasterIds, cardMasterId)
		deck.suitMasterIds = append(deck.suitMasterIds, *lastPlayDeck.CardWithSuitDict.GetOnly(cardMasterId))
	}
	for _, partyIndex := range lastPlayDeck.SquadDict.OrderedKey {
		deck.parties = append(deck.parties, *lastPlayDeck.SquadDict.GetOnly(partyIndex))
	}
	return deck
}

func getLiveDeck(session *userdata.Session, liveDeck client.UserLiveDeck, userId int32) rankingDeck {
	deck := rankingDeck{}
	for position := 1; position <= 9; position++ {
		deck.cardMasterIds = append(deck.cardMasterIds, reflect.ValueOf(liveDeck).Field(1+position).Interface().(generic.Nullable[int32]).Value)
		deck.suitMasterIds = append(deck.suitMasterIds, reflect.ValueOf(liveDeck).Field(1+position+9).Interface().(generic.Nullable[int32]).Value)
	}
	liveParties := []client.UserLiveParty{}
	err := session.Db.Table("u_live_party").Where("user_id = ? AND user_live_deck_id = ?", userId, liveDeck.UserLiveDeckId).
		OrderBy("party_id").Find(&liveParties)
	utils.CheckErr(err)
	for _, liveParty := range liveParties {
		party := client.LiveSquad{}
		party.CardMasterIds.Append(liveParty.CardMasterId1.Value)
		party.CardMasterIds.Append(liveParty.CardMasterId2.Value)
		party.CardMasterIds.Append(liveParty.CardMasterId3.Value)
		party.UserAccessoryIds.Append(liveParty.UserAccessoryId1)
		party.UserAccessoryIds.Append(liveParty.UserAccessoryId2)
		party.UserAccessoryIds.Append(liveParty.UserAccessoryId3)
		deck.parties = append(deck.parties, party)
	}
	return deck
}

// isUsable tells whether the player still has all the cards, and the server still knows them.
func (deck rankingDeck) isUsable(session *userdata.Session, userId int32) bool {
	if len(deck.cardMasterIds) != 9 {
		return false
	}
	for _, cardMasterId := range deck.cardMasterIds {
		if session.Gamedata.Card[cardMasterId] == nil {
			return false
		}
	}
	count, err := session.Db.Table("u_card").Where("user_id = ?", userId).In("card_master_id", deck.cardMasterIds).Count()
	utils.CheckErr(err)
	return count == 9
}
