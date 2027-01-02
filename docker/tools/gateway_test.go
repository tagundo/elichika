package main

import (
	"crypto/sha256"
	"net/http"
	"net/http/httptest"
	"net/url"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

const origin = "https://192.0.2.1:8772"

func request(method string) *http.Request {
	r := httptest.NewRequest(method, "/api/tools?lang=ko", nil)
	r.Host = "192.0.2.1:8772"
	r.SetBasicAuth("admin", "test password")
	if method == "POST" {
		r.Header.Set("Origin", origin)
	}
	return r
}

func TestProxy(t *testing.T) {
	backend := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.RequestURI() != "/api/tools?lang=ko" || r.Header.Get("Origin") != "http://"+r.Host ||
			r.Header.Get("X-Elichika-Internal") != "ticket" || r.Header.Get("Authorization") != "" ||
			r.Header.Get("Cookie") != "" || r.Header.Get("X-Forwarded-Host") != "" {
			t.Error("invalid upstream request")
		}
		w.Header().Set("Set-Cookie", "private=1")
		w.Header().Set("Access-Control-Allow-Origin", "*")
		w.WriteHeader(202)
	}))
	defer backend.Close()
	u, _ := url.Parse(backend.URL)
	p := panel(origin, u, sha256.Sum256([]byte("test password")), "ticket")
	r := request("POST")
	r.Header.Set("X-Elichika-Internal", "untrusted")
	r.Header.Set("Cookie", "browser=1")
	r.Header.Set("X-Forwarded-Host", "other.example")
	w := httptest.NewRecorder()
	p.ServeHTTP(w, r)
	if w.Code != 202 || w.Header().Get("Set-Cookie") != "" || w.Header().Get("Access-Control-Allow-Origin") != "" ||
		w.Header().Get("X-Frame-Options") != "DENY" {
		t.Fatal(w.Code, w.Header())
	}
}

func TestRejectBeforeProxy(t *testing.T) {
	p := panel(origin, nil, sha256.Sum256([]byte("test password")), "ticket")
	cases := []struct {
		name   string
		code   int
		mutate func(*http.Request)
	}{
		{"anonymous", 401, func(r *http.Request) { r.Header.Del("Authorization") }},
		{"wrong password", 401, func(r *http.Request) { r.SetBasicAuth("admin", "bad") }},
		{"wrong user", 401, func(r *http.Request) { r.SetBasicAuth("user", "test password") }},
		{"two credentials", 401, func(r *http.Request) { r.Header.Add("Authorization", "extra") }},
		{"wrong host", 403, func(r *http.Request) { r.Host = "other.example:8772" }},
		{"wrong port", 403, func(r *http.Request) { r.Host = "192.0.2.1:8770" }},
		{"missing origin", 403, func(r *http.Request) { r.Header.Del("Origin") }},
		{"duplicate origin", 403, func(r *http.Request) { r.Header.Add("Origin", origin) }},
		{"insecure origin", 403, func(r *http.Request) { r.Header.Set("Origin", "http://"+r.Host) }},
		{"different site", 403, func(r *http.Request) { r.Header.Set("Sec-Fetch-Site", "cross-site") }},
		{"foreign get", 403, func(r *http.Request) { r.Method = "GET"; r.Header.Set("Origin", "https://other.example") }},
		{"upgrade", 403, func(r *http.Request) { r.Header.Set("Upgrade", "websocket") }},
		{"method", 405, func(r *http.Request) { r.Method = "PUT" }},
		{"framing", 400, func(r *http.Request) { r.TransferEncoding = []string{"chunked"} }},
		{"over limit", 413, func(r *http.Request) { r.ContentLength = 16<<20 + 1 }},
		{"oversized import", 413, func(r *http.Request) { r.URL.Path = "/api/fs/import-file"; r.ContentLength = maxBody + 1 }},
		{"hop headers", 400, func(r *http.Request) { r.Header.Set("Connection", "Origin") }},
	}
	for _, c := range cases {
		t.Run(c.name, func(t *testing.T) {
			r := request("POST")
			c.mutate(r)
			w := httptest.NewRecorder()
			p.ServeHTTP(w, r)
			if w.Code != c.code {
				t.Fatalf("want %d, got %d", c.code, w.Code)
			}
		})
	}
}

func TestThrottling(t *testing.T) {
	p := panel(origin, nil, sha256.Sum256([]byte("test password")), "ticket")
	for i := 0; i < 21; i++ {
		r := request("GET")
		r.SetBasicAuth("admin", "bad")
		w := httptest.NewRecorder()
		p.ServeHTTP(w, r)
		if i == 20 && w.Code != 429 {
			t.Fatal(w.Code)
		}
	}
}

func TestFailClosed(t *testing.T) {
	dir := t.TempDir()
	ports := []string{"1234", "1235"}
	for _, host := range []string{"", "0.0.0.0", "::1", "127.0.0.1"} {
		if run(dir, host, ports) == nil {
			t.Fatal("invalid or missing configuration accepted")
		}
	}
	if err := os.WriteFile(filepath.Join(dir, "password"), []byte("admin"), 0600); err != nil {
		t.Fatal(err)
	}
	if err := run(dir, "127.0.0.1", ports); err == nil || !strings.Contains(err.Error(), "openssl") {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(dir, "password"), []byte(strings.Repeat("a", 64)), 0600); err != nil {
		t.Fatal(err)
	}
	r, w, err := os.Pipe()
	if err != nil {
		t.Fatal(err)
	}
	old := os.Stdin
	defer func() { os.Stdin = old; r.Close() }()
	os.Stdin = r
	w.WriteString(strings.Repeat("b", 64))
	w.Close()
	if err := run(dir, "192.0.2.1", ports); err == nil || !strings.Contains(err.Error(), "cert.pem") {
		t.Fatal(err)
	}
}
