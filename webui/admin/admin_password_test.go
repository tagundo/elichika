package admin_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"io"
	"net/http"
	"os"
	"strings"
	"testing"
)

// The settings page never shows the password, so the field is empty whenever another setting is saved.
func TestSavingSettingsWithAnEmptyPasswordFieldKeepsTheAdminPassword(t *testing.T) {
	server := gametest.NewServer(t)
	before, err := os.ReadFile(config.DataPath("config.json"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.WriteFile(config.DataPath("config.json"), before, 0600) })
	trust, password := true, "pw1test"
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback, conf.AdminPassword = &trust, &password })

	values := currentSettings()
	values["AdminPassword"] = ""
	values["TimeZone"] = "Asia/Seoul"
	if message := adminForm(t, server, "edit_config", values); !strings.HasPrefix(message, "Config updated") {
		t.Fatal(message)
	}
	saved := config.Load(config.DataPath("config.json"))
	if *config.Conf.AdminPassword != "pw1test" || *saved.AdminPassword != "pw1test" {
		t.Fatalf("the password became %q, saved as %q", *config.Conf.AdminPassword, *saved.AdminPassword)
	}
	if *saved.TimeZone != "Asia/Seoul" {
		t.Fatalf("the other setting was not saved: %q", *saved.TimeZone)
	}

	// a new password is still stored
	values = currentSettings()
	values["AdminPassword"] = "pw2test"
	if message := adminForm(t, server, "edit_config", values); !strings.HasPrefix(message, "Config updated") {
		t.Fatal(message)
	}
	if saved = config.Load(config.DataPath("config.json")); *saved.AdminPassword != "pw2test" {
		t.Fatalf("the new password was saved as %q", *saved.AdminPassword)
	}

	// the page hides the field, says what leaving it empty does, and never contains the password
	for language, label := range map[string]string{
		"en": "leave empty to keep the current one",
		"ko": "비워 두면 지금 비밀번호를 그대로 둡니다",
		"ja": "空欄なら今のパスワードのまま",
	} {
		page, err := http.Get(server.URL() + "/webui/admin/config_editor?l=" + language)
		if err != nil {
			t.Fatal(err)
		}
		contents, err := io.ReadAll(page.Body)
		page.Body.Close()
		if err != nil || page.StatusCode != http.StatusOK {
			t.Fatalf("%s: HTTP %d %v", language, page.StatusCode, err)
		}
		text := string(contents)
		if !strings.Contains(text, label) || !strings.Contains(text, `<input name="AdminPassword" type="password" autocomplete="new-password" value=""/>`) || strings.Contains(text, "pw2test") {
			t.Errorf("%s: the password field is not as expected", language)
		}
	}
}
