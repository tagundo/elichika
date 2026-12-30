package log

import (
	"bytes"
	"os"
	"strings"
	"testing"
)

type caller struct{}

//go:noinline
func (*caller) load(account int32, name string) { Panic("cannot load " + name) }

func TestPanicPrintsTheCallsWithoutTheirArguments(t *testing.T) {
	var output bytes.Buffer
	SetOutput(&output)
	defer SetOutput(os.Stderr)
	func() {
		defer func() {
			if recover() != "cannot load data" {
				t.Fatal("the panic value changed")
			}
		}()
		(&caller{}).load(123456789, "data")
	}()
	text := output.String()
	for _, wanted := range []string{"cannot load data", "log.(*caller).load(...)", "log_test.go:"} {
		if !strings.Contains(text, wanted) {
			t.Errorf("the trace lost %q: %s", wanted, text)
		}
	}
	if strings.Contains(text, "0x75bcd15") || strings.Contains(text, "123456789") {
		t.Errorf("the trace has the account number: %s", text)
	}
}
