package voltage_ranking

import (
	"elichika/userdata"
	"elichika/userdata/database"
	"elichika/utils"
)

type UserVoltageRanking = database.UserVoltageRanking

func SetVoltageRanking(session *userdata.Session, userVoltageRanking UserVoltageRanking) {
	session.MarkRankingChanged()
	GetRankingByLiveDifficultyId(session, userVoltageRanking.LiveDifficultyId).
		Update(userVoltageRanking.UserId, userVoltageRanking.VoltagePoint)
	affected, err := session.Db.Table("u_voltage_ranking").
		Where("user_id = ? AND live_difficulty_id = ?", userVoltageRanking.UserId, userVoltageRanking.LiveDifficultyId).
		AllCols().Update(&userVoltageRanking)
	utils.CheckErr(err)
	if affected == 0 {
		_, err = session.Db.Table("u_voltage_ranking").Insert(&userVoltageRanking)
		utils.CheckErr(err)
	}
	removeHiddenDecks(session, userVoltageRanking.LiveDifficultyId)
}

// The deck is almost all of the size of a record, and only the decks of the first places can be seen.
// The scores stay, because a player moves up when an account above is deleted.
func removeHiddenDecks(session *userdata.Session, liveDifficultyId int32) {
	_, err := session.Db.Exec(`UPDATE u_voltage_ranking SET deck_detail = NULL
		WHERE live_difficulty_id = ? AND deck_detail IS NOT NULL AND user_id NOT IN (
			SELECT user_id FROM u_voltage_ranking WHERE live_difficulty_id = ?
			ORDER BY voltage_point DESC, user_id LIMIT ?)`, liveDifficultyId, liveDifficultyId, VoltageRankingLimit)
	utils.CheckErr(err)
}
