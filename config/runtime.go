package config

import (
	"elichika/enum"
	"elichika/log"
	"elichika/runtimeinit"
	"elichika/utils"

	"encoding/json"
	"os"
	"reflect"
	"runtime"
	"strings"
	"time"
)

type RuntimeConfig struct {
	ServerAddress            *string `json:"server_address" of_label:"Server's address"`
	CdnServer                *string `json:"cdn_server" of_label:"Original-game source CDN"`
	CdnPartialFileCapability *string `json:"cdn_partial_file_capability" of_type:"select" of_options:"Has static partial file\nstatic_file\nHas partial file mapping\nmapped_file\nHas range API\nhas_range_api\nNothing\nnothing" of_label:"CDN server's partial file capability" `
	CdnCache                 *bool   `json:"cdn_cache" of_label:"Cache original game files locally"`                                                                                             // added mod packs are always served automatically; this controls caching missing originals from the source CDN
	CdnCacheDir              *string `json:"cdn_cache_dir" of_label:"CDN cache directory (empty = the local static/ folder, the PC default; e.g. ~/storage/downloads/sukusta/packs on Android)"` // where cached packs are stored/shared; empty (the PC default) means the local static/ folder
	ArchiveConnections       *int32  `json:"archive_connections" of_label:"Concurrent Archive.org pack downloads (1-32)" of_attrs:"min=\"1\" max=\"32\""`
	AdminPassword            *string `json:"admin_password" of_label:"Admin password" of_type:"password"`
	TapBondGain              *int32  `json:"tap_bond_gain" of_label:"Partner tap bond reward" of_attrs:"min=\"0\" max=\"20000000\""`
	AutoJudgeType            *int32  `json:"auto_judge_type" of_type:"select" of_options:"None\n1\nMiss\n10\nBad\n12\nGood\n14\nGreat\n20\nPerfect\n30" of_label:"Autoplay judge type"`
	Tutorial                 *bool   `json:"tutorial" of_label:"Enable tutorial"` // true enables the main tutorial and first-use guides; false completes them at login
	DisableLoginBonus        *bool   `json:"disable_login_bonus" of_label:"Disable login bonus rewards and animations"`
	LoginBonusSecond         *int32  `json:"login_bonus_second" of_type:"time" of_label:"Login bonus reset time"`                          // the second from mid-night till login bonus
	TimeZone                 *string `json:"timezone" of_label:"Timezone (from tz database, empty = the timezone of this device)"`         // https://en.wikipedia.org/wiki/List_of_tz_database_time_zones
	DefaultContentAmount     *int32  `json:"default_content_amount" of_label:"Default item count" of_attrs:"min=\"0\" max=\"1073741823\""` // the amount of items to give an user if they don't have that item
	MissionMultiplier        *int32  `json:"mission_multiplier" of_label:"Mission progress multiplier" of_attrs:"min=\"0\" max=\"10000\""` // multiply the progress of missions. Only work for do "x" of things, not for "get x different thing or reach x level"
	ResourceConfigType       *string `json:"resource_config_type" of_type:"select" of_options:"Original\noriginal\nComfortable\ncomfortable\nFree\nfree" of_label:"Resource config"`
	EventAutoSchedulerPeriod *string `json:"event_auto_scheduler_period" of_type:"select" of_options:"Disabled\ndisabled\nonce per day\n1_day\nonce per week\n7_days" of_label:"Event frequency"`
	MaintenanceUrl           *string `json:"maintenance_url" of_label:"Maintenance Url"`
	LocalTrustLoopback       *bool   `json:"local_trust_loopback" of_label:"Trust loopback (127.0.0.1) without login - single-user local/APK use only"`                                                                                                                                   // when true, WebUI requests from a loopback peer skip session-key auth (judged by the real TCP peer, not headers)
	WebUILanguage            *string `json:"webui_language" of_type:"select" of_options:"English\nen\n한국어\nko\n日本語\nja" of_label:"WebUI language (default; override per-request with ?l=)"`                                                                                               // default interface language for the admin/user WebUI; game data localisation is separate
	Locales                  *string `json:"locales" of_type:"select" of_options:"All languages (ja, en, zh, ko)\nja,en,zh,ko\nJapanese only\nja\nEnglish only\nen\nKorean only\nko\nChinese only\nzh" of_label:"Game-data language(s) to load at startup (fewer = faster server start)"` // which game-data locales locale.init() builds; empty/invalid falls back to all four
}

// DefaultCdnCacheDir is the cdn_cache directory used on Android (Termux and the embedded APK build):
// the shared sukusta folder, so the cache lines up with the game and llas_asset_extractor.py.
const DefaultCdnCacheDir = "~/storage/downloads/sukusta/packs"

