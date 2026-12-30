package user_member_guild

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_info_trigger"
	"elichika/userdata"
	"elichika/userdata/database"
	"elichika/utils"
)

// Check the finished member guilds for potential reward
//   - we only check each member guild once and mark the check
//   - for the previous member guild we create a trigger, the reward is paid when the user sees the result
//   - if the user missed results before that, then the reward of the latest one of them is sent to the
//     present box right away. The ones before it are not paid
//   - the triggers are only removed once the reward is delivered or can't be claimed anymore
//   - return the trigger of the previous member guild and whether it's valid
func CheckPreviousMemberGuildReward(session *userdata.Session) (int64, bool) {
	previousMemberGuildId := GetCurrentMemberGuildId(session) - 1
	if previousMemberGuildId <= 0 {
		return 0, false
	}

	lastChecked := database.UserMemberGuildRankingRewardReceived{}
	hasChecked, err := session.Db.Table("u_member_guild_ranking_reward_received").
		Where("user_id = ?", session.UserId).Get(&lastChecked)
	utils.CheckErr(err)
	previousTriggerId := int64(0)
	missedTriggers := map[int32]bool{}
	for _, trigger := range getRankingResultTriggers(session) {
		memberGuildId := getRankingResultMemberGuildId(session, trigger)
		if memberGuildId == previousMemberGuildId {
			previousTriggerId = trigger.TriggerId
		} else if memberGuildId < previousMemberGuildId {
			missedTriggers[memberGuildId] = true
			user_info_trigger.DeleteTriggerBasic(session, trigger.TriggerId)
		}
	}
	if len(missedTriggers) == 0 && lastChecked.MemberGuildId >= previousMemberGuildId {
		// this is the case most of the time
		return previousTriggerId, previousTriggerId != 0
	}

	isChecked := func(memberGuildId int32) bool {
		if !hasChecked {
			// The check is done whenever the home screen is loaded, so the points of an account without a
			// mark are not from this server. Only the previous member guild can still be claimed.
			return memberGuildId < previousMemberGuildId
		}
		return memberGuildId <= lastChecked.MemberGuildId
	}

	// requirement for reward is that the point gained > 0
	for _, memberGuildId := range getRankedMemberGuildIds(session) {
		if memberGuildId == previousMemberGuildId {
			if previousTriggerId == 0 && !isChecked(memberGuildId) {
				previousTriggerId = session.NextUniqueId()
				user_info_trigger.AddTriggerBasic(session, client.UserInfoTriggerBasic{
					TriggerId:       previousTriggerId,
					InfoTriggerType: enum.InfoTriggerTypeMemberGuildRankingShowResult,
					LimitAt:         generic.NewNullable(getRankingResultLimitAt(session, memberGuildId)),
				})
			}
		} else if missedTriggers[memberGuildId] || !isChecked(memberGuildId) {
			payRankingReward(session, memberGuildId)
			break
		}
	}

	if lastChecked.MemberGuildId < previousMemberGuildId {
		lastChecked.MemberGuildId = previousMemberGuildId
		if hasChecked {
			_, err = session.Db.Table("u_member_guild_ranking_reward_received").Where("user_id = ?", session.UserId).
				AllCols().Update(&lastChecked)
			utils.CheckErr(err)
		} else {
			userdata.GenericDatabaseInsert(session, "u_member_guild_ranking_reward_received", lastChecked)
		}
	}
	return previousTriggerId, previousTriggerId != 0
}
