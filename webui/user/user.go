package user

import (
	"elichika/config"
	"elichika/i18n"
	"elichika/nativeaccess"
	"elichika/router"
	"elichika/webui/webui_utils"

	"fmt"
	"html"
	"net/http"
	"sort"

	"github.com/gin-gonic/gin"
)

type UserFeature struct {
	Name string
	Path string
}

func (uf *UserFeature) GetButtonString(lang string) string {
	return fmt.Sprintf(`<div><button onclick="location.href='%s'+window.location.search" type="button">%s</button></div>`, uf.Path, html.EscapeString(i18n.T(lang, uf.Name)))
}

var features []UserFeature

// featureOrder is the order of the menu: the backup first, the two that can't be undone last.
// A feature that is not listed comes after them, so none is ever lost.
var featureOrder = []string{"transfer", "resource_helper", "builder", "reset", "add_present"}

func orderedFeatures() []UserFeature {
	place := func(path string) int {
		for i, known := range featureOrder {
			if known == path {
				return i
			}
		}
		return len(featureOrder)
	}
	ordered := append([]UserFeature{}, features...)
	sort.SliceStable(ordered, func(i, j int) bool {
		if place(ordered[i].Path) != place(ordered[j].Path) {
			return place(ordered[i].Path) < place(ordered[j].Path)
		}
		return ordered[i].Name < ordered[j].Name
	})
	return ordered
}

// each features will be a button to jump to that features
func addFeature(name, path string) {
	for _, feature := range features {
		if feature.Path == path {
			return
		}
	}
	features = append(features, UserFeature{
		Name: name,
		Path: path,
	})
}

func init() {
	router.AddTemplates(config.RootPath + "webui/user/logged_in_user.html")
	router.AddHandler("/webui/user", "GET", "/", func(ctx *gin.Context) {
		lang := webui_utils.Lang(ctx)
		body := ""
		for _, feature := range orderedFeatures() {
			body += feature.GetButtonString(lang) + "\n"
		}
		if nativeaccess.Authorized(ctx) {
			body = `<div><button onclick="location.href='client_connection'+window.location.search" data-native-text="Client login / migration">Client login / migration</button></div>` + body + `<script src="/webui/native_local.js"></script><script>document.body.dataset.elichikaLocalAccess='true';apply_native_language()</script>`
		}
		ctx.HTML(http.StatusOK, "logged_in_user.html", gin.H{
			"body": body,
			"lang": lang,
		})
	})

}
