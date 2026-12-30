package user_member_guild

import (
	"elichika/client"
	"elichika/userdata"
	"elichika/utils"
)

// the total point of each channel (member id) in each member guild of a range of ids
// only the top JoinConditionRank players of a channel are counted
// a query has to read the whole table, so a range is fetched with one query
func getChannelTotalPoints(session *userdata.Session, firstMemberGuildId, lastMemberGuildId int32) map[int32]map[int32]int64 {
	userMemberGuilds := []client.UserMemberGuild{}
	err := session.Db.Table("u_member_guild").
		Where("member_guild_id >= ? AND member_guild_id <= ? AND total_point >= ?",
			firstMemberGuildId, lastMemberGuildId, session.Gamedata.MemberGuildConstant.JoinConditionPoint).
		OrderBy("total_point DESC").Cols("member_guild_id", "member_master_id", "total_point").Find(&userMemberGuilds)
	utils.CheckErr(err)

	totalPoints := map[int32]map[int32]int64{}
	playerCounts := map[int32]map[int32]int32{}
	for id := firstMemberGuildId; id <= lastMemberGuildId; id++ {
		totalPoints[id] = map[int32]int64{}
		playerCounts[id] = map[int32]int32{}
	}
	for _, userMemberGuild := range userMemberGuilds {
		id, memberId := userMemberGuild.MemberGuildId, userMemberGuild.MemberMasterId
		if playerCounts[id][memberId] < session.Gamedata.MemberGuildConstant.JoinConditionRank {
			playerCounts[id][memberId]++
			totalPoints[id][memberId] += int64(userMemberGuild.TotalPoint)
		}
	}
	return totalPoints
}
