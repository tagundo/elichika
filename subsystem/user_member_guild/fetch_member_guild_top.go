package user_member_guild

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/generic"
	"elichika/subsystem/user_info_trigger"
	"elichika/userdata"
	"elichika/utils"
)

// this response has 3 different states it can return:
// - Display the result of the previous member guild and display the reward
//   - Once after the previous guild end, checked using a trigger created by bootstrap and stored in database
//
// - Display the result of the previous member guild only
//   - When IsBeforeMemberGuildRankingPeriod return true
//
// - Display the current member guild and current ranking
//   - If the above doesn't matches
func FetchMemberGuildTop(session *userdata.Session) response.FetchMemberGuildTopResponse {
	resp := response.FetchMemberGuildTopResponse{
		UserModelDiff: &session.UserModel,
	}
	currentMemberGuildId := GetCurrentMemberGuildId(session)
	previousMemberGuildId := currentMemberGuildId - 1
	if previousMemberGuildId > 0 {
		resp.MemberGuildTopStatus.MemberGuildRankingResultAnimationInfo =
			FetchMemberGuildRankingAnimationInfos(session, previousMemberGuildId)
	}

	hasResultTrigger := false
	for _, trigger := range getRankingResultTriggers(session) {
		// a trigger that is older than that was missed, CheckPreviousMemberGuildReward handles it
		if getRankingResultMemberGuildId(session, trigger) == previousMemberGuildId {
			hasResultTrigger = true
			user_info_trigger.DeleteTriggerBasic(session, trigger.TriggerId)
		}
	}
	if hasResultTrigger ||
		(IsBeforeMemberGuildRankingPeriod(session) && session.UserStatus.MemberGuildMemberMasterId.HasValue) {
		// result display and reward awarding
		// no need to add the voice, it will be added by a /navi/saveUserNaviVoice call later on
		// TODO(extra) technically this lead to the risk of the voice not being unlocked
		resp.MemberGuildTopStatus.IsTopRankingDisplay = hasResultTrigger
		userMemberGuild := GetUserMemberGuild(session, previousMemberGuildId)
		memberMasterId := userMemberGuild.MemberMasterId
		biasRanking(&resp.MemberGuildTopStatus.MemberGuildRankingResultAnimationInfo, memberMasterId)
		resp.MemberGuildTopStatus.MemberGuildRankingAnimationInfo =
			resp.MemberGuildTopStatus.MemberGuildRankingResultAnimationInfo

		resp.MemberGuildTopStatus.MemberGuildInfo = client.MemberGuildTopInfo{
			// having rally power and rank 0 mean unranked
			MemberGuildUserRankingOrder: getUserRankWithinChannel(session, userMemberGuild),
			MemberGuildUserRankingPoint: userMemberGuild.TotalPoint,
			// the other fields are unnecessary here
		}
		if hasResultTrigger {
			payRankingReward(session, previousMemberGuildId)
		}
	} else {
		resp.MemberGuildTopStatus.MemberGuildRankingAnimationInfo =
			FetchMemberGuildRankingAnimationInfos(session, currentMemberGuildId)
		if session.UserStatus.MemberGuildMemberMasterId.HasValue {
			memberMasterId := session.UserStatus.MemberGuildMemberMasterId.Value
			biasRanking(&resp.MemberGuildTopStatus.MemberGuildRankingAnimationInfo, memberMasterId)
			currentUserTotalPoint := GetCurrentUserMemberGuildTotalPoint(session)
			var rank int64
			var err error
			if currentUserTotalPoint > 0 {
				rank, err = session.Db.Table("u_member_guild").Where("member_master_id = ? AND member_guild_id = ? AND total_point > ?",
					memberMasterId, currentMemberGuildId, currentUserTotalPoint).OrderBy("total_point DESC").
					Limit(int(session.Gamedata.MemberGuildRankingRewardInside[memberMasterId].RankNumberLimit)).Count()
				utils.CheckErr(err)
				rank++
				if int32(rank) > session.Gamedata.MemberGuildRankingRewardInside[memberMasterId].RankNumberLimit {
					rank = 0
				}
			}

			resp.MemberGuildTopStatus.MemberGuildInfo = client.MemberGuildTopInfo{
				MemberGuildUserRankingOrder: int32(rank),
				MemberGuildUserRankingPoint: currentUserTotalPoint,
				DailyCoopPoint:              GetDailyCoopPoint(session),
				CoopRewardPeriodAt:          generic.NewNullable(utils.NextMidDay(session.Time).Unix()),
			}
		}
	}
	return resp
}
