package requestlog

import (
	"bytes"
	"net"
	"net/http/httptest"
	"net/url"
	"os"
	"regexp"
	"strings"
	"syscall"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestAddressHidesOnlyTheAccountNumber(t *testing.T) {
	for address, want := range map[string]string{
		"/login/login?p=a&mv=2d61&id=4&u=123456789&l=ko&t=1": "/login/login?p=a&mv=2d61&id=4&u=*&l=ko&t=1",
		"/a?u=123456789":              "/a?u=*",
		"/a?%75=123456789&x=1":        "/a?%75=*&x=1",
		"/webui/user/x?user_id=12345": "/webui/user/x?user_id=*",
		"/a?u=":                       "/a?u=",
		"/a?menu=5&uu=6":              "/a?menu=5&uu=6",
		"/a?":                         "/a?",
		"/static/abc":                 "/static/abc",
	} {
		parsed, err := url.Parse(address)
		if err != nil {
			t.Fatal(err)
		}
		if got := Address(parsed); got != want {
			t.Errorf("%s: %s, want %s", address, got, want)
		}
	}
}

func run(t *testing.T, handler gin.HandlerFunc) string {
	t.Helper()
	gin.SetMode(gin.ReleaseMode)
	var output bytes.Buffer
	previous, previousError := gin.DefaultWriter, gin.DefaultErrorWriter
	gin.DefaultWriter, gin.DefaultErrorWriter = &output, &output
	defer func() { gin.DefaultWriter, gin.DefaultErrorWriter = previous, previousError }()
	engine := Engine()
	engine.POST("/login/login", handler)
	request := httptest.NewRequest("POST", "/login/login?l=ko&u=123456789&id=4", nil)
	request.Header.Set("Cookie", "elichika_local_x=PRIVATE-COOKIE")
	request.Header.Set("X-Elichika-Local-Access", "PRIVATE-TOKEN")
	request.Header.Set("User-Agent", "game")
	engine.ServeHTTP(httptest.NewRecorder(), request)
	for _, private := range []string{"123456789", "PRIVATE"} {
		if strings.Contains(output.String(), private) {
			t.Fatalf("%q is in the log: %s", private, output.String())
		}
	}
	return output.String()
}

func TestRequestLineKeepsGinsFormat(t *testing.T) {
	line := run(t, func(ctx *gin.Context) { ctx.String(200, "ok") })
	// The pattern SIFAS-Client's qa/original_client_smoke.py looks for.
	match := regexp.MustCompile(`(?m)^\[GIN\].*?\|\s*(\d{3})\s*\|.*?\|\s*POST\s+"([^"\r\n]+)"\s*$`).FindStringSubmatch(line)
	if match == nil || match[1] != "200" || match[2] != "/login/login?l=ko&u=*&id=4" {
		t.Fatalf("%q", line)
	}
}

func TestErrorReportsHideTheRequest(t *testing.T) {
	report := run(t, func(*gin.Context) { panic("wrong session key") })
	if !strings.Contains(report, "wrong session key") || !strings.Contains(report, "| 500 |") {
		t.Fatalf("%q", report)
	}
	closed := &net.OpError{Op: "read", Net: "tcp", Err: os.NewSyscallError("read", syscall.ECONNRESET)}
	report = run(t, func(*gin.Context) { panic(closed) })
	if !strings.Contains(report, "/login/login?l=ko&u=*&id=4 HTTP/1.1") || !strings.Contains(report, "User-Agent: game") {
		t.Fatalf("the report of a closed game lost its useful part: %q", report)
	}
}
