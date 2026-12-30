package admin_test

import (
	"elichika/config"
	"elichika/webui/form/object_form"

	"path/filepath"
	"regexp"
	"strconv"
	"testing"
)

// The page refuses to send the settings while one number is outside its own limits,
// so the values of a new install have to be inside them.
func TestTheDefaultSettingsPassTheLimitsOfTheForm(t *testing.T) {
	defaults := config.Load(filepath.Join(t.TempDir(), "config.json"))
	form := object_form.GenerateWebForm(defaults, "config_form", "", "", "save")
	numbers := regexp.MustCompile(`<input name="(\w+)" type="number" value="(-?\d+)"([^>]*)/>`).FindAllStringSubmatch(form, -1)
	if len(numbers) < 4 {
		t.Fatalf("found %d number fields in the form", len(numbers))
	}
	for _, field := range numbers {
		value, _ := strconv.ParseInt(field[2], 10, 64)
		for limit, outside := range map[string]func(int64) bool{
			"min": func(limit int64) bool { return value < limit },
			"max": func(limit int64) bool { return value > limit },
		} {
			found := regexp.MustCompile(limit + `="(-?\d+)"`).FindStringSubmatch(field[3])
			if found == nil {
				continue
			}
			number, _ := strconv.ParseInt(found[1], 10, 64)
			if outside(number) {
				t.Errorf("%s: the default %d is outside %s=%d, the settings can't be saved", field[1], value, limit, number)
			}
		}
	}
}
