package voltage_ranking

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/subsystem/user_social"
	"elichika/userdata"
	"elichika/utils"
)

func GetVoltageRankingDeckResponse(session *userdata.Session, liveDifficultyId int32, userId int32) response.GetVoltageRankingDeckResponse {
	return response.GetVoltageRankingDeckResponse{
		User:       user_social.GetOtherUser(session, userId),
		DeckDetail: getVoltageRankingDeck(session, liveDifficultyId, userId),
	}
}

// This is one lookup by primary key, so it isn't cached:
// a cache keeps the whole deck of everyone that was looked at in memory.
func getVoltageRankingDeck(session *userdata.Session, liveDifficultyId int32, userId int32) client.OtherUserDeckDetail {
	resp := response.GetVoltageRankingDeckResponse{}
	exist, err := session.Db.Table("u_voltage_ranking").
		Where("live_difficulty_id = ? AND user_id = ?", liveDifficultyId, userId).
		Cols("deck_detail").Get(&resp) // can't get directly into an object because weird xorm quirk
	utils.CheckErrMustExist(err, exist)
	if resp.DeckDetail.Deck.CardIds.Size() == 0 {
		return getCurrentDeckDetail(session, liveDifficultyId, userId)
	}
	return resp.DeckDetail
}
