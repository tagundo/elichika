package login

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/config"
	"elichika/enum"
	"elichika/generic"
	"elichika/handler/common"
	"elichika/router"
	"elichika/subsystem/user_live"
	"elichika/subsystem/user_live_mv"
	"elichika/userdata"
	"elichika/utils"

	"encoding/json"
	"fmt"

	"github.com/gin-gonic/gin"
)

func login(ctx *gin.Context) {
	req := request.LoginRequest{}
	err := json.Unmarshal(*ctx.MustGet("reqBody").(*json.RawMessage), &req)
	utils.CheckErr(err)

	session := ctx.MustGet("session").(*userdata.Session)

	ctx.Set("sign_key", session.AuthorizationKey())
	if session.AuthenticationData.AuthorizationCount+1 != req.AuthCount { // wrong authcount
		common.AlternativeJsonResponse(ctx, response.InvalidAuthCountResponse{
			AuthorizationCount: session.AuthenticationData.AuthorizationCount,
		})
		return
	} else {
		session.AuthenticationData.AuthorizationCount++
	}

	// log.Println("User logins: ", userId)

	resp := session.Login()
	session.NormalizeHomeSuits()
	session.NormalizeLiveCharts()
	resp.SessionKey = session.EncodedSessionKey(req.Mask)
	resp.LiveResume = liveResume(session)
	resp.CheckMaintenance = true
	previewModel, err := user_live_mv.NativePreviewLoginModel(session.UserId, resp.UserModel)
	utils.CheckErr(err)
	wire := resp
	wire.UserModel = previewModel
	common.JsonResponse(ctx, &wire)

	{
		backupText, err := json.Marshal(resp)
		utils.CheckErr(err)
		utils.WriteAllText(fmt.Sprint(config.UserDataBackupPath, "login_", session.UserId, ".json"), string(backupText))
	}
}

// liveResume offers the live the account did not finish.
func liveResume(session *userdata.Session) generic.Nullable[client.LiveResume] {
	none := generic.Nullable[client.LiveResume]{}
	exist, _, startLiveRequest := user_live.LoadUserLive(session)
	if !exist {
		return none
	}
	liveDifficulty := session.Gamedata.LiveDifficulty[startLiveRequest.LiveDifficultyId]
	if liveDifficulty == nil {
		// An added song that this region does not have, or not any more. The account is the same in
		// both regions, so the live stays for the other one until the next live replaces it.
		return none
	}
	if (liveDifficulty.UnlockPattern == enum.LiveUnlockPatternCoopOnly) ||
		(liveDifficulty.UnlockPattern == enum.LiveUnlockPatternTowerOnly) {
		// just cancel this as it's not a relevant live (event and such)
		user_live.ClearUserLive(session)
		return none
	}
	return generic.NewNullable(client.LiveResume{
		LiveDifficultyId: startLiveRequest.LiveDifficultyId,
		DeckId:           startLiveRequest.DeckId,
		ConsumedLp:       liveDifficulty.ConsumedLP, // this thing is only to show how much lp is spent
	})
}

func init() {
	router.AddHandler("/", "POST", "/login/login", login)
}