// CdnPackDirectory returns the directory that stores locally available packs.
func CdnPackDirectory() string {
	dir := ""
	if Conf.CdnCacheDir != nil {
		dir = *Conf.CdnCacheDir
	}
	if dir == "" {
		// empty (the PC default) means the local static/ folder next to the server.
		// StaticDataPath already ends in "/", so return it directly.
		return StaticDataPath
	}
	if strings.HasPrefix(dir, "~/") {
		if home, err := os.UserHomeDir(); err == nil {
			dir = home + dir[1:]
		}
	}
	dir = DataPath(dir)
	if !strings.HasSuffix(dir, "/") {
		dir += "/"
	}
	return dir
}

// DefaultCdnServer is the original-game source, separate from client-facing mod URLs.
const DefaultCdnServer = "https://llsifas.imsofucking.gay/static/"

// isAndroid reports whether elichika is running on Android - either the embedded APK build
// (GOOS=android) or a Termux server. Termux's Go toolchain does not always report GOOS=android, so
// we also match the Termux environment the way the repo's Python tooling (is_termux()) does: the
// PREFIX env var points inside the Termux app dir. On PC (Windows/macOS/Linux/Docker) both checks
// are false, so the cache defaults to the local static/ folder there - and never on Termux.
func isAndroid() bool {
	return runtime.GOOS == "android" || strings.Contains(os.Getenv("PREFIX"), "com.termux")
}

// defaultCdnCacheDir is the cdn_cache_dir written into a fresh config.json. On PC (Windows/macOS/
// Linux/Docker) it is empty, which cacheDir() resolves to the local static/ folder sitting next to
// the server - easy to find, already gitignored, and consistent with the Python modding tools. On
// Android (Termux or the embedded APK) it is the shared sukusta folder. This mirrors
// costume_addon_installer.py's _pack_output_dir() (PC/macOS -> static/, Termux -> sukusta).
func defaultCdnCacheDir() string {
	if isAndroid() {
		return DefaultCdnCacheDir
	}
	return ""
}

func defaultConfigs() *RuntimeConfig {
	configs := RuntimeConfig{
		ServerAddress:            new(string),
		CdnServer:                new(string),
		CdnPartialFileCapability: new(string),
		CdnCache:                 new(bool),
		CdnCacheDir:              new(string),
		ArchiveConnections:       new(int32),
		AdminPassword:            new(string),
		TapBondGain:              new(int32),
		AutoJudgeType:            new(int32),
		Tutorial:                 new(bool),
		DisableLoginBonus:        new(bool),
		LoginBonusSecond:         new(int32),
		TimeZone:                 new(string),
		DefaultContentAmount:     new(int32),
		MissionMultiplier:        new(int32),
		ResourceConfigType:       new(string),
		EventAutoSchedulerPeriod: new(string),
		MaintenanceUrl:           new(string),
		LocalTrustLoopback:       new(bool),
		WebUILanguage:            new(string),
		Locales:                  new(string),
	}
	*configs.ServerAddress = "0.0.0.0:8080"
	*configs.CdnServer = DefaultCdnServer
	*configs.CdnPartialFileCapability = "nothing"
	*configs.CdnCache = false
	*configs.CdnCacheDir = defaultCdnCacheDir()
	*configs.ArchiveConnections = 8
	*configs.AdminPassword = ""
	*configs.TapBondGain = 20
	*configs.AutoJudgeType = enum.JudgeTypePerfect
	*configs.Tutorial = false
	*configs.LoginBonusSecond = enum.HourSecondCount * 4
	*configs.TimeZone = ""
	*configs.DefaultContentAmount = 1073741823
	*configs.MissionMultiplier = 1
	*configs.ResourceConfigType = "free"
	*configs.EventAutoSchedulerPeriod = "disabled"
	*configs.MaintenanceUrl = "http://127.0.0.1:8080/webui/admin/"
	*configs.LocalTrustLoopback = false
	*configs.WebUILanguage = "en"
	*configs.Locales = "ja,en,zh,ko"
	return &configs
}

