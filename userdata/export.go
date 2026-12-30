package userdata

import (
	"elichika/subsystem/managedcredential"
	"elichika/userdata/database"
	"elichika/utils"

	"os"
	"reflect"

	"xorm.io/xorm"
)

// export to .db one user

func (session *Session) ExportDb() []byte {
	fileName := writeTemporaryDatabase(session.UserId, nil)
	defer os.Remove(fileName)
	engine, err := xorm.NewEngine("sqlite", fileName)
	utils.CheckErr(err)
	defer engine.Close()
	engine.SetMaxOpenConns(1)
	engine.SetMaxIdleConns(1)
	database.InitTables(engine)

	writeSession := engine.NewSession()
	defer writeSession.Close()
	err = writeSession.Begin()
	utils.CheckErr(err)
	for table, inter := range database.UserDataTableNameToInterface {
		if table == "u_friend_status" || table == "u_member_guild_daily_coop_point" || table == "u_authentication" || table == "u_pass_word" || table == managedcredential.Table {
			// do not extract this info as it is server side only, and importing friend connection lead to bad data
			// the login is not imported either, and it should not be in a file that might be shared
			continue
		}
		rows := reflect.New(reflect.SliceOf(reflect.TypeOf(inter)))
		err := session.Db.Table(table).Where("user_id = ?", session.UserId).Find(rows.Interface())
		utils.CheckErr(err)
		// we have to insert one by one, otherwise we mgiht get too many variable
		sz := reflect.Indirect(rows).Len()
		for i := 0; i < sz; i++ {
			_, err := writeSession.Table(table).Insert(reflect.Indirect(rows).Index(i).Interface())
			utils.CheckErr(err)
		}
	}
	utils.CheckErr(writeSession.Commit())
	utils.CheckErr(writeSession.Close())
	utils.CheckErr(engine.Close())
	bytes, err := os.ReadFile(fileName)
	utils.CheckErr(err)
	return bytes
}
