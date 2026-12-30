//go:build !embedded

package main

import (
	"elichika/clientdb"
	"elichika/config"
	_ "elichika/handler"
	"elichika/handler/asset"
	"elichika/log"
	"elichika/managementmode"
	"elichika/requestlog"
	"elichika/router"
	"elichika/shutdown"
	_ "elichika/subsystem"
	"elichika/subsystem/user_training_tree"
	"elichika/userdata"
	_ "elichika/webui"

	"net"
	"net/http"
	"os"
	"runtime"

	"github.com/gin-gonic/gin"
)

// with some cli, we keep the server open
// return true to keep open
func checkCli() bool {
	if os.Args[1] == "rebuild_assets" {
		if len(os.Args) > 2 && os.Args[2] == "keep_alive" {
			return true
		}
	}
	if os.Args[1] == "fix_training_trees" {
		user_training_tree.FixUsersTrainingTrees()
	}
	if os.Args[1] == "download_packs" {
		options, err := asset.ParseDownloadOptions(os.Args[2:])
		if err != nil {
			log.Println("download_packs:", err)
			os.Exit(1)
		} else if options.Scoped {
			if err := asset.DownloadMissing(options.Workers, options.Selection); err != nil {
				log.Println("download_packs:", err)
				os.Exit(1)
			}
		} else {
			asset.DownloadAllMissing(options.Workers)
		}
	}
	if os.Args[1] == "download_archive" {
		if err := runArchiveDownload(os.Args[2:]); err != nil {
			log.Println("download_archive:", err)
			os.Exit(1)
		}
	}
	if os.Args[1] == "download_sifac_stages" {
		// SIFAC stage library: archive.org first, then the GitHub release; never cdn_server.
		workers, ids, err := asset.ParseSIFACStageOptions(os.Args[2:])
		if err == nil {
			err = asset.DownloadSIFACStages(workers, ids)
		}
		if err != nil {
			log.Println("download_sifac_stages:", err)
			os.Exit(1)
		}
	}
	if os.Args[1] == "archive_required" {
		if err := writeArchiveRequired(os.Stdout, os.Args[2:]); err != nil {
			log.Println("archive_required:", err)
			os.Exit(1)
		}
		return false
	}
	if os.Args[1] == "reset_accounts" {
		// wipe ALL accounts back to a new-account state while keeping their logins
		// (u_authentication). Used by the app's "Reset server" console action right
		// after the vanilla game data has been restored.
		resetAllAccounts()
	}
	if os.Args[1] == "cdn_cache" {
		// toggle (or set on/off) the CDN cache flag in config.json, so the app can
		// expose it as a console button. os.Args[2]: on | off | toggle (default toggle).
		if config.Conf.CdnCache == nil {
			b := false
			config.Conf.CdnCache = &b
		}
		next := !*config.Conf.CdnCache
		if len(os.Args) > 2 {
			switch os.Args[2] {
			case "on", "true", "1":
				next = true
			case "off", "false", "0":
				next = false
			}
		}
		*config.Conf.CdnCache = next
		if err := config.Conf.Save("./config.json"); err != nil {
			log.Println("cdn_cache: save failed:", err)
		} else if next {
			log.Println("cdn_cache: now ON (restart the server to apply)")
		} else {
			log.Println("cdn_cache: now OFF (restart the server to apply)")
		}
	}
	log.Println("CLI is reserved for special behaviour, the server will now exit, start it again without any argument!")
	return false
}

func main() {
	if config.NativePreview.Root != "" {
		if err := serveNativePreview(); err != nil {
			log.Panic(err)
		}
		return
	}
	management := managementmode.Enabled()
	if len(os.Args) > 1 && !management {
		if !checkCli() {
			return
		}
	}
	userdata.Init()
	runtime.GC()
	gin.SetMode(gin.ReleaseMode)
	if management {
		if err := serveManagement(); err != nil {
			log.Panic(err)
		}
		return
	}

	r := requestlog.Engine()
	router.Router(r)
	log.Println("server address: ", *config.Conf.ServerAddress)
	log.Println("WebUI address: ", *config.Conf.ServerAddress+"/webui/...")
	go func() {
		listener, err := net.Listen("tcp", *config.Conf.ServerAddress)
		if err != nil {
			log.Panic(err)
			return
		}
		go clientdb.PruneClientDBCache()
		go asset.SweepSIFACStageTempsAtStartup()
		if err := http.Serve(listener, webUIBoundary(r.Handler())); err != nil {
			log.Panic(err)
		}
	}()
	shutdown.ReceiveFinalSignal()
}
