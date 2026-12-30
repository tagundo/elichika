package user_emblem

import (
	"elichika/userdata"
	"elichika/utils"
)

func ClearEmblemNewFlags(session *userdata.Session) {
	_, err := session.Db.Exec("UPDATE u_emblem SET is_new = 0 WHERE user_id = ? AND is_new = 1", session.UserId)
	utils.CheckErr(err)
}
