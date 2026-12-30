//go:build !embedded

package main

import (
	"net/http"
	"net/http/httptest"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestWebUIStaysOnTheLaunchersDevice(t *testing.T) {
	gin.SetMode(gin.TestMode)
	router := gin.New()
	ok := func(ctx *gin.Context) { ctx.Status(http.StatusOK) }
	for _, path := range []string{"/", "/webuix", "/webui/webui.css", "/webui/admin/", "/webui/admin/login", "/webui/user/"} {
		router.Any(path, ok)
	}
	reply := func(remote, method, target string) int {
		request := httptest.NewRequest(method, target, nil)
		request.RemoteAddr = remote
		request.Header.Set("X-Forwarded-For", "127.0.0.1")
		request.Header.Set("X-Real-Ip", "127.0.0.1")
		response := httptest.NewRecorder()
		webUIBoundary(router).ServeHTTP(response, request)
		return response.Code
	}
	local := []string{"127.0.0.1:4000", "127.8.8.8:4000", "[::1]:4000", "[::ffff:127.0.0.1]:4000"}
	remote := []string{"192.168.1.50:4000", "[::ffff:192.168.1.50]:4000", "[2001:db8::5]:4000", "[fe80::5%en0]:4000", "", "127.0.0.1"}
	pages := []string{"/webui/webui.css", "/webui/admin/", "/webui/admin/login", "/%77ebui/admin/login", "/webui/user/"}

	t.Setenv(webUILocalOnlyEnvironment, "1")
	for _, method := range []string{http.MethodGet, http.MethodPost} {
		for _, peer := range local {
			for _, path := range append([]string{"/", "/webuix"}, pages...) {
				if code := reply(peer, method, path); code != http.StatusOK {
					t.Errorf("%s %s from %s: %d", method, path, peer, code)
				}
			}
		}
		for _, peer := range remote {
			for _, path := range append([]string{"/webui", "/webui/", "/webui/admin", "/webui/unknown"}, pages...) {
				if code := reply(peer, method, path); code != http.StatusNotFound {
					t.Errorf("%s %s from %q: %d", method, path, peer, code)
				}
			}
			for _, path := range []string{"/", "/webuix"} {
				if code := reply(peer, method, path); code != http.StatusOK {
					t.Errorf("game route %s %s from %q: %d", method, path, peer, code)
				}
			}
		}
	}

	// Android, Docker and PC servers do not set the variable.
	for _, value := range []string{"", "0"} {
		t.Setenv(webUILocalOnlyEnvironment, value)
		if code := reply(remote[0], http.MethodGet, "/webui/admin/login"); code != http.StatusOK {
			t.Errorf("%q changed an ordinary server: %d", value, code)
		}
	}
}
