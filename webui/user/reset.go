package user

import (
	"elichika/i18n"
	"elichika/router"
	"elichika/subsystem/reset_progress"
	"elichika/subsystem/user_account"
	"elichika/subsystem/user_tower"
	"elichika/userdata"
	"elichika/utils"
	"elichika/webui/form/object_form"
	"elichika/webui/webui_utils"

	"encoding/json"
	"html"
	"net/http"
	"strings"

	"github.com/gin-gonic/gin"
)

type ResetRequest struct {
	StoryMain    bool `of_label:"Main story"`
	StorySide    bool `of_label:"Side story (card story)"`
	StoryMember  bool `of_label:"Member story (bond episode)"`
	StoryLinkage bool `of_label:"Linkage story (anime tie-in)"`
	StoryEvent   bool `of_label:"Event story"`
	Tower        bool `of_label:"DLP (floors, used cards and ranking scores)"`
}

// dangerous full-account reset section, shown below the per-aspect reset form.
// This is deliberately a SEPARATE button (not mixed with the checkboxes above) and carries
// a strong confirm dialog because it wipes the whole account and cannot be undone.
func resetAccountSection(lang string) string {
	return `<hr>
<div><label><b>` + i18n.T(lang, "Danger zone: reset this ACCOUNT") + `</b></label></div>
<div><label>` + i18n.T(lang, "This resets your ENTIRE account back to a brand-new-account state. ALL progress, cards, items, decks, costumes and story unlocks will be wiped and this CANNOT be undone. Your login and your take-over password are kept, so the game will keep talking to the server; it will just look like a fresh account. If you might want your data back, export a backup from \"Import / Export account\" first.") + `</label></div>
<div><label>` + i18n.T(lang, "Note: installed mod costumes are SERVER data, not account data, so they are NOT removed by this. To remove installed mods and restore the original game data, use \"Reset server and accounts\" in the app instead (that also resets every account).") + `</label></div>
<div><button type="button" data-confirm="` + html.EscapeString(i18n.T(lang, resetAccountWarning)) + `" onclick="if (confirm(this.dataset.confirm)) submit_form(null, 'reset_account' + window.location.search)">` +
		i18n.T(lang, "Reset account to initial state (keep login)") + `</button></div>
`
}

const resetAccountWarning = "WARNING: This PERMANENTLY resets your ENTIRE account to a fresh new-account state.\n\nALL progress, cards, items, decks, costumes and story unlocks will be lost and this CANNOT be undone.\n\nYour login and your take-over password are kept, so the game will keep working, but everything will be back to a new account.\n\n(Installed mod costumes are server data and are NOT removed. Use \"Reset server and accounts\" in the app for that; it also resets every account.)\n\nAre you absolutely sure?"

func resetForm(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	form := object_form.GenerateWebForm(&ResetRequest{}, "reset_form",
		` data-confirm="`+html.EscapeString(i18n.T(lang, "Reset the progress of the selected items? This cannot be undone."))+`" onclick="if (confirm(this.dataset.confirm)) submit_form('reset_form', 'reset' + window.location.search)"`, i18n.T(lang, "Clear"), i18n.T(lang, "Reset progress"))
	form = object_form.Translated(form, i18n.T(lang, object_form.EnterHint))
	for _, label := range []string{"Main story", "Side story (card story)", "Member story (bond episode)", "Linkage story (anime tie-in)",
		"Event story", "DLP (floors, used cards and ranking scores)"} {
		form = strings.Replace(form, "<label>"+label+"</label>", "<label>"+html.EscapeString(i18n.T(lang, label))+"</label>", 1)
	}

	ctx.HTML(http.StatusOK, "logged_in_user.html", gin.H{
		"lang": lang,
		"body": `<div><label>` + i18n.T(lang, "Choose aspect(s) to reset: ") + `</label></div>` + "\n" + form + "\n" +
			`<div><label>` + i18n.T(lang, "Resetting DLP removes the cleared floors, the used cards and the ranking scores of this account. The ranking scores can't be restored.") + `</label></div>` + "\n" +
			resetAccountSection(lang),
	})
}

