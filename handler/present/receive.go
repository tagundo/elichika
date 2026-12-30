package present

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/handler/common"
	"elichika/router"
	"elichika/subsystem/user_present"
	"elichika/userdata"
	"elichika/utils"

	"encoding/json"

	"github.com/gin-gonic/gin"
)

func receive(ctx *gin.Context) {
	req := request.ReceivePresentRequest{}
	err := json.Unmarshal(*ctx.MustGet("reqBody").(*json.RawMessage), &req)
	utils.CheckErr(err)

	session := ctx.MustGet("session").(*userdata.Session)

	resp := response.ReceivePresentResponse{
		UserModelDiff: &session.UserModel,
	}

	for _, id := range req.Ids.Slice {
		user_present.Receive(session, id, &resp)
	}
	user_present.DeleteOldPresentHistoryItems(session)

	// This looks up texts in the dictionary, which can't be used by two requests at the same time.
	// Other requests wait for this one until it's finalized.
	resp.PresentHistoryItems = user_present.FetchPresentHistoryItems(session)
	session.Finalize()
	resp.PresentItems = user_present.FetchPresentItems(session)
	resp.PresentCount = user_present.FetchPresentCount(session)
	common.JsonResponse(ctx, &resp)
}

func init() {
	router.AddHandler("/", "POST", "/present/receive", receive)
}
