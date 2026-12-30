package locale

import (
	"elichika/assetdata"
	"elichika/config"
	"elichika/db"
	"elichika/dictionary"
	"elichika/gamedata"
	"elichika/log"
	"elichika/runtimeinit"
	"elichika/serverdata"
	"elichika/utils"

	"fmt"
	"path/filepath"
	"strings"
	"time"

	"xorm.io/xorm"
)

// create one engine for each potential file being read
// each locale is free to create and store its own session
var engines = map[string]*xorm.Engine{}

func GetEngine(path string) *xorm.Engine {
	engine, exist := engines[path]
	if exist {
		return engine
	}
	engine, err := xorm.NewEngine("sqlite", config.AssetDatabasePath(path))
	utils.CheckErr(err)
	engines[path] = engine
	runtimeinit.TrackCloser(engine.Close)
	return engine
}

type Locale struct {
	Path          string
	Language      string
	StartupKey    []byte
	MasterVersion string
	Gamedata      *gamedata.Gamedata
	Dictionary    *dictionary.Dictionary
}

func (locale *Locale) LoadGamedata(syncChannel chan struct{}) {
	locale.Dictionary = new(dictionary.Dictionary)
	locale.Dictionary.Init(locale.Path, locale.Language)
	locale.Gamedata = new(gamedata.Gamedata)
	masterdataDb, err := db.NewDatabase(config.AssetDatabasePath(locale.Path + "masterdata.db"))
	utils.CheckErr(err)
	locale.Gamedata.Init(locale.Language, masterdataDb, serverdata.Database, locale.Dictionary, syncChannel)

}

func (locale *Locale) LoadAsset() {
	// Use the actual source directory, never the first owner of a shared pack
	// or aliases installed for unloaded game-data locales.
	region := assetdata.Region(filepath.Base(filepath.Clean(locale.Path)))
	AssetdataEngine := GetEngine(fmt.Sprintf("%s/asset_a_%s.db", locale.Path, locale.Language))
	AssetdataEngine.SetMaxOpenConns(50)
	AssetdataEngine.SetMaxIdleConns(10)
	utils.CheckErr(assetdata.InitProfile(assetdata.AssetProfile{
		Region: region, Platform: assetdata.PlatformAndroid, Language: assetdata.Language(locale.Language),
	}, AssetdataEngine))

	AssetdataEngine = GetEngine(fmt.Sprintf("%s/asset_i_%s.db", locale.Path, locale.Language))
	AssetdataEngine.SetMaxOpenConns(50)
	AssetdataEngine.SetMaxIdleConns(10)
	utils.CheckErr(assetdata.InitProfile(assetdata.AssetProfile{
		Region: region, Platform: assetdata.PlatformIOS, Language: assetdata.Language(locale.Language),
	}, AssetdataEngine))
}

var (
	Locales map[string](*Locale)
)

func addLocale(path, language, masterVersion, startUpKey string) {
	locale := Locale{
		Path:          path,
		Language:      language,
		MasterVersion: masterVersion,
		StartupKey:    []byte(startUpKey),
	}
	Locales[language] = &locale
}

// localeCandidate is one game-data locale the server can build. init() registers
// only the ones selected in config (config.json "locales"), so a single-region
// user can skip the others and start much faster.
type localeCandidate struct {
	path, language, masterVersion, startupKey string
}

// wantedLocales parses the comma-separated config value into a lower-cased set.
// An empty set means "load everything" (the default / safety fallback).
func wantedLocales() map[string]bool {
	want := map[string]bool{}
	if config.Conf == nil || config.Conf.Locales == nil {
		return want
	}
	for _, part := range strings.Split(*config.Conf.Locales, ",") {
		if l := strings.ToLower(strings.TrimSpace(part)); l != "" {
			want[l] = true
		}
	}
	return want
}

func init() {
	runtimeinit.Register("game data and asset catalogs", initialize)
}

