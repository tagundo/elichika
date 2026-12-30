package userdata

import (
	"elichika/client/response"
	"elichika/config"
	"elichika/enum"
	"elichika/i18n"
	"elichika/log"
	"elichika/subsystem/managedcredential"
	"elichika/userdata/database"
	"elichika/utils"

	"fmt"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"time"

	"github.com/gin-gonic/gin"
	"xorm.io/xorm"
)

func (session *Session) ImportLoginData(ctx *gin.Context, loginData *response.LoginResponse) {
	session.SessionType = SessionTypeImportAccount
	if session.Ctx != ctx {
		log.Panic("context changed")
	}
	session.UserModel = *loginData.UserModel
	session.UserStatus = &session.UserModel.UserStatus
	NormalizeUserRankExp(session.UserStatus, session.Gamedata)
	session.MemberLovePanels = loginData.MemberLovePanels.Slice
	// the result of a lesson that wasn't confirmed yet is not part of the login data,
	// so the client must not be sent to the result screen
	if session.UserStatus.LessonResumeStatus == enum.TopPriorityProcessStatusLesson {
		session.UserStatus.LessonResumeStatus = enum.TopPriorityProcessStatusNone
	}
}

// Tables that are not taken from an uploaded database:
// - the login of the account that is logged in is kept
// - friends are shared with other users of the server the file is from
// - the daily channel points belong to the server and not to a user
var notImportedTables = map[string]bool{
	"u_pass_word":                     true,
	"u_authentication":                true,
	"u_friend_status":                 true,
	"u_member_guild_daily_coop_point": true,
	managedcredential.Table:           true,
}

// Replace the game data of this account with the one in the uploaded database.
// Nothing is changed if the file can't be used: the session is only committed at the end.
// Return the response and the error, one of them is nil.
func (session *Session) ImportDatabaseData(ctx *gin.Context, bytes []byte) (*string, *string) {
	return session.ImportDatabaseDataLocalized(ctx, bytes, i18n.DefaultLanguage)
}

func (session *Session) ImportDatabaseDataLocalized(ctx *gin.Context, bytes []byte, lang string) (*string, *string) {
	t := func(text string) string { return i18n.T(lang, text) }
	resp := new(string)
	session.SessionType = SessionTypeDirectDbWrite
	if session.Ctx != ctx {
		log.Panic("context changed")
	}
	fileName := writeTemporaryDatabase(session.UserId, bytes)
	defer os.Remove(fileName)
	engine, err := xorm.NewEngine("sqlite", fileName)
	utils.CheckErr(err)
	// the file can't be removed on Windows while it is still open
	defer engine.Close()
	engine.SetMaxOpenConns(1)
	engine.SetMaxIdleConns(1)

	// the file can be from another version, or not be a database at all
	columnsByTable, err := readColumns(engine)
	if err != nil {
		*resp = t("Error: the uploaded file is not a readable database, nothing was changed.")
		return nil, resp
	}

	readSession := engine.NewSession()
	defer readSession.Close()
	err = readSession.Begin()
	utils.CheckErr(err)

	// a server's own database also has the accounts of its other players, and rows of nobody (id 0) from older versions
	userIds := []int32{}
	if _, exist := columnsByTable["u_status"]; exist {
		err = readSession.Table("u_status").Cols("user_id").Find(&userIds)
		if err != nil {
			*resp = fmt.Sprintf(t("Could not read table %s. Nothing was changed."), "u_status")
			return nil, resp
		}
	}
	if len(userIds) == 0 {
		*resp = t("Error: the uploaded database doesn't contain an account, nothing was changed.")
		return nil, resp
	}
	// allow importing from a separate user id to
	userId := userIds[0]
	if slices.Contains(userIds, session.UserId) {
		userId = session.UserId
	} else if len(userIds) > 1 {
		*resp = t("Error: uploaded database contain more than one user\nLoad it up with some other instance of elichika and extract only the user you want.")
		return nil, resp
	}

	session.DeleteUserGameData()
	for table, inter := range database.UserDataTableNameToInterface {
		columns, exist := columnsByTable[table]
		if notImportedTables[table] || !exist {
			continue
		}
		rows := reflect.New(reflect.SliceOf(reflect.TypeOf(inter)))
		// an older version might not have every column
		err := readSession.Table(table).Where("user_id = ?", userId).Cols(columns...).Find(rows.Interface())
		if err != nil {
			*resp = fmt.Sprintf(t("Could not read table %s. Nothing was changed."), table)
			return nil, resp
		}
		// we have to insert one by one, otherwise we might get too many variable
		sz := reflect.Indirect(rows).Len()
		for i := 0; i < sz; i++ {
			item := reflect.Indirect(rows).Index(i)
			item.FieldByName("UserId").Set(reflect.ValueOf(session.UserId))

			_, err := session.Db.Table(table).Insert(item.Interface())
			utils.CheckErr(err)
		}
	}
	session.Finalize()
	*resp = fmt.Sprintf(t("Imported user, old id: %d, new id: %d.\nNote that the authentication is the same with existing data (logged into webui), not imported data."), userId, session.UserId)
	return resp, nil
}

// Return the columns of each table. SQLite is asked for them, because xorm reads the
// CREATE TABLE statements itself and misunderstands the ones that other programs write.
func readColumns(engine *xorm.Engine) (map[string][]string, error) {
	rows, err := engine.QueryString(`SELECT t.name AS table_name, c.name AS column_name
		FROM sqlite_master AS t JOIN pragma_table_info(t.name) AS c WHERE t.type = 'table'`)
	if err != nil {
		return nil, err
	}
	columnsByTable := map[string][]string{}
	for _, row := range rows {
		columnsByTable[row["table_name"]] = append(columnsByTable[row["table_name"]], row["column_name"])
	}
	return columnsByTable, nil
}

const temporaryDatabasePrefix = "account_transfer_"

func writeTemporaryDatabase(userId int32, bytes []byte) string {
	removeOldTemporaryDatabases()
	file, err := os.CreateTemp(temporaryDatabaseDirectory(), fmt.Sprintf("%s%d_*.db", temporaryDatabasePrefix, userId))
	utils.CheckErr(err)
	defer file.Close()
	_, err = file.Write(bytes)
	utils.CheckErr(err)
	return file.Name()
}

// a server that is killed during a transfer leaves its file behind
func removeOldTemporaryDatabases() {
	files, _ := filepath.Glob(filepath.Join(temporaryDatabaseDirectory(), temporaryDatabasePrefix+"*.db*"))
	for _, file := range files {
		info, err := os.Stat(file)
		if err == nil && time.Since(info.ModTime()) > time.Hour {
			os.Remove(file)
		}
	}
}

// next to the user database, as the default temporary directory isn't always usable on Android
func temporaryDatabaseDirectory() string {
	if config.RootPath == "" {
		return "."
	}
	return config.RootPath
}
