// The two Python panels are local-only applications. Give each one an
// authenticated origin without relaxing their desktop/mobile trust policy.
package main

import (
	"crypto/sha256"
	"crypto/subtle"
	"crypto/tls"
	"encoding/hex"
	"errors"
	"fmt"
	"io"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"time"
)

const maxBody = 2 << 30

// Limit failed attempts, not authenticated traffic (the viewer loads many
// resources concurrently). Never log credentials or URLs containing paths.
type throttle struct {
	sync.Mutex
	until    time.Time
	failures int
}

func (t *throttle) blocked() bool {
	t.Lock()
	defer t.Unlock()
	if time.Now().After(t.until) {
		t.until = time.Now().Add(time.Minute)
		t.failures = 0
	}
	t.failures++
	return t.failures > 20
}

func panel(origin string, upstream *url.URL, secret [32]byte, ticket string) http.Handler {
	var bad throttle
	proxy := &httputil.ReverseProxy{
		Transport:     &http.Transport{Proxy: nil, MaxConnsPerHost: 64, DisableCompression: true},
		FlushInterval: -1,
		Rewrite: func(p *httputil.ProxyRequest) {
			p.SetURL(upstream)
			p.Out.Host = upstream.Host
			for _, name := range []string{"Authorization", "Cookie", "Referer", "Proxy-Authorization"} {
				p.Out.Header.Del(name)
			}
			p.Out.Header.Set("X-Elichika-Internal", ticket)
			if p.In.Header.Get("Origin") != "" {
				p.Out.Header.Set("Origin", upstream.String())
			}
		},
		ModifyResponse: func(resp *http.Response) error {
			resp.Header.Del("Set-Cookie")
			resp.Header.Del("Access-Control-Allow-Origin")
			resp.Header.Set("Cache-Control", "private, no-store")
			return nil
		},
	}
	public, _ := url.Parse(origin)
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		h := w.Header()
		h.Set("Cache-Control", "no-store")
		h.Set("X-Content-Type-Options", "nosniff")
		h.Set("X-Frame-Options", "DENY")
		h.Set("Content-Security-Policy", "frame-ancestors 'none'; base-uri 'self'; object-src 'none'; form-action 'self'")
		h.Set("Referrer-Policy", "same-origin")
		h.Set("Cross-Origin-Resource-Policy", "same-origin")
		reject := func(code int) { http.Error(w, http.StatusText(code), code) }
		if !strings.EqualFold(r.Host, public.Host) || r.URL.IsAbs() || !strings.HasPrefix(r.RequestURI, "/") ||
			strings.HasPrefix(r.RequestURI, "//") || r.Header.Get("Upgrade") != "" {
			reject(403)
			return
		}
		if r.Method != "GET" && r.Method != "POST" {
			reject(405)
			return
		}
		origins := r.Header.Values("Origin")
		if len(origins) > 1 || len(origins) == 1 && origins[0] != origin || r.Method == "POST" && len(origins) != 1 {
			reject(403)
			return
		}
		if site := r.Header.Get("Sec-Fetch-Site"); site != "" && site != "none" && site != "same-origin" {
			reject(403)
			return
		}
		user, pass, ok := r.BasicAuth()
		digest := sha256.Sum256([]byte(pass))
		if !ok || len(r.Header.Values("Authorization")) != 1 || user != "admin" || subtle.ConstantTimeCompare(digest[:], secret[:]) != 1 {
			if r.Header.Get("Authorization") != "" && bad.blocked() {
				h.Set("Retry-After", "60")
				reject(429)
				return
			}
			h.Set("WWW-Authenticate", `Basic realm="Elichika tools", charset="UTF-8"`)
			reject(401)
			return
		}
		if len(r.TransferEncoding) != 0 || r.ContentLength < 0 || (r.Method == "GET" && r.ContentLength != 0) {
			reject(400)
			return
		}
		limit := int64(16 << 20)
		if strings.HasPrefix(r.URL.Path, "/api/addon-files/") || r.URL.Path == "/api/fs/import-file" {
			limit = maxBody
		} else if strings.HasPrefix(r.URL.Path, "/api/mv-studio/") || strings.HasPrefix(r.URL.Path, "/api/viewer/") {
			limit = 128 << 20
		}
		if r.ContentLength > limit {
			reject(413)
			return
		}
		if r.Header.Get("Connection") != "" && !strings.EqualFold(r.Header.Get("Connection"), "keep-alive") && !strings.EqualFold(r.Header.Get("Connection"), "close") {
			reject(400)
			return
		}
		proxy.ServeHTTP(w, r)
	})
}

func run(dir, host string, ports []string) error {
	check := len(ports) == 1 && ports[0] == "--check"
	if !check && len(ports) != 2 {
		return errors.New("expected two internal panel ports")
	}
	addr := net.ParseIP(host)
	if addr == nil || addr.To4() == nil || addr.IsUnspecified() || addr.String() != host {
		return errors.New("set ELICHIKA_TOOLS_IP to 127.0.0.1 or a specific NAS IPv4 address")
	}
	password, err := os.ReadFile(filepath.Join(dir, "password"))
	if err != nil {
		return err
	}
	pass := strings.TrimSuffix(string(password), "\n")
	if _, err := hex.DecodeString(pass); err != nil || len(pass) != 64 {
		return errors.New("generate the password file with openssl rand -hex 32")
	}
	scheme := "http"
	var tc *tls.Config
	if host != "127.0.0.1" {
		cert, err := tls.LoadX509KeyPair(filepath.Join(dir, "cert.pem"), filepath.Join(dir, "key.pem"))
		if err != nil {
			return err
		}
		tc = &tls.Config{Certificates: []tls.Certificate{cert}, MinVersion: tls.VersionTLS12}
		scheme = "https"
	}
	if check {
		return nil
	}
	ticket, err := io.ReadAll(io.LimitReader(os.Stdin, 65))
	if err != nil || len(ticket) != 64 {
		return errors.New("missing backend credential")
	}
	var listeners []net.Listener
	defer func() {
		for _, l := range listeners {
			l.Close()
		}
	}()
	var servers []*http.Server
	for i, external := range []string{"8772", "8770"} {
		port, err := strconv.Atoi(ports[i])
		if err != nil || port < 1 || port > 65535 {
			return errors.New("invalid internal port")
		}
		upstream := &url.URL{Scheme: "http", Host: net.JoinHostPort("127.0.0.1", ports[i])}
		origin := scheme + "://" + net.JoinHostPort(host, external)
		ln, err := net.Listen("tcp4", "0.0.0.0:"+external)
		if err != nil {
			return err
		}
		if tc != nil {
			ln = tls.NewListener(ln, tc)
		}
		listeners = append(listeners, ln)
		servers = append(servers, &http.Server{Handler: panel(origin, upstream, sha256.Sum256([]byte(pass)), string(ticket)),
			ReadHeaderTimeout: 10 * time.Second, ReadTimeout: 15 * time.Minute, IdleTimeout: 60 * time.Second, MaxHeaderBytes: 32768})
	}
	errs := make(chan error, 2)
	for i, s := range servers {
		go func(s *http.Server, l net.Listener) { errs <- s.Serve(l) }(s, listeners[i])
	}
	fmt.Println("Authenticated Elichika tools ready on 8772 and 8770 (" + scheme + ")")
	return <-errs
}
func main() {
	if err := run("/run/tools-secrets", os.Getenv("ELICHIKA_TOOLS_IP"), os.Args[1:]); err != nil {
		log.Fatal(err)
	}
}
