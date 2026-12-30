package user_suit

import (
	"elichika/client"
	"elichika/enum"
	"elichika/subsystem/user_mission"
	"elichika/userdata"
	"elichika/utils"
)

func missionClearConditionTypeCountSuitInitializer(session *userdata.Session, userMission client.UserMission) client.UserMission {
	mission := session.Gamedata.Mission[userMission.MissionMId]
	count, err := session.Db.Table("u_suit").Where("user_id = ?", session.UserId).Count()
	utils.CheckErr(err)
	// keep the higher progress: suits that were added in this session are only counted there
	if userMission.MissionCount < int32(count) {
		userMission.MissionCount = int32(count)
	}
	userMission.IsCleared = userMission.MissionCount >= mission.MissionClearConditionCount
	return userMission
}

func init() {
	user_mission.AddMissionInitializer(enum.MissionClearConditionTypeCountSuit, missionClearConditionTypeCountSuitInitializer)
}
