package config

import (
	"os"
	"path/filepath"
	"testing"
	"time"
)

func TestTimeZoneSetting(t *testing.T) {
	previous := time.Local
	t.Cleanup(func() { time.Local = previous })
	device := time.FixedZone("device", 9*60*60)
	previousStart := startLocation
	startLocation = device
	t.Cleanup(func() { startLocation = previousStart })
	t.Setenv("PREFIX", "")

	// the settings are loaded again when the server is restarted inside the game
	for _, test := range []struct{ setting, want string }{
		{"", "device"},
		{"Asia/Tokyo", "Asia/Tokyo"},
		{"", "device"},
		{"America/New_York", "America/New_York"},
		{"Local", "device"},
		{"UTC", "UTC"},
	} {
		if err := setTimeZone(test.setting); err != nil {
			t.Fatal(err)
		}
		if time.Local.String() != test.want {
			t.Fatalf("setting %q uses %s, want %s", test.setting, time.Local, test.want)
		}
	}
	if err := setTimeZone("Asia/Soul"); err == nil || time.Local.String() != "UTC" {
		t.Fatalf("an unknown timezone returned %v and changed the timezone to %s", err, time.Local)
	}
}

func TestDeviceTimeZoneOnAndroid(t *testing.T) {
	previousStart, previousPath := startLocation, androidGetpropPath
	startLocation = time.UTC
	t.Cleanup(func() { startLocation, androidGetpropPath = previousStart, previousPath })
	t.Setenv("PREFIX", "/data/data/com.termux/files/usr")
	for _, test := range []struct{ name, variable, script, want string }{
		{"property", "", `[ "$1" = persist.sys.timezone ] && echo Asia/Seoul`, "Asia/Seoul"},
		{"variable", "America/New_York", "echo Asia/Seoul", "America/New_York"},
		{"variable with a colon", ":America/New_York", "echo Asia/Seoul", "America/New_York"},
		{"no property", "", "echo", "UTC"},
		{"unknown property", "", "echo Asia/Soul", "UTC"},
		{"failure", "", "echo Asia/Seoul; exit 1", "UTC"},
		{"hangs", "", "sleep 60", "UTC"},
		{"no program", "", "", "UTC"},
	} {
		t.Run(test.name, func(t *testing.T) {
			t.Setenv("TZ", test.variable)
			androidGetpropPath = filepath.Join(t.TempDir(), "getprop")
			if test.script != "" {
				if err := os.WriteFile(androidGetpropPath, []byte("#!/bin/sh\n"+test.script+"\n"), 0700); err != nil {
					t.Fatal(err)
				}
			}
			start := time.Now()
			if location := deviceLocation(); location.String() != test.want {
				t.Errorf("the timezone of the device is %s, want %s", location, test.want)
			}
			if time.Since(start) > 20*time.Second {
				t.Error("the start of the server was blocked")
			}
		})
	}
}
