package user_social

import (
	"elichika/userdata"
	"elichika/utils"
)

func UserExist(session *userdata.Session, userId int32) bool {
	exist, err := session.Db.Table("u_status").Where("user_id = ?", userId).Exist()
	utils.CheckErr(err)
	return exist
}
