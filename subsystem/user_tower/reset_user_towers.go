package user_tower

import (
	"elichika/userdata"
	"elichika/utils"
)

// Remove everything that this user did in all the towers.
func ResetUserTowers(session *userdata.Session) {
	for _, table := range []string{"u_tower", "u_tower_card_used_count", "u_tower_voltage_ranking_score"} {
		_, err := session.Db.Table(table).Where("user_id = ?", session.UserId).Delete()
		utils.CheckErr(err)
	}
	// built again without this user, or with it if this request fails
	ResetRankings()
	session.MarkRankingChanged()
}
