package notice

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/handler/common"
	"elichika/router"
	"elichika/subsystem/notice"
	"elichika/subsystem/user_gacha"
	"elichika/utils"

	"encoding/json"
	"time"

	"github.com/gin-gonic/gin"
)

// title and text of a notice that has no details, by language
var noDetailTexts = map[string][2]string{
	"en": {"Notice", "There are no details for this notice."},
	"ja": {"お知らせ", "このお知らせに詳細はありません。"},
	"ko": {"공지사항", "이 공지에는 세부 내용이 없습니다."},
	"zh": {"公告", "此公告沒有詳細內容。"},
}

// the notices of the gacha banners and the ones that the server owner wrote have details
func fetchNoticeDetail(ctx *gin.Context) {
	req := request.FetchNoticeDetailRequest{}
	err := json.Unmarshal(*ctx.MustGet("reqBody").(*json.RawMessage), &req)
	utils.CheckErr(err)

	gamedata := ctx.MustGet("gamedata").(*gamedata.Gamedata)
	// the gamedata can be in another language if the server doesn't load the one of the player
	language := ctx.DefaultQuery("l", "ja")
	detail := user_gacha.GetGachaNotice(gamedata, language, req.NoticeId)
	if detail == nil {
		detail = notice.GetNoticeDetail(req.NoticeId)
	}
	if detail == nil {
		texts, exist := noDetailTexts[language]
		if !exist {
			texts = noDetailTexts["en"]
		}
		detail = &client.NoticeDetail{
			NoticeId:   req.NoticeId,
			Category:   enum.NoticeTagCategoryInformation,
			Title:      client.LocalizedText{DotUnderText: texts[0]},
			DetailText: client.LocalizedText{DotUnderText: texts[1]},
			Date:       time.Now().Unix(),
		}
	}

	common.JsonResponse(ctx, response.FetchNoticeDetailResponse{Notice: *detail})
}

func init() {
	router.AddHandler("/", "POST", "/notice/fetchNoticeDetail", fetchNoticeDetail)
}
