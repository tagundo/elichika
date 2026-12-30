package notice

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/handler/common"
	"elichika/router"
	"elichika/subsystem/notice"

	"github.com/gin-gonic/gin"
)

func fetchNotice(ctx *gin.Context) {
	// there is no request body

	resp := response.FetchNoticeResponse{
		NoticeNoCheckAt: 2019600000, // this is used to check if news are already displayed for today
	}
	summaries := notice.GetNoticeSummaries()
	for i := int32(1); i <= 5; i++ {
		list := client.NoticeList{
			Category: i,
		}
		if (i == enum.NoticeSubCategoryNews || i == enum.NoticeSubCategoryInformation) && summaries.Size() > 0 {
			// everything is on one page, so the client has no reason to call /notice/fetchNoticeList
			list.CurrentPage = 1
			list.MaxPage = 1
			list.MaxIndex = int32(summaries.Size())
			list.Notices = summaries
		}
		resp.NoticeLists.Set(i, list)
	}
	common.JsonResponse(ctx, &resp)
}

func init() {
	router.AddHandler("/", "POST", "/notice/fetchNotice", fetchNotice)
}