func Load(p string) *RuntimeConfig {
	if !utils.PathExists(p) {
		c := defaultConfigs()
		c.Save(p)
		return c
	}

	c := RuntimeConfig{}
	err := json.Unmarshal([]byte(utils.ReadAllText(p)), &c)
	if err != nil {
		log.Panic("config file is wrong, change/delete it and try again")
	}
	d := defaultConfigs()
	changed := false
	if c.ArchiveConnections != nil {
		*c.ArchiveConnections = c.ArchiveWorkers()
	}
	for i := 0; i < reflect.TypeOf(c).NumField(); i++ {
		f := reflect.ValueOf(&c).Elem().Field(i)
		if f.IsNil() {
			log.Println("Use default setting: ", reflect.TypeOf(c).Field(i).Name)
			f.Set(reflect.ValueOf(d).Elem().Field(i))
			changed = true
		}
		if !runtimeinit.InProcess {
			log.Println(reflect.TypeOf(c).Field(i).Name, ": ", loggedValue(reflect.TypeOf(c).Field(i), f.Elem()))
		}
	}
	if *c.CdnServer == "https://llsifas.catfolk.party/static/" {
		*c.CdnServer = "https://llsifas.imsofucking.gay/static/"
		changed = true
	}
	// On PC the default cdn_cache_dir is empty, which means "use the local static/ folder" (resolved
	// in the asset handler's cacheDir()). On Android (Termux / embedded APK), fill an empty value with
	// the shared sukusta folder so the cache is reachable by the game and the Python tooling.
	if *c.CdnCacheDir == "" && isAndroid() {
		*c.CdnCacheDir = DefaultCdnCacheDir
		changed = true
	}
	// Migrate PC configs written by older builds that hard-coded the Android sukusta path as the
	// default even on desktop: move them back to the static/ default (empty). This only runs off
	// Android, so a Termux/APK install keeps its sukusta cache untouched. A directory the user chose
	// for themselves is something else, but the old auto-default literal is safe to upgrade.
	if !isAndroid() && *c.CdnCacheDir == DefaultCdnCacheDir {
		*c.CdnCacheDir = ""
		changed = true
	}
	// Validate the enum-like settings at startup so a typo falls back to a sane default here,
	// with a clear log line, instead of surfacing later as a per-request panic (getPackUrl's
	// "wrong cdn_partial_file_capability") or a nil dereference (ResourceConfig() indexing an
	// unknown key returns nil, which the handlers then deref). Valid values are unchanged.
	if !oneOf(*c.CdnPartialFileCapability, "static_file", "mapped_file", "has_range_api", "nothing") {
		log.Println("Invalid cdn_partial_file_capability", *c.CdnPartialFileCapability, "- falling back to", *d.CdnPartialFileCapability)
		*c.CdnPartialFileCapability = *d.CdnPartialFileCapability
		changed = true
	}
	if _, ok := resourceConfigs[*c.ResourceConfigType]; !ok {
		log.Println("Invalid resource_config_type", *c.ResourceConfigType, "- falling back to", *d.ResourceConfigType)
		*c.ResourceConfigType = *d.ResourceConfigType
		changed = true
	}
	if !oneOf(*c.EventAutoSchedulerPeriod, "disabled", "1_day", "7_days") {
		log.Println("Invalid event_auto_scheduler_period", *c.EventAutoSchedulerPeriod, "- falling back to", *d.EventAutoSchedulerPeriod)
		*c.EventAutoSchedulerPeriod = *d.EventAutoSchedulerPeriod
		changed = true
	}
	if _, err := time.LoadLocation(*c.TimeZone); err != nil {
		log.Println("Invalid timezone", *c.TimeZone, "- falling back to the timezone of this device")
		*c.TimeZone = *d.TimeZone
		changed = true
	}
	if changed {
		// persist any newly-added fields (e.g. cdn_cache) back to config.json so the file always
		// reflects the current schema. without this, options added in an update never appear in an
		// existing config.json, so tools that edit the file (the menu toggle) can't find them.
		c.Save(p)
	}
	return &c
}

// loggedValue keeps passwords out of the start-up log, which players share in reports.
func loggedValue(field reflect.StructField, value reflect.Value) any {
	if field.Tag.Get("of_type") != "password" {
		return value
	}
	if value.String() == "" {
		return "[empty]"
	}
	return "[set]"
}

func (c *RuntimeConfig) Save(p string) error {
	data, err := json.Marshal(c)
	utils.CheckErr(err)
	utils.WriteAllText(p, string(data))
	return nil
}

func (c RuntimeConfig) ArchiveWorkers() int32 {
	if c.ArchiveConnections == nil {
		return 8
	}
	// The downloader keeps its connections alive and backs off on 429/503, so
	// it allows the same 32 concurrent file downloads as the Python provider.
	return max(1, min(32, *c.ArchiveConnections))
}

var confs = []*RuntimeConfig{}

func UpdateConfig(newConfig *RuntimeConfig) {
	confs = append(confs, Conf)
	workers := newConfig.ArchiveWorkers()
	newConfig.ArchiveConnections = &workers
	newConfig.Save(DataPath("config.json")) // this has lock so the file can't be corrupted
	// this should be safe because we overwrite the pointer, not the object
	// if someone had an old version of confs then they would just have an access to the old config until they discard it
	// this also assume the pointer size is less than machine word, which it should be
	Conf = newConfig
}

func (r RuntimeConfig) ResourceConfig() *ResourceConfig {
	return resourceConfigs[*r.ResourceConfigType]
}

// oneOf reports whether v equals one of the allowed values.
func oneOf(v string, allowed ...string) bool {
	for _, a := range allowed {
		if v == a {
			return true
		}
	}
	return false
}
