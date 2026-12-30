package user_member_guild

import (
	"elichika/client"
	"elichika/userdata"

	"sort"
)

func FetchMemberGuildRankingOneTerm(session *userdata.Session, memberGuildId int32) client.MemberGuildRankingOneTerm {
	totalPoints := getChannelTotalPoints(session, memberGuildId, memberGuildId)[memberGuildId]
	return getMemberGuildRankingOneTerm(session, memberGuildId, totalPoints)
}

func getMemberGuildRankingOneTerm(session *userdata.Session, memberGuildId int32, totalPoints map[int32]int64) client.MemberGuildRankingOneTerm {
	// TODO(cache)
	// official server only return 10 of the top ranking unless it's the current one
	// it's likely that this was done using a table for total point and a SELECT ORDER BY LIMIT sql
	// we build the full result for now, the truncation can be done by the caller
	startAt, endAt := GetMemberGuildStartAndEnd(session, memberGuildId)
	ranking := client.MemberGuildRankingOneTerm{
		MemberGuildId: memberGuildId,
		StartAt:       startAt,
		EndAt:         endAt,
	}
	for _, member := range session.Gamedata.Member {
		ranking.Channels.Append(client.MemberGuildRankingOneTermCell{
			MemberMasterId: member.Id,
			// the client shows the average of the counted players here
			TotalPoint: int32(totalPoints[member.Id] / int64(session.Gamedata.MemberGuildConstant.JoinConditionRank)),
		})
	}
	// channels can have the same average with a different total, the rewards are based on the total
	sort.Slice(ranking.Channels.Slice, func(i, j int) bool {
		return totalPoints[ranking.Channels.Slice[i].MemberMasterId] > totalPoints[ranking.Channels.Slice[j].MemberMasterId]
	})
	// the client expect all the number to be present, so we can't handle tieing here
	// this result is not reliable to decide who got what rank
	for i := range ranking.Channels.Slice {
		ranking.Channels.Slice[i].Order = int32(i) + 1
	}
	return ranking
}
