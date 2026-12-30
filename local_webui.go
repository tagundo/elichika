//go:build !embedded

package main

import (
	"net"
	"net/http"
	"os"
	"strings"
)

// A launcher that offers LAN play sets this to keep the WebUI on its own device.
const webUILocalOnlyEnvironment = "ELICHIKA_WEBUI_LOCAL_ONLY"

// webUIBoundary wraps the whole router: gin answers trailing-slash redirects
// before any middleware. Only the real TCP peer counts, never proxy headers.
func webUIBoundary(next http.Handler) http.Handler {
	if os.Getenv(webUILocalOnlyEnvironment) != "1" {
		return next
	}
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path == "/webui" || strings.HasPrefix(r.URL.Path, "/webui/") {
			host, _, _ := net.SplitHostPort(r.RemoteAddr)
			if peer := net.ParseIP(host); peer == nil || !peer.IsLoopback() {
				http.NotFound(w, r)
				return
			}
		}
		next.ServeHTTP(w, r)
	})
}
