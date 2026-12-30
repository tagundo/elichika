package user

import (
	"elichika/locale"
	"elichika/requestlog"
	"elichika/router"
	"elichika/shutdown"
	"elichika/userdata"
	"elichika/utils"
	"elichika/webui/webui_utils"

	"bytes"
	"encoding/base64"
	"log"
	"strconv"
	"strings"

	"github.com/gin-gonic/gin"
)

func userInitial(ctx *gin.Context) {
	if shutdown.IsShutdown() {
		ctx.Abort()
		return
	}
	shutdown.StartConnection()
	defer shutdown.FinishConnection()

	lang, _ := ctx.GetQuery("l")
	if lang == "" {
		lang = "en"
	}
	ctx.Set("locale", locale.Locales[lang])
	ctx.Set("gamedata", locale.Locales[lang].Gamedata)
	ctx.Set("dictionary", locale.Locales[lang].Dictionary)

	var session *userdata.Session
	defer func() { session.Close() }()
	if ctx.Request.Method == "POST" {
		log.Println("Accepting: ", requestlog.Address(ctx.Request.URL))
		form, err := ctx.MultipartForm()
		utils.CheckErr(err)
		ctx.Set("form", form)
		userIdString, exist := form.Value["user_id"]
		if exist {
			userId, err := strconv.Atoi(userIdString[0])
			utils.CheckErr(err)
			ctx.Set("user_id", userId)
			session = userdata.GetSession(ctx, int32(userId))
			if !strings.HasPrefix(ctx.Request.URL.String(), "/webui/user/login") {
				if !webui_utils.LocalTrusted(ctx) {
					sessionKey, err := base64.StdEncoding.DecodeString(ctx.PostForm("user_session_key"))
					if err != nil || session == nil || !bytes.Equal(sessionKey, session.SessionKey()) {
						ctx.AbortWithStatus(403)
						return
					}
				}
			} else {
				if session != nil {
					session.SessionType = userdata.SessionTypeLogin
				}
			}
		}
		ctx.Set("session", session)
	}
	ctx.Next()
}

func init() {
	router.AddInitialHandler("/webui/user", userInitial)
}
