package user_content

import (
	"elichika/client"
	"elichika/config"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/userdata"
	"elichika/utils"

	"slices"

	"xorm.io/xorm"
)

// These are all the tickets that the game gives. The other ones belong to old campaigns: nothing
// gives them, and there is nothing to use them for.
var givenGachaTickets = []int32{9000, 9002, 9003, 9015, 9024, 9027, 9033, 9039, 9043, 9044, 9045}

// These are in the table of the exchange currencies, but they are not items of the player.
var notOwnedExchangeEventPoints = []int32{
	1200,  // gold, it's a part of the user status
	21011, // from a campaign that only some regions had, nothing gives it
}

func hasDefaultAmount(content client.Content) bool {
	switch content.ContentType {
	case enum.ContentTypeGachaTicket:
		return slices.Contains(givenGachaTickets, content.ContentId)
	case enum.ContentTypeExchangeEventPoint:
		return !slices.Contains(notOwnedExchangeEventPoints, content.ContentId)
	case enum.ContentTypeGachaPoint: // see getGachaPointIds
		return false
	default:
		return userModelField[content.ContentType] != ""
	}
}

// Every gacha had its own points. Only the trades know all of them, m_gacha_point_setting has just the names.
func getGachaPointIds(gamedata *gamedata.Gamedata) []int32 {
	ids := []int32{}
	var err error
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		err = session.Table("m_trade").Where("source_content_type = ?", enum.ContentTypeGachaPoint).
			Distinct("source_content_id").OrderBy("source_content_id").Find(&ids)
	})
	utils.CheckErr(err)
	return ids
}

// Store the default amount of every item for a new account.
// Without the rows the client shows 0 of an item until the server adds or removes some of it, and
// GetUserContent only then starts from the default amount.
func InsertDefaultContents(session *userdata.Session) {
	amount := *config.Conf.DefaultContentAmount
	if amount == 0 { // the same as having no row
		return
	}
	type userContent struct {
		UserId         int32 `xorm:"'user_id'"`
		client.Content `xorm:"extends"`
	}
	rows := []userContent{}
	add := func(contentType, contentId int32) {
		rows = append(rows, userContent{
			UserId:  session.UserId,
			Content: client.Content{ContentType: contentType, ContentId: contentId, ContentAmount: amount},
		})
	}
	for _, contents := range session.Gamedata.ContentsByContentType {
		for _, content := range contents {
			if hasDefaultAmount(*content) {
				add(content.ContentType, content.ContentId)
			}
		}
	}
	for _, id := range getGachaPointIds(session.Gamedata) {
		add(enum.ContentTypeGachaPoint, id)
	}
	const batch = 200 // SQLite limits the number of values in one statement
	for len(rows) > 0 {
		count := min(batch, len(rows))
		_, err := session.Db.Table("u_content").Insert(rows[:count])
		utils.CheckErr(err)
		rows = rows[count:]
	}
}
