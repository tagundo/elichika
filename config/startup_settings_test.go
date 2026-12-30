package config

import (
	"encoding/json"
	"os"
	"os/exec"
	"path/filepath"
	"testing"
	"time"
)

const settingsStartupCase = "ELICHIKA_TEST_SETTINGS_STARTUP"

// A setting that was typed wrong in config.json must not keep the server from starting.
func TestUnknownSettingsDuringPackageInitialization(t *testing.T) {
	binary, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	for _, test := range []struct{ timeZone, period, wantTimeZone, wantPeriod string }{
		{"KST", "7_days", "", "7_days"},
		{"Asia/Soul", "disabled", "", "disabled"},
		{"Asia/Seoul", "3_days", "Asia/Seoul", "disabled"},
		{"", "1_day", "", "1_day"},
	} {
		t.Run(test.timeZone+" "+test.period, func(t *testing.T) {
			directory := t.TempDir()
			contents, err := json.Marshal(map[string]string{"timezone": test.timeZone, "event_auto_scheduler_period": test.period})
			if err != nil {
				t.Fatal(err)
			}
			if err = os.WriteFile(filepath.Join(directory, "config.json"), contents, 0600); err != nil {
				t.Fatal(err)
			}
			wanted, err := json.Marshal([]string{test.wantTimeZone, test.wantPeriod})
			if err != nil {
				t.Fatal(err)
			}
			command := exec.Command(binary, "-test.run=^TestSettingsStartupChild$")
			command.Dir = directory
			command.Env = append(os.Environ(), settingsStartupCase+"="+string(wanted), "TZ=Asia/Tokyo", "PREFIX=")
			if output, err := command.CombinedOutput(); err != nil {
				t.Fatalf("startup: %v\n%s", err, output)
			}
		})
	}
}

func TestSettingsStartupChild(t *testing.T) {
	wanted := []string{}
	if os.Getenv(settingsStartupCase) == "" {
		t.Skip("only run in a fresh startup subprocess")
	}
	if err := json.Unmarshal([]byte(os.Getenv(settingsStartupCase)), &wanted); err != nil {
		t.Fatal(err)
	}
	if *Conf.TimeZone != wanted[0] || *Conf.EventAutoSchedulerPeriod != wanted[1] {
		t.Fatalf("started with timezone %q and event period %q, want %q", *Conf.TimeZone, *Conf.EventAutoSchedulerPeriod, wanted)
	}
	// an empty timezone is the one of the device
	name := wanted[0]
	if name == "" {
		name = "Asia/Tokyo"
	}
	location, err := time.LoadLocation(name)
	if err != nil {
		t.Fatal(err)
	}
	now := time.Now()
	if now.Format(time.RFC3339) != now.In(location).Format(time.RFC3339) {
		t.Fatalf("the server uses timezone %s, the time is %s, want %s", time.Local, now.Format(time.RFC3339), name)
	}
}
