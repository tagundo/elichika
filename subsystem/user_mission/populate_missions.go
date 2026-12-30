package user_mission

import (
	"elichika/client"
	"elichika/enum"
	"elichika/userdata"
	"elichika/utils"
)

func populateMissions(session *userdata.Session) {
	// There are hundreds of these missions, so read all the rows at once for getUserMission to find them in the user model.
	// Rows of missions that the user doesn't have at the moment are not kept there.
	userMissions := &session.UserModel.UserMissionByMissionId
	populated := userMissions.Copy()
	storedMissions := []client.UserMission{}
	err := session.Db.Table("u_mission").Where("user_id = ?", session.UserId).Find(&storedMissions)
	utils.CheckErr(err)
	for _, userMission := range storedMissions {
		if !userMissions.Has(userMission.MissionMId) {
			userMissions.Set(userMission.MissionMId, userMission)
		}
	}
	for _, mission := range session.Gamedata.MissionByTerm[enum.MissionTermFree] {
		if (mission.StartAt > session.Time.Unix()) || (mission.EndAt < session.Time.Unix()) {
			continue
		}

		userMission := getUserMission(session, mission.Id)
		if userMission.MissionMId != 0 { // valid mission that we can have
			// if not cleared and the mission type has an initializer, call that intialiser again
			// this is correct but it might be slow, so maybe some other check is necessary
			if !userMission.IsCleared {
				initializer, exist := missionInitializers[mission.MissionClearConditionType]
				if exist {
					userMission = initializer(session, userMission)
				}
			}
			userMissions.Set(mission.Id, userMission)
			populated.Set(mission.Id, userMission)
		}
	}
	*userMissions = populated
}
