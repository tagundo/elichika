package admin

import (
	"elichika/config"
	"elichika/i18n"
	"elichika/router"
	"elichika/webui/form/object_form"
	"elichika/webui/webui_utils"

	"html"
	"net"
	"net/http"
	"net/url"
	"reflect"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

func ConfigEditor(ctx *gin.Context) {
	ctx.Header("Content-Type", "text/html")
	lang := webui_utils.Lang(ctx)

	starts := `<head><meta name=\"viewport\" content=\"width=device-width, initial-scale=1\"/></head>
	<div>` + i18n.T(lang, "Update server runtime config.") + `</div>
	<div>` + i18n.T(lang, "Note that some configurations will be applied right away, some will requires restarting the server.") + `</div>
	<div>` + i18n.T(lang, "Finally, you can always delete the config.json to reset everything to default.") + `</div>
	`
	starts += sourceCDNHelp(lang)
	form := object_form.GenerateWebForm(config.Conf, "config_form", `onclick="submit_form('config_form', './edit_config')"`, i18n.T(lang, "Reset to current config"), i18n.T(lang, "Update config"))
	form = object_form.Translated(translateSettings(form, lang), i18n.T(lang, object_form.EnterHint))
	// the field is always empty, see UpdateConfig for what saving it empty does
	form = strings.Replace(form, "<label>Admin password</label>", "<label>"+html.EscapeString(i18n.T(lang, "Admin password (leave empty to keep the current one)"))+"</label>", 1)

	ctx.HTML(http.StatusOK, "logged_in_admin.html", gin.H{
		"body": starts + form,
		"lang": lang,
	})
}

// translateSettings puts the names and the choices of the settings into the language of the page.
// The English texts of the settings (config.RuntimeConfig) are the keys.
func translateSettings(form, lang string) string {
	settings := reflect.TypeOf(config.RuntimeConfig{})
	for i := 0; i < settings.NumField(); i++ {
		field := settings.Field(i)
		if label := field.Tag.Get("of_label"); label != "" {
			form = strings.Replace(form, "<label>"+label+"</label>", "<label>"+html.EscapeString(i18n.T(lang, label))+"</label>", 1)
		}
		// the choices of this setting only, another setting can use the same word for something else
		start := strings.Index(form, `<select name="`+field.Name+`">`)
		if start < 0 {
			continue
		}
		end := start + strings.Index(form[start:], "</select>")
		choices := form[start:end]
		options := strings.Split(field.Tag.Get("of_options"), "\n")
		for j := 0; j+1 < len(options); j += 2 {
			choices = strings.Replace(choices, ">"+html.EscapeString(options[j])+"</option>", ">"+html.EscapeString(i18n.T(lang, options[j]))+"</option>", 1)
		}
		form = form[:start] + choices + form[end:]
	}
	return form
}

func sourceCDNHelp(lang string) string {
	text := `<p>` + html.EscapeString(i18n.T(lang, "Original game files use this source CDN or your optional local cache. Added mod files are served automatically by Elichika. Installing content does not change this address.")) + `</p>`
	current := ""
	if config.Conf.CdnServer != nil {
		current = *config.Conf.CdnServer
	}
	parsed, _ := url.Parse(current)
	if current == "elichika" || current == "elichika_tls" || parsed != nil &&
		(parsed.Hostname() == "127.0.0.1" || parsed.Hostname() == "::1" || parsed.Hostname() == "localhost") {
		text += `<p role="status">` + html.EscapeString(i18n.T(lang, "The source currently points to Elichika itself. Original files must already be local in this mode. If an older installer changed the address, use the default source CDN or enter your previous source, then save. Added mod files work automatically in either mode.")) + `</p>`
	}
	return text + `<button type="button" id="use-default-source-cdn" data-cdn="` + html.EscapeString(config.DefaultCdnServer) + `" onclick="document.querySelector('#config_form [name=CdnServer]').value=this.dataset.cdn">` + html.EscapeString(i18n.T(lang, "Use default source CDN")) + `</button><p>` + html.EscapeString(i18n.T(lang, "This fills the source CDN field. Save with Update config to apply; your current setting stays unchanged until then.")) + `</p>`
}

func UpdateConfig(ctx *gin.Context) {
	newConfig := config.RuntimeConfig{}
	err := object_form.ParseForm(ctx, &newConfig)
	lang := webui_utils.Lang(ctx)
	if err != nil { // the browser also sends a number or a time that was cleared
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Nothing was saved: a number or a time is empty or not valid. Fill it in and save again."), "")
		return
	}
	// The page never shows the password, so an empty field means "not changed".
	// Storing it would remove the password every time another setting is saved.
	if *newConfig.AdminPassword == "" && config.Conf.AdminPassword != nil {
		*newConfig.AdminPassword = *config.Conf.AdminPassword
	}
	// a mistake in these would only be noticed at the next start, when this page can't be opened anymore
	if _, err = time.LoadLocation(*newConfig.TimeZone); err != nil {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Nothing was saved: this timezone does not exist. Use a name from the tz database, for example Asia/Seoul, or leave it empty."), "")
		return
	}
	if *newConfig.ServerAddress != *config.Conf.ServerAddress && !canListen(*newConfig.ServerAddress, serverPort(ctx)) {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Nothing was saved: the server can't use this address. Use an address of this device and a port that no other program uses, for example 0.0.0.0:8080. Ports below 1024 often need special rights."), "")
		return
	}
	config.UpdateConfig(&newConfig)
	webui_utils.CommonResponse(ctx, i18n.T(lang, "Config updated, some changes will require a server restart to work."), "")
}

// serverPort returns the port this server runs on, the config can already have the one for the next start
func serverPort(ctx *gin.Context) int {
	address, _ := ctx.Request.Context().Value(http.LocalAddrContextKey).(*net.TCPAddr)
	if address == nil {
		return 0
	}
	return address.Port
}

func canListen(address string, ownPort int) bool {
	host, port, err := net.SplitHostPort(address)
	if err != nil {
		return false
	}
	number, err := net.LookupPort("tcp", port)
	if err != nil || number == 0 {
		return false
	}
	if number == ownPort {
		// it is in use by this server, any free port tells whether the host works
		address = net.JoinHostPort(host, "0")
	}
	listener, err := net.Listen("tcp", address)
	if err != nil {
		return false
	}
	listener.Close()
	return true
}

func init() {
	router.AddHandler("/webui/admin", "GET", "/config_editor", ConfigEditor)
	router.AddHandler("/webui/admin", "POST", "/edit_config", UpdateConfig)
}
