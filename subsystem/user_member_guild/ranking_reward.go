package user_member_guild

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_info_trigger"
	"elichika/subsystem/user_present"
	"elichika/userdata"
	"elichika/utils"

	"fmt"
)

// A trigger of this type stands for a reward that was not paid yet: it's removed when the reward is paid.
func getRankingResultTriggers(session *userdata.Session) []client.UserInfoTriggerBasic {
	triggers := []client.UserInfoTriggerBasic{}
	err := session.Db.Table("u_info_trigger_basic").Where("user_id = ? AND info_trigger_type = ?",
		session.UserId, enum.InfoTriggerTypeMemberGuildRankingShowResult).Find(&triggers)
	utils.CheckErr(err)
	return triggers
}

// The result of a member guild can be seen until the next one ends
func getRankingResultLimitAt(session *userdata.Session, memberGuildId int32) int64 {
	_, resultAt := GetMemberGuildStartAndEnd(session, memberGuildId)
	return resultAt + session.Gamedata.MemberGuildPeriod.OneCycleSecs
}

// The member guild that a trigger was created for
func getRankingResultMemberGuildId(session *userdata.Session, trigger client.UserInfoTriggerBasic) int32 {
	period := session.Gamedata.MemberGuildPeriod
	return int32((trigger.LimitAt.Value-period.StartAt)/period.OneCycleSecs) - 1
}

// The finished member guilds where the user has points, the latest one first
func getRankedMemberGuildIds(session *userdata.Session) []int32 {
	memberGuildIds := []int32{}
	err := session.Db.Table("u_member_guild").Where("user_id = ? AND member_guild_id < ? AND total_point > 0",
		session.UserId, GetCurrentMemberGuildId(session)).
		OrderBy("member_guild_id DESC").Cols("member_guild_id").Find(&memberGuildIds)
	utils.CheckErr(err)
	return memberGuildIds
}

// The rank of the user within the channel, 0 if there are no points or the rank is too low
func getUserRankWithinChannel(session *userdata.Session, userMemberGuild client.UserMemberGuild) int32 {
	reward, exist := session.Gamedata.MemberGuildRankingRewardInside[userMemberGuild.MemberMasterId]
	if !exist || userMemberGuild.TotalPoint <= 0 {
		return 0
	}
	rank, err := session.Db.Table("u_member_guild").Where("member_master_id = ? AND member_guild_id = ? AND total_point > ?",
		userMemberGuild.MemberMasterId, userMemberGuild.MemberGuildId, userMemberGuild.TotalPoint).Count()
	utils.CheckErr(err)
	rank++
	if rank > int64(reward.RankNumberLimit) {
		return 0
	}
	return int32(rank)
}

// Send the rewards of a finished member guild to the present box.
// The caller must make sure that this only happens once for each member guild.
func payRankingReward(session *userdata.Session, memberGuildId int32) {
	userMemberGuild := GetUserMemberGuild(session, memberGuildId)
	memberMasterId := userMemberGuild.MemberMasterId
	inside, exist := session.Gamedata.MemberGuildRankingRewardInside[memberMasterId]
	if !exist || userMemberGuild.TotalPoint <= 0 {
		return
	}

	userRank := getUserRankWithinChannel(session, userMemberGuild)
	insidePresent := client.PresentItem{
		Content:          *inside.GetRewardContent(userRank),
		PresentRouteType: enum.PresentRouteTypeMemberGuildInsideRankingReward,
		PresentRouteId:   generic.NewNullable(memberMasterId),
	}
	if userRank > 0 {
		insidePresent.ParamClient = generic.NewNullable(fmt.Sprint(userRank))
	}
	user_present.AddPresentWithDuration(session, insidePresent, user_present.Duration30Days)

	ranking := FetchMemberGuildRankingAnimationInfos(session, memberGuildId)
	biasRanking(&ranking, memberMasterId)
	guildRank := int32(1)
	for _, info := range ranking.Slice {
		if info.MemberMasterId == memberMasterId {
			guildRank = info.MemberGuildRankingOrder
			break
		}
	}
	user_present.AddPresentWithDuration(session, client.PresentItem{
		Content:          *session.Gamedata.MemberGuildRankingRewardOutside[memberMasterId].GetRewardContent(guildRank),
		PresentRouteType: enum.PresentRouteTypeMemberGuildOutsideRankingReward,
		PresentRouteId:   generic.NewNullable(memberMasterId),
		ParamClient:      generic.NewNullable(fmt.Sprint(guildRank)),
	}, user_present.Duration30Days)
}

// The client can mark the result as read without opening the channel, and then nothing else would pay it
func ReadRankingResult(session *userdata.Session, triggerId int64) {
	for _, trigger := range getRankingResultTriggers(session) {
		if trigger.TriggerId != triggerId {
			continue
		}
		memberGuildId := getRankingResultMemberGuildId(session, trigger)
		if memberGuildId < GetCurrentMemberGuildId(session) {
			payRankingReward(session, memberGuildId)
		}
	}
	user_info_trigger.DeleteTriggerBasic(session, triggerId)
}
