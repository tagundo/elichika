package user_daily_theater

import (
	"elichika/userdata"

	"time"
)

// There are no new episodes anymore, so all of them are shown in order, one for each calendar day, and
// they start again after the last one.
func getTodayDailyTheaterId(session *userdata.Session) int32 {
	ids := session.Gamedata.DailyTheaterIds
	if len(ids) == 0 {
		return 0
	}
	year, month, day := session.Time.Date()
	// count the days in UTC, where every day has the same length
	days := time.Date(year, month, day, 0, 0, 0, 0, time.UTC).Unix() / (24 * 60 * 60)
	return ids[int(days%int64(len(ids)))]
}
