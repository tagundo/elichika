package user_present

import (
	"elichika/userdata"
	"elichika/utils"
)

func FetchPresentCount(session *userdata.Session) int32 {
	// the expired items are only deleted when the present box is opened
	count, err := session.Db.Table("u_present_item").
		Where("user_id = ? AND NOT ("+expiredCondition+")", session.UserId, session.Time.Unix()).Count()
	utils.CheckErr(err)
	return int32(count)
}
