package userdata

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/utils"

	"time"
)

func (session *Session) GetLoginResponse() response.LoginResponse {
	login := response.LoginResponse{}
	exists, err := session.Db.Table("u_login").Where("user_id = ?", session.UserId).Get(&login)
	utils.CheckErr(err)
	if !exists {
		login = response.LoginResponse{
			IsPlatformServiceLinked: true,
			LastTimestamp:           time.Now().UnixMilli(),
			CheckMaintenance:        true,
			FromEea:                 false,
		}
		login.ReproInfo.GroupNo = 1
		GenericDatabaseInsert(session, "u_login", login)
	}
	return login
}

func (session *Session) UpdateLoginData(login response.LoginResponse) {
	affected, err := session.Db.Table("u_login").Where("user_id = ?", session.UserId).AllCols().Update(&login)
	utils.CheckErr(err)
	if affected == 0 {
		GenericDatabaseInsert(session, "u_login", login)
	}
}

func (session *Session) Login() response.LoginResponse {
	// perform a login, load the relevant data into UserModel and load login data into login
	login := session.GetLoginResponse()
	login.UserModel = &session.UserModel

	if session.UserStatus.LastLoginAt < utils.BeginOfDay(session.Time).Unix() { // new day
		session.UserStatus.LoginDays++
	}
	session.UserStatus.LastLoginAt = session.Time.Unix()
	session.SessionType = SessionTypeLogin
	session.SendMissionDetail = true
	session.GenerateNewSessionKey()
	for _, populator := range populators {
		populator(session)
	}
	session.grantScopedMvSuits()
	session.grantDefaultUnlocks()
	session.NormalizeTutorialState()
	// only this part is necessary
	login.MemberLovePanels.Slice = session.MemberLovePanels
	return login
}

func (session *Session) grantScopedMvSuits() {
	if session.Gamedata == nil {
		return
	}
	owned := &session.UserModel.UserSuitBySuitId
	for _, id := range session.Gamedata.ScopedMvSuitIDs {
		if _, exists := owned.Get(id); exists {
			continue
		}
		// Login commits status and authentication itself, so write the grant in
		// the same transaction and include it in this response's complete model.
		suit := client.UserSuit{SuitMasterId: id}
		GenericDatabaseInsert(session, "u_suit", suit)
		owned.Set(id, suit)
	}
}

func (session *Session) populateDefaultSuits() {
	if session.Gamedata == nil {
		return
	}
	for id := range session.Gamedata.Suit {
		if _, exists := session.UserModel.UserSuitBySuitId.Get(id); !exists {
			session.UserModel.UserSuitBySuitId.Set(id, client.UserSuit{
				SuitMasterId: id,
				IsNew:        false,
			})
		}
	}
}

func (session *Session) populateDefaultCustomBackgrounds() {
	if session.Gamedata == nil {
		return
	}
	for id := range session.Gamedata.CustomBackground {
		if _, exists := session.UserModel.UserCustomBackgroundById.Get(id); !exists {
			session.UserModel.UserCustomBackgroundById.Set(id, client.UserCustomBackground{
				CustomBackgroundMasterId: id,
				IsNew:                    false,
			})
		}
	}
}

func (session *Session) populateDefaultEmblems() {
	if session.Gamedata == nil {
		return
	}
	for id := range session.Gamedata.Emblem {
		if _, exists := session.UserModel.UserEmblemByEmblemId.Get(id); !exists {
			session.UserModel.UserEmblemByEmblemId.Set(id, client.UserEmblem{
				EmblemMId: id,
				IsNew:     false,
			})
		}
	}
}

func (session *Session) populateDefaultReferenceBooks() {
	if session.Gamedata == nil {
		return
	}
	for id := range session.Gamedata.ReferenceBook {
		if _, exists := session.UserModel.UserReferenceBookById.Get(id); !exists {
			session.UserModel.UserReferenceBookById.Set(id, client.UserReferenceBook{
				ReferenceBookId: id,
			})
		}
	}
}

func (session *Session) populateDefaultUnlockScenes() {
	for sceneType := enum.UnlockSceneTypeLesson; sceneType <= enum.UnlockSceneTypeMemberGuild; sceneType++ {
		if _, exists := session.UserModel.UserUnlockScenesByEnum.Get(sceneType); !exists {
			session.UserModel.UserUnlockScenesByEnum.Set(sceneType, client.UserUnlockScene{
				UnlockSceneType: sceneType,
				Status:          enum.UnlockSceneStatusOpened,
			})
		}
	}
}

func (session *Session) grantDefaultUnlocks() {
	session.populateDefaultSuits()
	session.populateDefaultCustomBackgrounds()
	session.populateDefaultEmblems()
	session.populateDefaultReferenceBooks()
	session.populateDefaultUnlockScenes()
}
