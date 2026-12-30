package user

import (
	"elichika/config"
	"elichika/enum"
	"elichika/i18n"
	"elichika/nativeaccess"
	"elichika/router"
	"elichika/subsystem/user_authentication"
	"elichika/userdata"
	"elichika/utils"
	"elichika/webui/webui_utils"

	"encoding/base64"
	"encoding/json"
	"net/http"

	"github.com/gin-gonic/gin"
)

func Login(ctx *gin.Context) {
	var respString string
	resp := webui_utils.Response{}

	userPassword := ctx.PostForm("user_password")

	session := ctx.MustGet("session").(*userdata.Session)

	if session == nil {
		resp.Error = &respString
		*resp.Error = i18n.T(webui_utils.Lang(ctx), "User doesn't exist!")
	} else if !nativeaccess.Authorized(ctx) && !user_authentication.CheckPassWord(session, userPassword) {
		resp.Error = &respString
		*resp.Error = i18n.T(webui_utils.Lang(ctx), "Wrong password!")
	} else if !nativeaccess.Authorized(ctx) && session.UserStatus.TutorialPhase != enum.TutorialPhaseTutorialEnd {
		resp.Error = &respString
		*resp.Error = i18n.T(webui_utils.Lang(ctx), "Finish the tutorial (in game) first before using the WebUI!")
	} else {
		// TODO: invalidating existing sessions is kinda annoying, maybe we can put it in the news instead?
		// session.GenerateNewSessionKey()
		// session.Finalize()
		resp.Response = &respString
		*resp.Response = base64.StdEncoding.EncodeToString(session.SessionKey())
	}

	jsonBytes, err := json.Marshal(resp)
	utils.CheckErr(err)

	ctx.Header("Content-Type", "application/json")
	ctx.String(http.StatusOK, string(jsonBytes))
}

func init() {
	router.AddSpecialSetup("/webui/user", func(group *gin.RouterGroup) {
		group.StaticFile("/login", config.RootPath+"webui/user/login.html")
	})
	router.AddHandler("/webui/user", "POST", "/login", Login)
}
