package user_authentication

import (
	"elichika/userdata"
	"elichika/utils"
)

// The password that is stored can also be the empty one.
func HasPassWord(session *userdata.Session) bool {
	exist, err := session.Db.Table("u_pass_word").Where("user_id = ?", session.UserId).Exist()
	utils.CheckErr(err)
	return exist
}
