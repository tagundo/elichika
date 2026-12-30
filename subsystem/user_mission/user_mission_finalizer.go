package user_mission

import (
	"elichika/userdata"
	"elichika/utils"
)

// Read the rows as they are stored for the missions in the user model.
// Most of these missions were only loaded to be counted or shown, and only the ones that differ have to be written.
func getStoredMissions[T any](session *userdata.Session, table string, missions map[int32]*T) map[int32]T {
	stored := map[int32]T{}
	if len(missions) == 0 {
		return stored
	}
	missionIds := []int32{}
	for missionId := range missions {
		missionIds = append(missionIds, missionId)
	}
	err := session.Db.Table(table).Where("user_id = ?", session.UserId).In("mission_m_id", missionIds).Find(&stored)
	utils.CheckErr(err)
	return stored
}

func userMissionFinalizer(session *userdata.Session) {
	storedMissions := getStoredMissions(session, "u_mission", session.UserModel.UserMissionByMissionId.Map)
	for _, userMission := range session.UserModel.UserMissionByMissionId.Map {
		if stored, exist := storedMissions[userMission.MissionMId]; exist && (stored == *userMission) {
			continue
		}
		affected, err := session.Db.Table("u_mission").Where("user_id = ? AND mission_m_id = ?",
			session.UserId, userMission.MissionMId).AllCols().Update(*userMission)
		utils.CheckErr(err)
		if affected == 0 {
			userdata.GenericDatabaseInsert(session, "u_mission", *userMission)
		}
	}
	storedDailyMissions := getStoredMissions(session, "u_daily_mission", session.UserModel.UserDailyMissionByMissionId.Map)
	for _, userDailyMission := range session.UserModel.UserDailyMissionByMissionId.Map {
		if stored, exist := storedDailyMissions[userDailyMission.MissionMId]; exist && (stored == *userDailyMission) {
			continue
		}
		affected, err := session.Db.Table("u_daily_mission").Where("user_id = ? AND mission_m_id = ?",
			session.UserId, userDailyMission.MissionMId).AllCols().Update(*userDailyMission)
		utils.CheckErr(err)
		if affected == 0 {
			userdata.GenericDatabaseInsert(session, "u_daily_mission", *userDailyMission)
		}
	}
	storedWeeklyMissions := getStoredMissions(session, "u_weekly_mission", session.UserModel.UserWeeklyMissionByMissionId.Map)
	for _, userWeeklyMission := range session.UserModel.UserWeeklyMissionByMissionId.Map {
		if stored, exist := storedWeeklyMissions[userWeeklyMission.MissionMId]; exist && (stored == *userWeeklyMission) {
			continue
		}
		affected, err := session.Db.Table("u_weekly_mission").Where("user_id = ? AND mission_m_id = ?",
			session.UserId, userWeeklyMission.MissionMId).AllCols().Update(*userWeeklyMission)
		utils.CheckErr(err)
		if affected == 0 {
			userdata.GenericDatabaseInsert(session, "u_weekly_mission", *userWeeklyMission)
		}
	}

	if !session.SendMissionDetail {
		// delta patching is not sent unless explicitly asked for
		session.UserModel.UserMissionByMissionId.Clear()
		session.UserModel.UserDailyMissionByMissionId.Clear()
		session.UserModel.UserWeeklyMissionByMissionId.Clear()
	}
}

func init() {
	userdata.AddFinalizer(userMissionFinalizer)
}
