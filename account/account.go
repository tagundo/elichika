package account

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/i18n"
	"elichika/subsystem/user_content"
	"elichika/userdata"
	"elichika/utils"

	"encoding/json"
	"fmt"

	"github.com/gin-gonic/gin"
)

// this package is for exporting account data from db to jsons and parsing them back.
// this can help with keeping progress even if database is completely changed.
// the jsons will be response data from the servers, which contain is the response of:
// - /login/login: login data, contain pretty much everythings, required for account restoration
// there can be other info stored in other network endpoint, but they are not taken care of for now.
// it's better to just use the userdata.db format as it contain everything and is more lightweight.
// TODO(extra): Maybe implement a system that read from various json and accept delta patching.
// That won't be too helpful as an exporting format, but it can help with people who have recorded network data
// (which is admitedly very small).

// export login data to json string to write to file or to return to webui
func ExportLoginJson(session *userdata.Session) []byte {
	loginData := session.Login()
	text, err := json.Marshal(loginData)
	utils.CheckErr(err)
	return text
}

// Replace the game data of the account with the one in the login data.
// Nothing is changed if the file can't be used.
// Return the response and the error, one of them is nil.
func ImportUserJson(ctx *gin.Context, loginJson []byte) (*string, *string) {
	return ImportUserJsonLocalized(ctx, loginJson, i18n.DefaultLanguage)
}

func ImportUserJsonLocalized(ctx *gin.Context, loginJson []byte, lang string) (*string, *string) {
	t := func(text string) string { return i18n.T(lang, text) }
	loginData := response.LoginResponse{}
	loginData.UserModel = new(client.UserModel)
	resp := new(string)

	err := json.Unmarshal(loginJson, &loginData)
	if err != nil {
		*resp = t("Error: the file is not valid login data, nothing was changed.")
		return nil, resp
	}
	// Any other .json is also read without an error, it just has none of the data.
	// An account always has members and cards.
	if (loginData.UserModel == nil) || (loginData.UserModel.UserMemberByMemberId.Size() == 0) ||
		(loginData.UserModel.UserCardByCardId.Size() == 0) {
		*resp = t("Error: the file doesn't contain the login data of an account, nothing was changed.")
		return nil, resp
	}

	session := ctx.MustGet("session").(*userdata.Session)
	session.DeleteUserGameData()
	session.ImportLoginData(ctx, &loginData)

	// insert training tree data to make training consistent
	solver := TrainingTreeSolver{}
	solver.LoadUserLogin(&loginData)
	unknownCards := 0
	for i, card := range loginData.UserModel.UserCardByCardId.Map {
		if session.Gamedata.Card[i] == nil {
			unknownCards++ // there is no training tree for this card, keep it as it is
			continue
		}
		solver.SolveCard(session, *card)
	}
	// update term of use and stuff

	// actually populate the tracking field so we can import items
	user_content.PopulateGenericContentDiffFromUserModel(session)
	session.Finalize()
	*resp = t("Imported json data")
	if unknownCards > 0 {
		*resp += "\n" + fmt.Sprintf(t("%d cards are not in the game data of this server."), unknownCards)
	}
	return resp, nil
}
