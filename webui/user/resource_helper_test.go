package user_test

import (
	"elichika/enum"
	"elichika/gamedata"
	"elichika/tests/gametest"

	"regexp"
	"testing"
)

func TestResourceHelperAddsWhatItSays(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	html := webuiPage(player, "resource_helper")
	for label, contentType := range map[string]int32{
		"Add accessory practice items":  enum.ContentTypeAccessoryLevelUp,
		"Add accessory rarity up items": enum.ContentTypeAccessoryRarityUp,
	} {
		server.Exec("DELETE FROM u_present_item")
		form := regexp.MustCompile(`<label>` + label + `</label>(?s:.*?)name="id" value="(\d+)"`).FindStringSubmatch(html)
		if form == nil {
			t.Fatalf("the page has no form %q", label)
		}
		webuiAnswer(player, "resource_helper", "form_"+form[1], map[string]string{"id": form[1], "amount": "10"})
		want := len(gamedata.GamedataByLocale["en"].ContentsByContentType[contentType])
		got := server.Count("u_present_item", "content_type = ? AND content_amount = 10", contentType)
		if all := server.Count("u_present_item", "true"); want == 0 || got != want || all != want {
			t.Fatalf("%q added %d presents, %d of them of type %d, want %d", label, all, got, contentType, want)
		}
	}
}

// Pressing the button before an amount is entered has to be stopped by the page:
// without the number the server answers with an error, which logs the user out.
func TestAnAmountIsAskedForBeforeAnythingIsSent(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	for path, count := range map[string]int{"resource_helper": 11, "builder": 6} {
		fields := regexp.MustCompile(`<input type="number"[^>]*>`).FindAllString(webuiPage(player, path), -1)
		if len(fields) != count {
			t.Errorf("%s has %d number fields, expected %d", path, len(fields), count)
		}
		for _, field := range fields {
			if !regexp.MustCompile(` required>$`).MatchString(field) {
				t.Errorf("%s: %s can be sent empty", path, field)
			}
		}
	}
}
