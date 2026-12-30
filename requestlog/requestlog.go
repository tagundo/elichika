// Package requestlog prints requests without account data. The log is meant to be
// shared when something goes wrong, so neither the account number in a request's
// address nor a login cookie may be in it.
package requestlog

import (
	"fmt"
	"io"
	"net/url"
	"regexp"
	"strings"
	"time"

	"github.com/gin-gonic/gin"
)

// The game sends its account number as "u"; the WebUI calls it "user_id".
var accountNames = map[string]bool{"u": true, "user_id": true}

// Address is a request address for the log: everything but the account number.
func Address(address *url.URL) string { return hide(address.String()) }

func hide(address string) string {
	path, query, found := strings.Cut(address, "?")
	if !found {
		return address
	}
	parts := strings.Split(query, "&")
	for index, part := range parts {
		name, value, _ := strings.Cut(part, "=")
		decoded, err := url.QueryUnescape(name)
		if err != nil {
			decoded = name
		}
		if value != "" && accountNames[decoded] {
			parts[index] = name + "=*"
		}
	}
	return path + "?" + strings.Join(parts, "&")
}

// Engine is gin.Default with a request line and an error report that hide account data.
func Engine() *gin.Engine {
	engine := gin.New()
	engine.Use(Logger(gin.DefaultWriter), gin.RecoveryWithWriter(errorWriter{gin.DefaultErrorWriter}))
	return engine
}

// Logger prints the same line as gin's own logger; QA tools read this format.
func Logger(out io.Writer) gin.HandlerFunc {
	return gin.LoggerWithConfig(gin.LoggerConfig{Output: out, Formatter: format})
}

func format(param gin.LogFormatterParams) string {
	var statusColor, methodColor, resetColor string
	if param.IsOutputColor() {
		statusColor, methodColor, resetColor = param.StatusCodeColor(), param.MethodColor(), param.ResetColor()
	}
	if param.Latency > time.Minute {
		param.Latency = param.Latency.Truncate(time.Second)
	}
	return fmt.Sprintf("[GIN] %v |%s %3d %s| %13v | %15s |%s %-7s %s %#v\n%s",
		param.TimeStamp.Format("2006/01/02 - 15:04:05"),
		statusColor, param.StatusCode, resetColor,
		param.Latency, param.ClientIP,
		methodColor, param.Method, resetColor,
		hide(param.Path), param.ErrorMessage)
}

var (
	accountInText = regexp.MustCompile(`([?&](?:u|user_id)=)[^&\s"]+`)
	loginHeader   = regexp.MustCompile(`(?im)^((?:Cookie|X-Elichika-Local-Access):)[^\r\n]*`)
)

// errorWriter covers the one report gin writes itself: when a player closes the game
// during a request, gin prints that request's address and headers.
type errorWriter struct{ out io.Writer }

func (w errorWriter) Write(data []byte) (int, error) {
	cleaned := accountInText.ReplaceAll(data, []byte("${1}*"))
	cleaned = loginHeader.ReplaceAll(cleaned, []byte("$1 *"))
	if _, err := w.out.Write(cleaned); err != nil {
		return 0, err
	}
	return len(data), nil
}
