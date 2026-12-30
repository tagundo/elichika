// Package sifac_runtime hands the SIFAC cue data that sifac_runtime_data.py
// published on this server to a client running somewhere else.
//
//	/sifac/runtime/...     the Global game
//	/sifac/runtime/jp/...  the Japanese game, whose songs have their own stages
package sifac_runtime

import (
	"elichika/config"
	"elichika/router"

	"crypto/sha256"
	"encoding/hex"
	"net/http"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

var setName = regexp.MustCompile(`^set-[0-9a-f]{16}$`)

// region is the folder of a region's sets below sifac-runtime, and its part of the URL.
type region string

// active returns the folder of the set 'current' names.
func (r region) active() (string, bool) {
	root := filepath.Join(config.DataPath("sifac-runtime"), string(r))
	name, err := os.ReadFile(filepath.Join(root, "current"))
	set := strings.TrimSpace(string(name))
	if err != nil || !setName.MatchString(set) {
		return "", false
	}
	return filepath.Join(root, "sets", set), true
}

func digest(data []byte) string {
	sum := sha256.Sum256(data)
	return hex.EncodeToString(sum[:])
}

func (r region) current(ctx *gin.Context) {
	folder, ok := r.active()
	index, indexErr := os.ReadFile(filepath.Join(folder, "index"))
	links, linksErr := os.ReadFile(filepath.Join(folder, "stage-links.tsv"))
	if !ok || indexErr != nil || linksErr != nil {
		ctx.Status(http.StatusNotFound)
		return
	}
	ctx.Header("Cache-Control", "no-store")
	ctx.JSON(http.StatusOK, gin.H{"set": filepath.Base(folder), "index": digest(index), "links": digest(links)})
}

// listed reports whether the set's index names the file; nothing else is served.
func listed(folder, key string) bool {
	index, err := os.ReadFile(filepath.Join(folder, "index"))
	if err != nil || key == "" {
		return false
	}
	for _, row := range strings.Split(string(index), "\n") {
		if name, _, ok := strings.Cut(row, " "); ok && name == key {
			return true
		}
	}
	return false
}

func serve(ctx *gin.Context, folder, key string) {
	path := filepath.Join(folder, filepath.FromSlash(key))
	info, err := os.Lstat(path)
	if err != nil || !info.Mode().IsRegular() {
		ctx.Status(http.StatusNotFound)
		return
	}
	file, err := os.Open(path)
	if err != nil {
		ctx.Status(http.StatusNotFound)
		return
	}
	defer file.Close()
	ctx.Header("Content-Type", "application/octet-stream")
	http.ServeContent(ctx.Writer, ctx.Request, "", time.Time{}, file)
}

func (r region) table(key string) gin.HandlerFunc {
	return func(ctx *gin.Context) {
		folder, ok := r.active()
		if !ok {
			ctx.Status(http.StatusNotFound)
			return
		}
		serve(ctx, folder, key)
	}
}

func (r region) file(ctx *gin.Context) {
	key := strings.TrimPrefix(ctx.Param("key"), "/")
	folder, ok := r.active()
	if !ok || !listed(folder, key) {
		ctx.Status(http.StatusNotFound)
		return
	}
	serve(ctx, folder, key)
}

// One preference per server. Clients sample it when opening a regular MV.
func stockShadow(ctx *gin.Context) {
	raw, err := os.ReadFile(config.DataPath("sifas-mv-shadow"))
	mode := "stock"
	if err == nil && string(raw) == "sifac" {
		mode = "sifac"
	}
	ctx.Header("Cache-Control", "no-store")
	ctx.String(http.StatusOK, mode)
}

func init() {
	router.AddHandler("/sifac/runtime", "GET", "/stock-shadow", stockShadow)
	for path, r := range map[string]region{"": "", "/jp": "jp"} {
		router.AddHandler("/sifac/runtime", "GET", path+"/current", r.current)
		router.AddHandler("/sifac/runtime", "GET", path+"/index", r.table("index"))
		router.AddHandler("/sifac/runtime", "GET", path+"/stage-links.tsv", r.table("stage-links.tsv"))
		router.AddHandler("/sifac/runtime", "GET", path+"/files/*key", r.file)
	}
}
