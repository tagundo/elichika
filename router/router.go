package router

import (
	"elichika/config"
	"elichika/gamecontact"
	"elichika/i18n"
	"elichika/log"
	"elichika/nativeaccess"
	"elichika/readiness"
	"elichika/runtimeinit"
	// "elichika/webui/user"

	"html/template"
	"os"

	"github.com/gin-gonic/gin"
)

// Other packages should import the router package and declare which API it want to handle
// In main.go, import the relevant packages to support them
type HandlerInfo struct {
	Method  string
	Path    string
	Handler gin.HandlerFunc
}
type SpecialGroupSetup = func(*gin.RouterGroup)
type GroupInfo struct {
	InitialHandlers []gin.HandlerFunc
	Handlers        map[string]HandlerInfo
	SpecialSetups   []SpecialGroupSetup
}

var (
	groups    = map[string]*GroupInfo{}
	templates []string
)

func initGroup(g string) {
	_, exist := groups[g]
	if exist {
		return
	}
	groups[g] = &GroupInfo{
		InitialHandlers: []gin.HandlerFunc{},
		Handlers:        map[string]HandlerInfo{},
		SpecialSetups:   []SpecialGroupSetup{},
	}
}

func (g *GroupInfo) AddInitialHandler(handler gin.HandlerFunc) {
	g.InitialHandlers = append(g.InitialHandlers, handler)
}

func (g *GroupInfo) AddHandler(method, path string, handler gin.HandlerFunc) {
	_, exist := g.Handlers[method+path]
	if exist && !runtimeinit.InProcess {
		log.Panic("Multiple handler for path and method: " + method + " " + path)
	}
	g.Handlers[method+path] = HandlerInfo{
		Method:  method,
		Path:    path,
		Handler: handler,
	}
}

func (g *GroupInfo) AddSpecialSetup(specialGroupSetup SpecialGroupSetup) {
	g.SpecialSetups = append(g.SpecialSetups, specialGroupSetup)
}

func AddInitialHandler(group string, handler gin.HandlerFunc) {
	initGroup(group)
	groups[group].AddInitialHandler(handler)
}
func AddHandler(group, method, path string, handler gin.HandlerFunc) {
	initGroup(group)
	groups[group].AddHandler(method, path, handler)
}

func AddSpecialSetup(group string, specialGroupSetup SpecialGroupSetup) {
	initGroup(group)
	groups[group].AddSpecialSetup(specialGroupSetup)
}

func AddTemplates(path string) {
	templates = append(templates, path)
}

func Router(r *gin.Engine) {
	configure(r, false)
}

// ManagementRouter exposes only the existing authenticated WebUI.
func ManagementRouter(r *gin.Engine) {
	configure(r, true)
}

// NativePreviewRouter mounts only the game and pack routes required by the
// app-owned original MV worker.
func NativePreviewRouter(r *gin.Engine) {
	r.GET(readiness.Path, gin.WrapH(readiness.Handler(os.Getenv(readiness.Environment))))
	registerGroups(r, false, true)
}

func configure(r *gin.Engine, management bool) {
	configureWithCredentials(r, management, os.Getenv(readiness.Environment), os.Getenv(nativeaccess.Environment))
}

// InProcessRouter keeps the real game and WebUI routes, with launch-local
// credentials supplied explicitly rather than mutating the game environment.
func InProcessRouter(r *gin.Engine, readyToken, localToken string) {
	configureWithCredentials(r, false, readyToken, localToken)
}

func ManagementRouterWithCredentials(r *gin.Engine, localToken string) {
	configureWithCredentials(r, true, "", localToken)
}

func configureWithCredentials(r *gin.Engine, management bool, readyToken, localToken string) {
	r.Use(nativeaccess.Middleware(localToken))
	if contact := gamecontact.FromEnvironment(); contact != nil && !management {
		r.Use(contact.Middleware())
	}
	r.GET(readiness.Path, gin.WrapH(readiness.Handler(readyToken)))
	// whole pack/metapack files are served by the cache-aware /static/:fileName handler
	// (handler/asset/whole.go), which can download missing packs from the upstream CDN when
	// cdn_cache is enabled.

	r.StaticFile("/favicon.ico", config.RootPath+"webui/favicon.ico")
	r.StaticFile("/webui/webui.css", config.RootPath+"webui/webui.css")
	r.StaticFile("/webui/native_local.js", config.RootPath+"webui/native_local.js")

	funcs := template.FuncMap{}
	funcs["noescape"] = func(s string) template.HTML {
		return template.HTML(s)
	}
	// T localises a WebUI string into the given language (English fallback), e.g.
	// {{ T .lang "Return to main menu" }}.
	funcs["T"] = func(lang, text string) string {
		return i18n.T(lang, text)
	}
	r.SetFuncMap(funcs)
	if runtimeinit.InProcess {
		resolvedTemplates := make([]string, len(templates))
		for index, path := range templates {
			resolvedTemplates[index] = config.DataPath(path)
		}
		r.LoadHTMLFiles(resolvedTemplates...)
	} else {
		r.LoadHTMLFiles(templates...)
	}
	registerGroups(r, management, false)
}

func registerGroups(r *gin.Engine, management, preview bool) {
	for groupPath, groupInfo := range groups {
		if preview && groupPath != "/" && groupPath != "/static" && groupPath != "/static_map" {
			continue
		}
		if management && groupPath != "/webui/admin" && groupPath != "/webui/user" {
			continue
		}
		groupApi := r.Group(groupPath, groupInfo.InitialHandlers...)
		for _, handlerInfo := range groupInfo.Handlers {
			if preview && (handlerInfo.Path == "/login/startup" || handlerInfo.Path == "/takeOver/setTakeOver" || handlerInfo.Path == "/takeOver/checkTakeOver" || handlerInfo.Path == "/takeOver/updatePassWord") {
				continue
			}
			if (management || runtimeinit.InProcess) && groupPath == "/webui/admin" && (handlerInfo.Path == "/maintenance_mode" || handlerInfo.Path == "/run_alisa") {
				continue
			}
			switch handlerInfo.Method {
			case "POST":
				groupApi.POST(handlerInfo.Path, handlerInfo.Handler)
			case "GET":
				groupApi.GET(handlerInfo.Path, handlerInfo.Handler)
			default:
				log.Panic("must be GET or POST only")
			}
		}
		for _, specialSetup := range groupInfo.SpecialSetups {
			specialSetup(groupApi)
		}
	}
}
