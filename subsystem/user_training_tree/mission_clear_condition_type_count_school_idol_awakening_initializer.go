package user_training_tree

import (
	"elichika/client"
	"elichika/enum"
	"elichika/subsystem/user_mission"
	"elichika/userdata"
	"elichika/utils"
)

func missionClearConditionTypeCountSchoolIdolAwakeningInitializer(session *userdata.Session, userMission client.UserMission) client.UserMission {
	mission := session.Gamedata.Mission[userMission.MissionMId]
	count, err := session.Db.Table("u_card").Where("user_id = ? AND is_awakening = 1", session.UserId).Count()
	utils.CheckErr(err)
	// keep the higher progress: cards that were idolized in this session are only counted there
	if userMission.MissionCount < int32(count) {
		userMission.MissionCount = int32(count)
	}
	userMission.IsCleared = userMission.MissionCount >= mission.MissionClearConditionCount
	return userMission
}

func init() {
	user_mission.AddMissionInitializer(enum.MissionClearConditionTypeCountSchoolIdolAwakening, missionClearConditionTypeCountSchoolIdolAwakeningInitializer)
}
