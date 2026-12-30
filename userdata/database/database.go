package database

import (
	"elichika/log"
	"elichika/utils"

	"xorm.io/xorm"
)

// This package handle the userdata database, from setting them up to updating them.
// Eventually it should be named userdata / userdatabase, while the current package should be named usermodel or something like that

var (
	Engine                       *xorm.Engine
	UserDataTableNameToInterface = map[string]interface{}{}
)

func AddTable(tableName string, structure interface{}) {
	_, exist := UserDataTableNameToInterface[tableName]
	if exist {
		log.Panic("table name already used: " + tableName)
	}
	UserDataTableNameToInterface[tableName] = structure
}

func InitTable(session *xorm.Session, tableName string, structure interface{}) {
	exist, err := session.Table(tableName).IsTableExist(tableName)
	utils.CheckErr(err)

	if !exist {
		log.Println("Creating new table:", tableName)
		err = session.Table(tableName).CreateTable(structure)
		utils.CheckErr(err)
	}
}

// The first tables have no primary key, so reading the rows of one user would read the rows of everyone.
// The indexes are not unique because an existing database can have the same row twice.
var userDataIndexes = []string{
	"CREATE INDEX IF NOT EXISTS i_u_content ON u_content (user_id, content_type, content_id)",
	"CREATE INDEX IF NOT EXISTS i_u_card_training_tree_cell ON u_card_training_tree_cell (user_id, card_master_id)",
	"CREATE INDEX IF NOT EXISTS i_u_event_mining_music_best_score ON u_event_mining_music_best_score (user_id)",
	"CREATE INDEX IF NOT EXISTS i_u_voltage_ranking ON u_voltage_ranking (live_difficulty_id, voltage_point DESC, user_id)",
}

func InitTables(engine *xorm.Engine) {
	session := engine.NewSession()
	session.Begin()
	defer session.Close()
	for tableName, structure := range UserDataTableNameToInterface {
		InitTable(session, tableName, structure)
	}
	for _, index := range userDataIndexes {
		_, err := session.Exec(index)
		utils.CheckErr(err)
	}
	session.Commit()
}
