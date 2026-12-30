package config

import (
	"bytes"
	"elichika/log"
	"os"
	"path/filepath"
	"strings"
	"testing"
)

func TestStartupLogHidesThePassword(t *testing.T) {
	var output bytes.Buffer
	log.SetOutput(&output)
	defer log.SetOutput(os.Stderr)
	path := filepath.Join(t.TempDir(), "config.json")
	for content, want := range map[string]string{
		`{"admin_password":"PRIVATE-PASSWORD","server_address":"0.0.0.0:8080"}`: "AdminPassword :  [set]",
		`{"admin_password":"","server_address":"0.0.0.0:8080"}`:                 "AdminPassword :  [empty]",
	} {
		output.Reset()
		if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		Load(path)
		text := output.String()
		if !strings.Contains(text, want) || !strings.Contains(text, "ServerAddress :  0.0.0.0:8080") {
			t.Errorf("start-up log: %s", text)
		}
		if strings.Contains(text, "PRIVATE") {
			t.Errorf("the password is in the log: %s", text)
		}
	}
	if saved, _ := os.ReadFile(path); !strings.Contains(string(saved), `"admin_password":`) {
		t.Errorf("the setting itself was changed: %s", saved)
	}
}
