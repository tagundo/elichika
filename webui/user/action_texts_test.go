package user_test

import (
	"elichika/tests/gametest"
	"regexp"
	"slices"
	"strings"
	"testing"
)

func TestAccountActionsKeepTheirFieldsAcrossLanguages(t *testing.T) {
	server := gametest.NewServer(t)
	// Form targets, IDs, limits and option values must never be translated.
	pattern := regexp.MustCompile(`(?:onclick|id|name|min|max)="[^"]*"|<option value="[^"]*"|<input type="hidden"[^>]+>`)
	for path, labels := range map[string][]string{
		"builder":         {"Add user EXP", "계정 경험치 추가", "プレイヤー経験値を追加"},
		"resource_helper": {"Add LP candies", "LP 사탕 추가", "LPキャンディを追加"},
		"add_present":     {"Content amount:", "수량", "数量"},
	} {
		var original []string
		for n, lang := range []string{"en", "ko", "ja", "en"} {
			page := userPage(t, server, path+"?l="+lang)
			if !strings.Contains(page, labels[n%3]) || n%3 != 0 && strings.Contains(page, labels[0]) {
				t.Errorf("wrong label for %s %s", path, lang)
			}
			fields := pattern.FindAllString(page, -1)
			if n == 0 {
				original = fields
			}
			if len(fields) == 0 || !slices.Equal(original, fields) {
				t.Errorf("form values changed in %s %s", path, lang)
			}
			if path == "builder" {
				if strings.Count(page, "<select ") != strings.Count(page, "</select>") || strings.Count(page, `name="confirm"`) != 3 || !strings.Contains(page, "confirm(this.dataset.confirm)") {
					t.Errorf("missing selection or confirmation: %s", lang)
				}
				if n%3 != 0 && (strings.Contains(page, "Everyone</option>") || strings.Contains(page, "I want to clear")) {
					t.Errorf("untranslated controls: %s", lang)
				}
			}
		}
	}
}

func TestAccountActionMessagesFollowPageLanguage(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(3101, "en")
	for _, c := range []struct {
		path, lang, part string
		values           map[string]string
	}{
		{"builder/add_lp", "ko", "LP를 7만큼 추가했습니다.", map[string]string{"lp": "7"}},
		{"builder/add_lp", "ja", "LPを7追加しました。", map[string]string{"lp": "7"}},
		{"builder/clear_mission", "ja", "確認欄", nil},
		{"builder/unlock_main_story", "ko", "확인란", nil},
		{"accessory", "ko", "희귀도", nil},
		{"accessory", "ja", "レアリティ", nil},
		{"add_present", "ko", "아이템 ID", nil},
		{"add_present", "ja", "アイテムID", nil},
		{"builder/add_lp", "en", "Added LP: 7", map[string]string{"lp": "7"}},
	} {
		status, body := webuiPost(player, player.URL()+"/webui/user/"+c.path+"?l="+c.lang, c.values)
		response, failure := importResult(t, status, body)
		if failure != "" || !strings.Contains(response, c.part) {
			t.Errorf("%s %s got %q, %q", c.path, c.lang, response, failure)
		}
	}
}