func ResetHandler(ctx *gin.Context) {
	req := ResetRequest{}
	err := object_form.ParseForm(ctx, &req)
	utils.CheckErr(err)

	session := ctx.MustGet("session").(*userdata.Session)
	resp := webui_utils.Response{
		Response: new(string),
	}

	if req.StoryMain {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "Main story progress was reset") + "\n"
		reset_progress.RemoveUserProgress(session, "u_story_main")
		reset_progress.RemoveUserProgress(session, "u_story_main_part_digest_movie")
		reset_progress.RemoveUserProgress(session, "u_story_main_selected")
	}
	if req.StorySide {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "Side story progress was reset") + "\n"
		reset_progress.MarkIsNew(session, "u_story_side", true)
	}
	if req.StoryMember {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "Bond story progress was reset") + "\n"
		reset_progress.MarkIsNew(session, "u_story_member", true)
	}
	if req.StoryLinkage {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "Linkage story progress was reset") + "\n"
		reset_progress.RemoveUserProgress(session, "u_story_linkage")
	}
	if req.StoryEvent {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "Event story unlock progress was reset, memory keys added") + "\n"
		reset_progress.RemoveUserProgress(session, "u_story_event_history")
	}
	if req.Tower {
		*resp.Response += i18n.T(webui_utils.Lang(ctx), "DLP progress, used cards and ranking scores were reset") + "\n"
		user_tower.ResetUserTowers(session)
	}
	session.Finalize()

	if *resp.Response == "" {
		*resp.Response = i18n.T(webui_utils.Lang(ctx), "There was nothing to reset!") + "\n"
	}

	jsonBytes, err := json.Marshal(resp)
	utils.CheckErr(err)
	ctx.Header("Content-Type", "application/json")
	ctx.String(http.StatusOK, string(jsonBytes))
}

// ResetAccountHandler resets the CURRENT logged-in account back to a fresh new-account state
// while preserving the client's login and the take-over password, so the game keeps talking
// to the server and the account can still be moved to another device.
//
// Correctness notes:
//   - We delete every user table EXCEPT u_authentication, so the account's identity and its
//     AuthorizationKey survive. The client authenticates with that key, so it keeps validating.
//     The password (u_pass_word and the managed credential) is kept too: without it anyone who
//     knows the user id could take over the account.
//   - We set the request session to SessionTypeDirectDbWrite BEFORE Finalize. With that type,
//     Session.Finalize() skips ALL finalizers (which would otherwise write the stale in-memory
//     u_status/etc. back and corrupt the reset) and only commits. This mirrors
//     userdata.(*Session).ImportDatabaseData.
//   - The new account is created in the same transaction as the deletes. If the server stops or
//     something fails in between, the old account is still there. The userdata engine also has
//     only one connection (SQLite with MaxOpenConns(1)), which this request already holds.
//   - The new account is created for the SAME userId. It loads the preserved u_authentication
//     row and writes back the SAME AuthorizationKey; nothing calls GenerateNewAuthorizationKey,
//     so the key is unchanged and the client's saved login stays valid.
func ResetAccountHandler(ctx *gin.Context) {
	session := ctx.MustGet("session").(*userdata.Session)

	// Prevent the normal finalizers from writing stale in-memory data (old u_status, ...) back.
	session.SessionType = userdata.SessionTypeDirectDbWrite
	session.DeleteUserGameData()

	// Re-seed a fresh account for the same userId, which keeps the password it finds. The
	// preserved u_authentication row is loaded and its AuthorizationKey re-saved unchanged,
	// so the game client is unaffected.
	user_account.CreateNewAccountInTransaction(ctx, session.Db, session.UserId, "")
	session.Finalize()

	webui_utils.CommonResponse(ctx, i18n.T(webui_utils.Lang(ctx),
		"Account was reset to its initial state. Your login and your take-over password were kept, so the game can keep talking to the server.")+"\n", "")
}

func init() {
	addFeature("Reset Progress", "reset")
	router.AddHandler("/webui/user", "GET", "/reset", resetForm)
	router.AddHandler("/webui/user", "POST", "/reset", ResetHandler)
	router.AddHandler("/webui/user", "POST", "/reset_account", ResetAccountHandler)
}
