package userdata

import (
	"elichika/subsystem/managedcredential"
	"elichika/userdata/database"
	"elichika/utils"
)

// delete userdata for the GAME, the account password and authentication are still kept
// this is so user can start from "fresh" or import old data while keeping the user id
func (session *Session) DeleteUserGameData() {
	for table := range database.UserDataTableNameToInterface {
		if table == "u_pass_word" || table == "u_authentication" || table == managedcredential.Table {
			continue
		}
		session.Db.Table(table).Where("user_id = ?", session.UserId).Delete()
	}
	session.deleteOtherSideOfFriends()
	ResetRankings()
	session.MarkRankingChanged()
}

// A friendship is one row for each of the two users. If only one row is deleted then
// the other user keeps a friend that isn't there, and a new request can't be sent.
func (session *Session) deleteOtherSideOfFriends() {
	_, err := session.Db.Exec("DELETE FROM u_friend_status WHERE other_user_id = ?", session.UserId)
	utils.CheckErr(err)
}
