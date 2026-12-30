package user_daily_theater

import (
	"elichika/client"
	"elichika/enum"
	"elichika/subsystem/user_mission"
	"elichika/userdata"
	"elichika/utils"
)

// A row in u_daily_theater means that the episode was read, whether it is liked or not.
// An episode has to be opened before it can be liked, so the rows made by a like count too.
func countReadDailyTheater(session *userdata.Session) int32 {
	count, err := session.Db.Table("u_daily_theater").Where("user_id = ?", session.UserId).Count()
	utils.CheckErr(err)
	return int32(count)
}

func markDailyTheaterAsRead(session *userdata.Session, dailyTheaterId int32) {
	userDailyTheater := client.UserDailyTheater{DailyTheaterId: dailyTheaterId}
	if userdata.GenericDatabaseExist(session, "u_daily_theater", userDailyTheater) {
		return
	}
	session.UserModel.UserDailyTheaterByDailyTheaterId.Set(dailyTheaterId, userDailyTheater)
	// the new row is only stored when the session is finalized
	user_mission.UpdateProgress(session, enum.MissionClearConditionTypeCountReadDailyTheater, nil, nil,
		user_mission.MaximizeProgressHandler, countReadDailyTheater(session)+1)
}
