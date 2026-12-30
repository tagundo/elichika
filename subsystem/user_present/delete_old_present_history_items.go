package user_present

import (
	"elichika/userdata"
	"elichika/utils"
)

// Keep only the items that the present history can show, call this after receiving presents.
func DeleteOldPresentHistoryItems(session *userdata.Session) {
	// tables are created without an index, and existing databases don't have this one
	_, err := session.Db.Exec("CREATE INDEX IF NOT EXISTS i_present_history_item ON u_present_history_item (user_id, history_created_at)")
	utils.CheckErr(err)
	_, err = session.Db.Exec("DELETE FROM u_present_history_item WHERE user_id = ? AND rowid NOT IN "+
		"(SELECT rowid FROM u_present_history_item WHERE user_id = ? ORDER BY history_created_at DESC, rowid DESC LIMIT ?)",
		session.UserId, session.UserId, PresentsPerPageCount)
	utils.CheckErr(err)
}
