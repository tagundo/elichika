package user_beginner_challenge

import (
	"elichika/enum"
	"elichika/userdata"
)

// count the rewards that can be collected in the challenge the player is shown
func CountUnreceivedReward(session *userdata.Session) int32 {
	if session.UserStatus.TutorialPhase != enum.TutorialPhaseTutorialEnd {
		return 0
	}
	count := int32(0)
	for _, cell := range FetchChallengeBeginner(session).ChallengeBeginner.Cells.Slice {
		if (!cell.IsRewardReceived) && (cell.Progress >= session.Gamedata.BeginnerChallengeCell[cell.CellId].MissionClearConditionCount) {
			count++
		}
	}
	return count
}
