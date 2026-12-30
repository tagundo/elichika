package upgrades

import (
	"os"
	"path/filepath"
	"testing"
)

func newQualityFixture(t *testing.T, switches string) (string, string) {
	t.Helper()
	dir := t.TempDir()
	path := filepath.Join(dir, "masterdata.db")
	database := testDatabase(t, path)
	execTestSQL(t, database,
		`CREATE TABLE m_live_quality_setting (set_id INTEGER, quality_mode INTEGER, rendering_resolution INTEGER, frame_rate_60fps INTEGER, PRIMARY KEY (set_id, quality_mode))`,
		`INSERT INTO m_live_quality_setting VALUES (3, 10, 1440, 0), (3, 20, 1080, 0), (3, 30, 720, 0), (3, 40, 640, 0), (4, 50, 1080, 0)`,
	)
	if switches != "" {
		execTestSQL(t, database, switches)
	}
	if err := database.Close(); err != nil {
		t.Fatal(err)
	}
	return path, filepath.Join(dir, ".game-quality", "gl.initial.json")
}

func qualitySwitches(t *testing.T, path string) string {
	t.Helper()
	database := testDatabase(t, path)
	defer database.Close()
	var all string
	if err := database.QueryRow("SELECT GROUP_CONCAT(quality_mode || ':' || rendering_resolution || ':' || frame_rate_60fps) FROM (SELECT * FROM m_live_quality_setting ORDER BY set_id, quality_mode)").Scan(&all); err != nil {
		t.Fatal(err)
	}
	return all
}

func TestLiveQuality60FPS(t *testing.T) {
	path, record := newQualityFixture(t, "")
	if changed, err := LiveQuality60FPS(path, record); err != nil || changed != 3 {
		t.Fatal(changed, err)
	}
	// Only the switch of the three qualities changes; an own resolution stays.
	if got := qualitySwitches(t, path); got != "10:1440:1,20:1080:1,30:720:0,40:640:0,50:1080:1" {
		t.Fatal(got)
	}
	if changed, err := LiveQuality60FPS(path, record); err != nil || changed != 0 {
		t.Fatal("a second start changed the database", changed, err)
	}
}

func TestLiveQuality60FPSKeepsOwnerChoices(t *testing.T) {
	path, record := newQualityFixture(t, "UPDATE m_live_quality_setting SET frame_rate_60fps = 1 WHERE quality_mode = 30")
	before := qualitySwitches(t, path)
	if changed, err := LiveQuality60FPS(path, record); err != nil || changed != 0 || qualitySwitches(t, path) != before {
		t.Fatal("changed a customized table", changed, err)
	}
	path, record = newQualityFixture(t, "")
	if err := os.MkdirAll(filepath.Dir(record), 0700); err != nil {
		t.Fatal(err)
	}
	writeTestScript(t, record, "{}")
	before = qualitySwitches(t, path)
	if changed, err := LiveQuality60FPS(path, record); err != nil || changed != 0 || qualitySwitches(t, path) != before {
		t.Fatal("changed a table the owner has edited", changed, err)
	}
}

func TestLiveQuality60FPSWithoutTable(t *testing.T) {
	path := filepath.Join(t.TempDir(), "masterdata.db")
	database := testDatabase(t, path)
	execTestSQL(t, database, `CREATE TABLE other (id INTEGER)`)
	database.Close()
	if changed, err := LiveQuality60FPS(path, path+".json"); err != nil || changed != 0 {
		t.Fatal(changed, err)
	}
}
