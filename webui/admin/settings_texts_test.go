package admin_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"html"
	"reflect"
	"strings"
	"testing"
)

// Every name and every choice of the settings page is in the language of the page.
// Kept in English: the names of the languages themselves and the judgements of the game.
func TestTheSettingsAreNamedInTheLanguageOfThePage(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	english := adminPage(t, server, "config_editor?l=en")
	settings := reflect.TypeOf(config.RuntimeConfig{})
	for _, language := range []string{"ko", "ja"} {
		page := adminPage(t, server, "config_editor?l="+language)
		if strings.Count(page, "<label>") != strings.Count(english, "<label>") || strings.Count(page, "<option") != strings.Count(english, "<option") {
			t.Fatalf("%s: the page has other fields than the English one", language)
		}
		for i := 0; i < settings.NumField(); i++ {
			field := settings.Field(i)
			label := field.Tag.Get("of_label")
			if field.Name != "AdminPassword" && !strings.Contains(english, "<label>"+html.EscapeString(label)+"</label>") {
				t.Fatalf("the English page lost the label %q", label)
			}
			if strings.Contains(page, "<label>"+label+"</label>") || strings.Contains(page, "<label>"+html.EscapeString(label)+"</label>") {
				t.Errorf("%s: %s is still named %q", language, field.Name, label)
			}
			if field.Name == "WebUILanguage" || field.Name == "AutoJudgeType" {
				continue
			}
			options := strings.Split(field.Tag.Get("of_options"), "\n")
			for j := 0; j+1 < len(options); j += 2 {
				if strings.Contains(page, ">"+html.EscapeString(options[j])+"</option>") {
					t.Errorf("%s: the choice %q of %s is still English", language, options[j], field.Name)
				}
			}
		}
		// the values that are sent stay the same
		for _, value := range []string{`value="nothing"`, `value="free"`, `value="7_days"`, `value="ja,en,zh,ko"`, `<option value="1"`} {
			if !strings.Contains(page, value) {
				t.Errorf("%s: %s is gone", language, value)
			}
		}
	}
}
