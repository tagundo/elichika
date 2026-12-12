package admin

import (
	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/handler/asset"
	"elichika/i18n"
	"elichika/router"
	"elichika/webui/webui_utils"

	"html"
	"net/http"
	"net/url"
	"strconv"
	"strings"
	"sync"

	"github.com/gin-gonic/gin"
)

// SIFAC stages: the stage each installed SIFAC MV plays (clientdb/upgrades/sifac_stage_links.go).
// A song plays its own ported stage unless a stage is chosen here. Only stages whose song link in
// this build is a gate-passing build of the installed version are offered. The choice is saved
// next to config.json and applied at the next server start, like the config editor's settings.
// Each stage choice shows the stage's thumbnail (one picture per library stage, the same fixed
// camera for every stage) when the library pins one; a stage without one, or whose picture cannot
// be fetched, is shown by name only.

var sifacStageChoicesMu sync.Mutex

// The library this page offers, the choice file and the GL databases; tests replace them.
var (
	sifacStageLibrary     = assetdata.PinnedSIFACStageLibrary
	sifacStageChoicesPath = func() string { return config.DataPath(upgrades.SIFACStageChoicesFile) }
	sifacStageGLDir       = func() string { return config.AssetPath + "db/gl/" }
	// sifacStageThumbnailPath returns a verified local copy of a stage's pinned thumbnail, fetching
	// it from the stage hosts like a stage file (handler/asset).
	sifacStageThumbnailPath = asset.SIFACStageThumbnail
)

const sifacStageStyle = `<style>
.sifac-stage-song{margin:12px 0;padding:8px;border-top:1px solid #ccc}
.sifac-stage-choices{display:flex;flex-wrap:wrap;gap:8px;margin:6px 0}
.sifac-stage-choice{display:flex;flex-direction:column;align-items:center;gap:4px;width:244px;padding:4px;border:2px solid #ccc;border-radius:6px;cursor:pointer}
.sifac-stage-choice:has(input:checked){border-color:#e4007f}
.sifac-stage-choice img{width:240px;height:135px;object-fit:cover;background:#222}
</style>`

// sifacStageChoice is one stage choice: a radio button, the stage's thumbnail when the library
// pins one (hidden again if it cannot be loaded) and the stage's name.
func sifacStageChoice(lang string, library assetdata.SIFACStageLibrary, id string, checked bool) string {
	choice := `<label class="sifac-stage-choice"><input type="radio" name="stage_id" value="` + html.EscapeString(id) + `"`
	if checked {
		choice += ` checked`
	}
	choice += `/>`
	if stage, found := library.Lookup(id); found && stage.Thumbnail != nil {
		choice += `<img src="./sifac_stage_thumbnail?stage=` + url.QueryEscape(id) + `" alt="" loading="lazy" width="240" height="135" ` +
			`onerror="this.remove()"/>`
	}
	return choice + `<span>` + html.EscapeString(sifacStageLabel(lang, library, id)) + `</span></label>`
}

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
	body := `<head><meta name="viewport" content="width=device-width, initial-scale=1"/></head>` + sifacStageStyle + `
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
		for _, offer := range offers {
			id := strconv.FormatInt(offer.LiveID, 10)
			now := html.EscapeString(sifacStageLabel(lang, library, offer.Applied))
			if choices[offer.LiveID] != offer.Applied {
				now += ` (` + i18n.T(lang, "changes after a restart") + `)`
			}
			title := offer.Title
			if title == "" {
				title = id
			}
			form := `<form id="sifac_stage_` + id + `"><input type="hidden" name="live_id" value="` + id + `"/>` +
				`<div class="sifac-stage-choices">`
			for _, stage := range append([]string{""}, offer.Stages...) {
				form += sifacStageChoice(lang, library, stage, stage == choices[offer.LiveID])
			}
			form += `</div></form>`
			if len(offer.Other) != 0 {
				form += `<div>` + html.EscapeString(i18n.T(lang, "Built for another version of this MV: ")+strings.Join(offer.Other, ", ")) + `</div>`
			}
			body += `<div class="sifac-stage-song"><div><b>` + html.EscapeString(title) + ` (` + id + `)</b></div>` +
				`<div>` + i18n.T(lang, "Now") + `: ` + now + `</div>` + form +
				`<button type="button" onclick="submit_form('sifac_stage_` + id + `', './set_sifac_stage' + window.location.search, false, () => location.reload())">` +
				i18n.T(lang, "Save") + `</button></div>`
		}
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

// SIFACStageThumbnail serves a library stage's pinned thumbnail (GET ?stage=st011). Only names the
// library pins are fetched (from the stage hosts, checked against the pin); anything else is 404.
func SIFACStageThumbnail(ctx *gin.Context) {
	id := ctx.Query("stage")
	if !assetdata.ValidSIFACStageID(id) {
		ctx.Status(http.StatusNotFound)
		return
	}
	path, err := sifacStageThumbnailPath(ctx.Request.Context(), id)
	if err != nil {
		ctx.Status(http.StatusNotFound)
		return
	}
	ctx.Header("Content-Type", "image/png")
	ctx.Header("Cache-Control", "private, max-age=86400")
	ctx.File(path)
}

func init() {
	router.AddHandler("/webui/admin", "GET", "/sifac_stages", SIFACStages)
	router.AddHandler("/webui/admin", "GET", "/sifac_stage_thumbnail", SIFACStageThumbnail)
	router.AddHandler("/webui/admin", "POST", "/set_sifac_stage", SetSIFACStage)
}