func initialize() {
	start := time.Now()
	if runtimeinit.InProcess {
		engines = map[string]*xorm.Engine{}
		assetdata.ResetForReload()
		gamedata.GamedataByLocale = map[string]*gamedata.Gamedata{}
		gamedata.Instance = nil
	}
	gamedata.GenerateLoadOrder()
	Locales = make(map[string](*Locale))
	syncChannel := make(chan struct{}, 4)

	candidates := []localeCandidate{
		{config.JpMasterdataPath, "ja", config.MasterVersionJp, config.JpStartupKey},
		{config.GlMasterdataPath, "en", config.MasterVersionGl, config.GlStartupKey},
		{config.GlMasterdataPath, "zh", config.MasterVersionGl, config.GlStartupKey},
		{config.GlMasterdataPath, "ko", config.MasterVersionGl, config.GlStartupKey},
	}
	want := wantedLocales()
	for _, c := range candidates {
		if len(want) == 0 || want[c.language] {
			addLocale(c.path, c.language, c.masterVersion, c.startupKey)
		}
	}
	// A misconfigured "locales" (blank, or none of the values match a real locale)
	// must not leave the server with zero game data - fall back to all four.
	if len(Locales) == 0 {
		for _, c := range candidates {
			addLocale(c.path, c.language, c.masterVersion, c.startupKey)
		}
	}
	if len(Locales) < len(candidates) {
		loaded := make([]string, 0, len(Locales))
		for lang := range Locales {
			loaded = append(loaded, lang)
		}
		log.Println("Loading game-data locales (config 'locales'): ", strings.Join(loaded, ", "))
	}

	for _, locale := range Locales {
		if runtimeinit.InProcess {
			// Keep startup failures on the initializing goroutine so the native
			// host receives an error instead of a fatal unhandled Go panic.
			locale.LoadGamedata(syncChannel)
		} else {
			go locale.LoadGamedata(syncChannel)
		}
	}
	// asset write to the same space so needed to be load manually
	for _, locale := range Locales {
		locale.LoadAsset()
	}
	for i := len(Locales); i > 0; i-- {
		<-syncChannel
	}
	// GL languages share the same master database. Wait for every loader,
	// then release each snapshot once, before the server accepts writes.
	// Otherwise SQLite allows reads but blocks COMMIT on SIFAC stage saves.
	released := make(map[*db.DatabaseSync]bool)
	for _, lc := range Locales {
		master := lc.Gamedata.MasterdataDb
		if !released[master] {
			utils.CheckErr(master.ReleaseMasterSnapshot())
			released[master] = true
		}
	}
	finish := time.Now()
	log.Println("Finished loading databases in: ", finish.Sub(start))

	// If the user chose to load only some locales, every UNSELECTED locale key must
	// still resolve to a loaded one: much of the codebase hard-codes Locales["ja"] /
	// Locales["en"] / Locales[<request language>] with no nil guard, so a missing key
	// would panic on a game request. Alias each missing locale to a loaded one (one
	// that shares the same masterdata if possible), so e.g. "Japanese only" makes the
	// whole server serve JP data everywhere instead of crashing.
	if len(Locales) < len(candidates) {
		realLoaded := make(map[string]*Locale, len(Locales))
		for lang, lc := range Locales {
			realLoaded[lang] = lc
		}
		var anyLoaded *Locale
		for _, c := range candidates {
			if lc, ok := realLoaded[c.language]; ok {
				anyLoaded = lc
				break
			}
		}
		for _, c := range candidates {
			if _, ok := realLoaded[c.language]; ok {
				continue
			}
			fallback := anyLoaded
			for _, c2 := range candidates { // prefer a loaded locale with the same masterdata (GL/JP)
				if lc, ok := realLoaded[c2.language]; ok && c2.path == c.path {
					fallback = lc
					break
				}
			}
			Locales[c.language] = fallback
			log.Println("Locale", c.language, "not loaded; serving", fallback.Language, "data as fallback")
		}
	}

	for language, locale := range Locales {
		gamedata.GamedataByLocale[language] = locale.Gamedata
		// because the order of has map is random, this instance is guaranteed to not
		// be a specific version, so don't depend on it
		gamedata.Instance = locale.Gamedata
	}
}
