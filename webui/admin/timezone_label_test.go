package admin_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"io"
	"net/http"
	"strings"
	"testing"
)

func TestTheSettingsSayWhatAnEmptyTimeZoneMeans(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	for language, label := range map[string]string{
		"en": "empty = the timezone of this device",
		"ko": "비우면 이 기기의 시간대",
		"ja": "空欄ならこの端末のタイムゾーン",
	} {
		page, err := http.Get(server.URL() + "/webui/admin/config_editor?l=" + language)
		if err != nil {
			t.Fatal(err)
		}
		contents, err := io.ReadAll(page.Body)
		page.Body.Close()
		if err != nil || page.StatusCode != http.StatusOK || !strings.Contains(string(contents), label) {
			t.Errorf("%s: HTTP %d, the label is missing: %v", language, page.StatusCode, err)
		}
	}
}
