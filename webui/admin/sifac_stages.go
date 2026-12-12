package admin

import (
	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/i18n"
	"elichika/router"
	"elichika/webui/webui_utils"

	"html"
	"net/http"
	"strconv"
	"strings"
	"sync"

	"github.com/gin-gonic/gin"
)

// SIFAC stages: the stage each installed SIFAC MV plays (clientdb/upgrades/sifac_stage_links.go).
// A song plays its own ported stage unless a stage is chosen here. Only stages whose song link in
// this build is a gate-passing build of the installed version are offered. The choice is saved
// next to config.json and applied at the next server start, like the config editor's settings.

var sifacStageChoicesMu sync.Mutex

// The library this page offers, the choice file and the GL databases; tests replace them.
var (
	sifacStageLibrary     = assetdata.PinnedSIFACStageLibrary
	sifacStageChoicesPath = func() string { return config.DataPath(upgrades.SIFACStageChoicesFile) }
	sifacStageGLDir       = func() string { return config.AssetPath + "db/gl/" }
)

func sifacStageLabel(lang string, library assetdata.SIFACStageLibrary, id string) string {
	if id == "" {
		return i18n.T(lang, "Own stage")
	}
	if stage, found := library.Lookup(id); found {
		return id + " · " + stage.Source
	}
	return id
}

func SIFACStages(ctx *gin.Context) {
	ctx.Header("Content-Type", "text/html")
	lang := webui_utils.Lang(ctx)
	library := sifacStageLibrary()
	body := `<head><meta name="viewport" content="width=device-width, initial-scale=1"/></head>
	<div>` + i18n.T(lang, "Choose the stage each installed SIFAC MV plays. Own stage is the stage the MV was installed with.") + `</div>
	<div>` + i18n.T(lang, "Only stages with a build of the song that passed every check are offered. A choice applies when the server restarts; the game then downloads that stage once.") + `</div>`
	offers, _, err := upgrades.SIFACStageOffers(sifacStageGLDir(), library)
	sifacStageChoicesMu.Lock()
	choices, choicesErr := upgrades.ReadSIFACStageChoices(sifacStageChoicesPath())
	sifacStageChoicesMu.Unlock()
	switch {
	case err != nil:
		body += `<div>` + html.EscapeString(err.Error()) + `</div>`
	case choicesErr != nil:
		body += `<div>` + html.EscapeString(choicesErr.Error()) + `</div>`
	case len(offers) == 0:
		body += `<div>` + i18n.T(lang, "No installed MV has another stage in this build.") + `</div>`
	default:
		body += `<table><tr><th>` + i18n.T(lang, "MV") + `</th><th>` + i18n.T(lang, "Now") + `</th><th>` +
			i18n.T(lang, "Stage") + `</th><th></th></tr>`
		for _, offer := range offers {
			id := strconv.FormatInt(offer.LiveID, 10)
			now := html.EscapeString(sifacStageLabel(lang, library, offer.Applied))
			if choices[offer.LiveID] != offer.Applied {
				now += ` (` + i18n.T(lang, "changes after a restart") + `)`
			}
			form := `<form id="sifac_stage_` + id + `"><input type="hidden" name="live_id" value="` + id + `"/><select name="stage_id">`
			for _, stage := range append([]string{""}, offer.Stages...) {
				selected := ""
				if stage == choices[offer.LiveID] {
					selected = " selected"
				}
				form += `<option value="` + html.EscapeString(stage) + `"` + selected + `>` +
					html.EscapeString(sifacStageLabel(lang, library, stage)) + `</option>`
			}
			form += `</select></form>`
			if len(offer.Other) != 0 {
				form += `<div>` + html.EscapeString(i18n.T(lang, "Built for another version of this MV: ")+strings.Join(offer.Other, ", ")) + `</div>`
			}
			title := offer.Title
			if title == "" {
				title = id
			}
			body += `<tr><td>` + html.EscapeString(title) + ` (` + id + `)</td><td>` + now + `</td><td>` + form + `</td><td>` +
				`<button type="button" onclick="submit_form('sifac_stage_` + id + `', './set_sifac_stage' + window.location.search, false, () => location.reload())">` +
				i18n.T(lang, "Save") + `</button></td></tr>`
		}
		body += `</table>`
	}
	ctx.HTML(http.StatusOK, "logged_in_admin.html", gin.H{
		"body": body,
		"lang": lang,
	})
}

func SetSIFACStage(ctx *gin.Context) {
	lang := webui_utils.Lang(ctx)
	live, err := strconv.ParseInt(ctx.PostForm("live_id"), 10, 64)
	stage := ctx.PostForm("stage_id")
	if err != nil {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "Choose an MV."), "")
		return
	}
	offers, _, err := upgrades.SIFACStageOffers(sifacStageGLDir(), sifacStageLibrary())
	if err != nil {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "The choice was not saved: ")+err.Error(), "")
		return
	}
	offered := false
	for _, offer := range offers {
		if offer.LiveID != live {
			continue
		}
		offered = stage == ""
		for _, candidate := range offer.Stages {
			offered = offered || candidate == stage
		}
	}
	if !offered {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "This stage is not offered for this MV."), "")
		return
	}
	sifacStageChoicesMu.Lock()
	defer sifacStageChoicesMu.Unlock()
	path := sifacStageChoicesPath()
	choices, err := upgrades.ReadSIFACStageChoices(path)
	if err == nil {
		if stage == "" {
			delete(choices, live)
		} else {
			choices[live] = stage
		}
		err = upgrades.WriteSIFACStageChoices(path, choices)
	}
	if err != nil {
		webui_utils.CommonResponse(ctx, i18n.T(lang, "The choice was not saved: ")+err.Error(), "")
		return
	}
	webui_utils.CommonResponse(ctx, i18n.T(lang, "Saved. Restart the server to apply it."), "")
}

func init() {
	router.AddHandler("/webui/admin", "GET", "/sifac_stages", SIFACStages)
	router.AddHandler("/webui/admin", "POST", "/set_sifac_stage", SetSIFACStage)
}
