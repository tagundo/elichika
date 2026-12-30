package admin

import (
	"elichika/i18n"
	"elichika/router"
	"elichika/subsystem/notice"
	"elichika/webui/webui_utils"

	"errors"
	"fmt"
	"html"
	"net/http"
	"strconv"
	"time"

	"github.com/gin-gonic/gin"
)

// The admin notice manager adds and deletes the notices that players read in the game.

func NoticeManager(ctx *gin.Context) {
	ctx.Header("Content-Type", "text/html")
	lang := webui_utils.Lang(ctx)
	// the page is only loaded again after a notice was added, so a text that was refused is not lost
	body := `<head><meta name="viewport" content="width=device-width, initial-scale=1"/></head>
	<div>` + i18n.T(lang, "Every player can read these notices in the game, on the Notices screen. They are shown as written in every language.") + `</div>
	<div>` + fmt.Sprintf(i18n.T(lang, "The game lists the newest %d."), notice.MaxListedNotices) + `</div>
	<form id="notice_form" autocomplete="off" onsubmit="return false">
	<div><label>` + i18n.T(lang, "Title") + `</label><input type="text" name="title" maxlength="` + strconv.Itoa(notice.MaxTitleLength) + `" required/></div>
	<div><label>` + i18n.T(lang, "Text") + `</label><textarea name="text" rows="10" maxlength="` + strconv.Itoa(notice.MaxTextLength) + `" required></textarea></div>
	</form>
	<div><button type="button" data-added="` + html.EscapeString(i18n.T(lang, "Notice added.")) + `" onclick="submit_form('notice_form', './add_notice' + window.location.search, false, (result) => { if (result.response == this.dataset.added) location.reload() })">` + i18n.T(lang, "Add notice") + `</button></div>`
	notices := notice.GetNotices()
	if len(notices) == 0 {
		body += `<div>` + i18n.T(lang, "No notices.") + `</div>`
	} else {
		body += `<table><tr><th>` + i18n.T(lang, "Date") + `</th><th>` + i18n.T(lang, "Notice") + `</th><th></th></tr>`
		for _, item := range notices {
			id := strconv.Itoa(int(item.Id))
			confirm := fmt.Sprintf(i18n.T(lang, "Delete the notice \"%s\"?"), item.Title)
			body += `<tr><td>` + time.Unix(item.CreatedAt, 0).Format("2006-01-02 15:04") + `</td><td><details><summary>` + html.EscapeString(item.Title) +
				`</summary><div style="white-space: pre-wrap">` + html.EscapeString(item.Text) + `</div></details></td><td>` +
				`<form id="delete_notice_` + id + `"><input type="hidden" name="notice_id" value="` + id + `"/></form>` +
				`<button type="button" data-confirm="` + html.EscapeString(confirm) + `" onclick="if (confirm(this.dataset.confirm)) submit_form('delete_notice_` + id +
				`', './delete_notice' + window.location.search, false, () => location.reload())">` + i18n.T(lang, "Delete") + `</button></td></tr>`
		}
		body += `</table>`
	}
	ctx.HTML(http.StatusOK, "logged_in_admin.html", gin.H{
		"body": body,
		"lang": lang,
	})
}

func AddNotice(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	err := notice.AddNotice(ctx.PostForm("title"), ctx.PostForm("text"), time.Now())
	message := ""
	switch {
	case err == nil:
		message = i18n.T(lang, "Notice added.")
	case errors.Is(err, notice.ErrEmpty):
		message = i18n.T(lang, "Nothing was added: write a title and a text.")
	case errors.Is(err, notice.ErrTitleTooLong):
		message = fmt.Sprintf(i18n.T(lang, "Nothing was added: the title can have at most %d characters."), notice.MaxTitleLength)
	case errors.Is(err, notice.ErrTextTooLong):
		message = fmt.Sprintf(i18n.T(lang, "Nothing was added: the text can have at most %d characters."), notice.MaxTextLength)
	default:
		message = i18n.T(lang, "The notice was not added: ") + err.Error()
	}
	webui_utils.CommonResponse(ctx, message, "")
}

func DeleteNotice(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	id, err := strconv.ParseInt(ctx.PostForm("notice_id"), 10, 32)
	exist := false
	if err == nil {
		exist, err = notice.DeleteNotice(int32(id))
	}
	message := i18n.T(lang, "Notice deleted.")
	if err != nil {
		message = i18n.T(lang, "The notice was not deleted: ") + err.Error()
	} else if !exist {
		message = i18n.T(lang, "That notice no longer exists.")
	}
	webui_utils.CommonResponse(ctx, message, "")
}

func init() {
	router.AddHandler("/webui/admin", "GET", "/notice_manager", NoticeManager)
	router.AddHandler("/webui/admin", "POST", "/add_notice", AddNotice)
	router.AddHandler("/webui/admin", "POST", "/delete_notice", DeleteNotice)
}
