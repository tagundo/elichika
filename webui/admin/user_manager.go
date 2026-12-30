package admin

import (
	"elichika/i18n"
	"elichika/router"
	"elichika/userdata"
	"elichika/webui/webui_utils"

	"errors"
	"fmt"
	"html"
	"net/http"
	"strconv"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

// The admin user manager lists accounts and deletes one (userdata.DeleteAccount), or
// the ones that were never used (userdata.DeleteUnusedAccounts).

func lastLogin(user userdata.Account) string {
	if user.LastLoginAt <= 0 {
		return "-"
	}
	return time.Unix(user.LastLoginAt, 0).Format("2006-01-02 15:04")
}

// unusedAccountsSection lists the accounts that look unused, with one button that deletes exactly these.
func unusedAccountsSection(lang string) string {
	body := `<hr/><div><b>` + i18n.T(lang, "Unused accounts") + `</b></div>
	<div>` + i18n.T(lang, "Every new installation of the game creates an account, even if another account is used afterwards. Nothing is deleted automatically. An account is only listed here if all of this is true:") + `</div>
	<ul><li>` + strings.Join([]string{
		fmt.Sprintf(i18n.T(lang, "The last login is more than %d days ago, and there was none after the day it was created."), userdata.UnusedAccountDays),
		i18n.T(lang, "It never finished a live, a story or a lesson, and its cards were never trained."),
		i18n.T(lang, "It never scouted, and never received or spent an item, gold or gems."),
		i18n.T(lang, "It still has the name, the birthday, the profile, the partner, the outfits and the formations of a new account."),
		i18n.T(lang, "It has no password and no friends."),
	}, `</li><li>`) + `</li></ul>
	<div>` + i18n.T(lang, "Only looking around or watching MVs changes nothing in an account, so it can be listed after that.") + `</div>`
	users, err := userdata.ListUnusedAccounts(userdata.Engine, time.Now())
	if err != nil {
		return body + `<div>` + html.EscapeString(err.Error()) + `</div>`
	}
	if len(users) == 0 {
		return body + `<div>` + i18n.T(lang, "There are no unused accounts.") + `</div><hr/>`
	}
	count := fmt.Sprintf(i18n.T(lang, "Unused accounts found: %d"), len(users))
	if len(users) == userdata.UnusedAccountLimit {
		count += " " + i18n.T(lang, "(There can be more. They are shown after these are deleted.)")
	}
	body += `<div>` + count + `</div><table><tr><th>` + i18n.T(lang, "User ID") + `</th><th>` + i18n.T(lang, "Name") + `</th><th>` +
		i18n.T(lang, "Last login") + `</th></tr>`
	ids := []string{}
	for _, user := range users {
		id := strconv.Itoa(int(user.UserId))
		ids = append(ids, id)
		body += `<tr><td>` + id + `</td><td>` + html.EscapeString(user.Name) + `</td><td>` + lastLogin(user) + `</td></tr>`
	}
	confirm := fmt.Sprintf(i18n.T(lang, "Delete the %d listed accounts and their logins? This cannot be undone in the game."), len(users))
	return body + `</table><form id="delete_unused_users"><input type="hidden" name="user_ids" value="` + strings.Join(ids, ",") + `"/></form>` +
		`<div><button type="button" data-confirm="` + html.EscapeString(confirm) + `" onclick="if (confirm(this.dataset.confirm)) submit_form('delete_unused_users', './delete_unused_users' + window.location.search, false, () => location.reload())">` +
		fmt.Sprintf(i18n.T(lang, "Delete the %d listed accounts"), len(users)) + `</button></div>
	<div>` + i18n.T(lang, "One copy of the user database is saved for all of them. A device that still uses one of these accounts has to start with another one.") + `</div><hr/>`
}

func UserManager(ctx *gin.Context) {
	ctx.Header("Content-Type", "text/html")
	lang := webui_utils.Lang(ctx)
	users, err := userdata.ListAccounts(userdata.Engine)
	body := `<head><meta name="viewport" content="width=device-width, initial-scale=1"/></head>
	<div>` + i18n.T(lang, "Delete an account completely, including its login. A full copy of the user database is saved first; to undo, stop the server, delete userdata.db-journal if it exists, and put that file back as userdata.db.") + `</div>
	<div>` + fmt.Sprintf(i18n.T(lang, "Only the newest %d of these copies are kept. Older ones are removed when an account is deleted."), userdata.DeletedAccountBackupCount) + `</div>
	<div>` + i18n.T(lang, "Delete an account only while that player is not playing.") + `</div>`
	if err != nil {
		body += `<div>` + html.EscapeString(err.Error()) + `</div>`
	} else if len(users) == 0 {
		body += `<div>` + i18n.T(lang, "No accounts.") + `</div>`
	} else {
		body += unusedAccountsSection(lang)
		body += `<table><tr><th>` + i18n.T(lang, "User ID") + `</th><th>` + i18n.T(lang, "Name") + `</th><th>` +
			i18n.T(lang, "Last login") + `</th><th></th></tr>`
		for _, user := range users {
			id := strconv.Itoa(int(user.UserId))
			confirm := fmt.Sprintf(i18n.T(lang, "Delete account %d (%s) and its login? This cannot be undone in the game."), user.UserId, user.Name)
			body += `<tr><td>` + id + `</td><td>` + html.EscapeString(user.Name) + `</td><td>` + lastLogin(user) + `</td><td>` +
				`<form id="delete_user_` + id + `"><input type="hidden" name="user_id" value="` + id + `"/></form>` +
				`<button type="button" data-confirm="` + html.EscapeString(confirm) + `" onclick="if (confirm(this.dataset.confirm)) submit_form('delete_user_` + id +
				`', './delete_user' + window.location.search, false, () => location.reload())">` + i18n.T(lang, "Delete") + `</button></td></tr>`
		}
		body += `</table>`
	}
	ctx.HTML(http.StatusOK, "logged_in_admin.html", gin.H{
		"body": body,
		"lang": lang,
	})
}

func DeleteUser(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	userId, err := strconv.ParseInt(ctx.PostForm("user_id"), 10, 32)
	if err != nil {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Choose an account to delete."), "")
		return
	}
	backup, err := userdata.DeleteAccount(userdata.Engine, int32(userId), userdata.DeletedAccountBackupDir(), time.Now())
	switch {
	case errors.Is(err, userdata.ErrAccountNotFound):
		webui_utils.CommonResponse(ctx, i18n.T(lang, "That account no longer exists."), "")
	case err != nil:
		webui_utils.CommonResponse(ctx, i18n.T(lang, "The account was not deleted: ")+err.Error(), "")
	default:
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Deleted. Backup: ")+backup, "")
	}
}

// DeleteUnusedUsers deletes the accounts that the page listed. The ones that were used since then stay.
func DeleteUnusedUsers(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	userIds := []int32{}
	for _, id := range strings.Split(ctx.PostForm("user_ids"), ",") {
		userId, err := strconv.ParseInt(id, 10, 32)
		if err != nil {
			webui_utils.CommonResponse(ctx, i18n.T(lang, "Choose an account to delete."), "")
			return
		}
		userIds = append(userIds, int32(userId))
	}
	deleted, backup, err := userdata.DeleteUnusedAccounts(userdata.Engine, userIds, userdata.DeletedAccountBackupDir(), time.Now())
	switch {
	case errors.Is(err, userdata.ErrAccountNotFound):
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Nothing was deleted: none of these accounts is unused any more."), "")
	case err != nil:
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Nothing was deleted: ")+err.Error(), "")
	default:
		message := fmt.Sprintf(i18n.T(lang, "Deleted accounts: %d."), len(deleted))
		if kept := len(userIds) - len(deleted); kept > 0 {
			message += " " + fmt.Sprintf(i18n.T(lang, "Kept, because they are used now or already gone: %d."), kept)
		}
		webui_utils.CommonResponse(ctx, message+" "+i18n.T(lang, "Backup: ")+backup, "")
	}
}

func init() {
	router.AddHandler("/webui/admin", "GET", "/user_manager", UserManager)
	router.AddHandler("/webui/admin", "POST", "/delete_user", DeleteUser)
	router.AddHandler("/webui/admin", "POST", "/delete_unused_users", DeleteUnusedUsers)
}
