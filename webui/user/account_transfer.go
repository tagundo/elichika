package user

import (
	"elichika/account"
	"elichika/i18n"
	"elichika/router"
	"elichika/userdata"
	"elichika/utils"
	"elichika/webui/webui_utils"

	"fmt"
	"html"
	"io"
	"net/http"
	"path"

	"github.com/gin-gonic/gin"
)

func transferAccount(ctx *gin.Context) {
	session := ctx.MustGet("session").(*userdata.Session)

	form, _ := ctx.MultipartForm()
	lang := webui_utils.Lang(ctx)
	// a browser sends a file field nothing was chosen in without a file name
	if form == nil || len(form.File["file"]) == 0 || form.File["file"][0].Filename == "" {
		// not an error: an error logs the user out
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Choose a .db or .json file first. Nothing was changed."), "")
		return
	}
	fileHeader := form.File["file"][0]
	ext := path.Ext(fileHeader.Filename)
	resp := webui_utils.Response{
		Response: new(string),
	}
	if (ext != ".json") && (ext != ".db") {
		*resp.Response = i18n.T(lang, "Must be .db or .json")
	} else {
		file, err := fileHeader.Open()
		utils.CheckErr(err)
		defer file.Close()
		bytes, err := io.ReadAll(file)
		utils.CheckErr(err)
		switch ext {
		case ".json":
			resp.Response, resp.Error = account.ImportUserJsonLocalized(ctx, bytes, lang)
		case ".db":
			resp.Response, resp.Error = session.ImportDatabaseDataLocalized(ctx, bytes, lang)
		}
	}

	// The authentication middleware already accepted this request. A rejected
	// file is recoverable and must not discard the current login.
	ctx.JSON(http.StatusOK, struct {
		webui_utils.Response
		Recoverable bool `json:"recoverable,omitempty"`
	}{resp, resp.Error != nil})
}

func exportJson(ctx *gin.Context) {
	session := ctx.MustGet("session").(*userdata.Session)

	content := account.ExportLoginJson(session)
	// Nothing has to be saved. The session holds the only connection to the user database,
	// so everybody else would have to wait until this browser has received the file.
	session.Close()

	ctx.Header("Content-Disposition", fmt.Sprint("attachment; filename=login_", session.UserId, ".json"))
	ctx.Header("Content-Type", "application/json")
	ctx.Header("Accept-Length", fmt.Sprint(len(content)))
	ctx.Writer.Write(content)
}

func exportDb(ctx *gin.Context) {
	session := ctx.MustGet("session").(*userdata.Session)

	content := session.ExportDb()
	session.Close() // see exportJson
	ctx.Header("Content-Description", "File Transfer")
	ctx.Header("Content-Transfer-Encoding", "binary")
	ctx.Header("Content-Disposition", fmt.Sprint("attachment; filename=backup_", session.UserId, ".db"))
	ctx.Header("Content-Type", "application/octet-stream")
	// ctx.Header("Accept-Length", fmt.Sprint(len(content)))
	ctx.Writer.Write(content)
}

func transferForm(ctx *gin.Context) {
	// Android file inputs belong to this document, never an embedded frame.
	ctx.Header("Content-Security-Policy", "frame-src 'none'; object-src 'none'")
	lang := webui_utils.Lang(ctx)
	t := func(text string) string { return html.EscapeString(i18n.T(lang, text)) }
	form :=
		`<div><label>` + t("Import or export account. Note that importing account WILL RESET CURRENT PROGRESS, so you might want to create a backup through export first.") + `</label></div>
<div><label>` + t("Exporting to .db will export all the data stored by server, but the data will only works for (this and future versions of) elichika, and servers that support this format.") + `</label></div>
<div><label>` + t("Exporting to .json will only export login data as received by the game, which contain most relevant data but not everything. This data is canonical and should be supported by all server implementation, if they do support account import.") + `</label></div>
<div><label>` + t("Using japanese server data on global client can lead to issues, but you can import GL account to JP server and it should still work.") + `</label></div>
<div><label>` + t("For importing account from pcap, extract it to a json first, learn about it") + ` <a href="https://github.com/arina999999997/elichika/tree/master/docs">` + t("here.") + `</a></label></div>
<form id="transfer_form">
<div><input type="button" value="` + t("Export to .db") + `" onclick="submit_form(null, 'export_db', true)"></div>
<div><input type="button" value="` + t("Export to .json") + `" onclick="submit_form(null, 'export_json', true)"></div>
<div>
<input type="file" name="file" accept=".db,.json">
<input type="button" value="` + t("Import account") + `" data-nofile="` + t("Choose a .db or .json file first. Nothing was changed.") + `" data-confirm="` + t("This will overwrite existing data, import account?") + `" onclick="if (!this.form.elements.file.value) { alert(this.dataset.nofile); return } if (confirm(this.dataset.confirm)) submit_form('transfer_form', 'transfer')">
</div>
</form>
`
	ctx.HTML(http.StatusOK, "logged_in_user.html", gin.H{
		"body": form,
		"lang": webui_utils.Lang(ctx),
	})
}

func init() {
	addFeature("Import / Export account", "transfer")
	router.AddHandler("/webui/user", "GET", "/transfer", transferForm)
	router.AddHandler("/webui/user", "POST", "/export_json", exportJson)
	router.AddHandler("/webui/user", "POST", "/export_db", exportDb)
	router.AddHandler("/webui/user", "POST", "/transfer", transferAccount)
}
