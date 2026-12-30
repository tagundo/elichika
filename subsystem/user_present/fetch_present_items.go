package user_present

import (
	"elichika/client"
	"elichika/generic"
	"elichika/userdata"
	"elichika/utils"
)

// presents that match this can't be claimed anymore, it takes the current time
const expiredCondition = "expired_at != \"null\" AND CAST(expired_at AS BIGINT) <= ?"

func FetchPresentItems(session *userdata.Session) generic.List[client.PresentItem] {
	var presents generic.List[client.PresentItem]
	// delete the expired item because the client can't claim them
	// TODO(database): this is ugly but to make it better we would need to either get rid of xorm or control it much better
	_, err := session.Db.Table("u_present_item").
		Where("user_id = ? AND "+expiredCondition, session.UserId, session.Time.Unix()).
		Delete(&client.PresentItem{})
	utils.CheckErr(err)

	err = session.Db.Table("u_present_item").Where("user_id = ?", session.UserId).
		OrderBy("id DESC").Limit(PresentsPerPageCount).
		Find(&presents.Slice)
	utils.CheckErr(err)

	for i := range presents.Slice {
		presents.Slice[i].ParamServer = resolveParamServer(session, presents.Slice[i].ParamServer)
	}
	// TODO(database): This set everything, which arguablly is the correct thing to do but it might be slow

	_, err = session.Db.Exec("UPDATE u_present_item SET is_new = 0 WHERE user_id = ?", session.UserId)
	utils.CheckErr(err)
	return presents
}
