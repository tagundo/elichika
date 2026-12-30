package user_social

import (
	"elichika/enum"
	"elichika/userdata"
	"elichika/utils"

	"math/rand"
)

// excludedUserIds are the players the caller already lists, and the current player
func GetRecommendedUserIds(session *userdata.Session, excludedUserIds []int32) []int32 {
	// get at most random 20 user id who has the matching condition, then add them
	// we will use order_by last login to select, even though it's not explicitly mentioned
	// official server likely kept a list of recent player that it pick from, but we won't have that many user for that to be viable
	count := int(session.Gamedata.ConstantInt[enum.ConstantIntFriendRecommendedPlayerViewCount])
	ids := []int32{}
	err := session.Db.Table("u_status").Where("rank >= ? AND last_login_at >= ?",
		session.Gamedata.ConstantInt[enum.ConstantIntFriendRecommendedPlayerConditionUserRank],
		session.Time.Unix()-int64(enum.DaySecondCount*session.Gamedata.ConstantInt[enum.ConstantIntFriendRecommendedPlayerConditionLastLoginDays]),
	).
		NotIn("user_id", excludedUserIds).
		// the friend screen and the live result can't display a player without the recommended card
		And("EXISTS (SELECT 1 FROM u_card WHERE u_card.user_id = u_status.user_id AND u_card.card_master_id = u_status.recommend_card_master_id)").
		OrderBy("last_login_at DESC").Limit(count * 2).Cols("user_id").Find(&ids)
	utils.CheckErr(err)

	rand.Shuffle(len(ids), func(i, j int) { ids[i], ids[j] = ids[j], ids[i] })
	if len(ids) > count {
		ids = ids[:count]
	}
	return ids
}
