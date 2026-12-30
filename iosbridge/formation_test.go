//go:build elichika_inprocess

package iosbridge

import (
	"elichika/config"
	"encoding/json"
	"os"
	"path/filepath"
	"testing"
)

func TestFormationLocalBridge(t *testing.T) {
	fixture := os.Getenv("FORMATION_FIXTURES")
	if fixture == "" {
		t.Skip("requires rolled-back SIFAC catalog snapshots")
	}
	prev, gl, jp := service, config.GlMasterdataPath, config.JpMasterdataPath
	defer func() { service, config.GlMasterdataPath, config.JpMasterdataPath = prev, gl, jp }()
	service = &controller{}
	if s := FormationJSON(false, 93510, 0, 0, 0); s != `{"error":"not_ready"}` {
		t.Fatal(s)
	}
	service.state.State = "ready"
	service.operation.Lock()
	if s := FormationJSON(false, 93510, 0, 0, 0); s != `{"error":"busy"}` {
		t.Fatal(s)
	}
	service.operation.Unlock()
	root := filepath.Join(t.TempDir(), "Library", "Application Support", "GL JP #12", "assets", "db")
	config.GlMasterdataPath, config.JpMasterdataPath = filepath.Join(root, "gl"), filepath.Join(root, "jp")
	for _, r := range []string{"gl", "jp"} {
		folder := filepath.Join(root, r)
		if err := os.MkdirAll(folder, 0700); err != nil {
			t.Fatal(err)
		}
		data, err := os.ReadFile(filepath.Join(fixture, "db-"+r+".sqlite"))
		if err != nil {
			t.Fatal(err)
		}
		if err = os.WriteFile(filepath.Join(folder, "masterdata.db"), data, 0600); err != nil {
			t.Fatal(err)
		}
	}
	for _, japanese := range []bool{false, true} {
		check := func(slot, stage, expected int, conflict bool, want [3]int) {
			t.Helper()
			s := FormationJSON(japanese, 93510, slot, stage, expected)
			var v struct {
				Live     int
				Stages   [3]int
				Conflict bool
			}
			if json.Unmarshal([]byte(s), &v) != nil || v.Live != 93510 || v.Stages != want || v.Conflict != conflict {
				t.Fatalf("JP=%v: %s", japanese, s)
			}
		}
		check(0, 0, 0, false, [3]int{11, 11, 11})
		check(1000702, 19, 11, false, [3]int{19, 11, 11})
		check(0, 0, 0, false, [3]int{19, 11, 11})
		check(1000702, 11, 11, true, [3]int{19, 11, 11})
		check(1000801, 7, 11, false, [3]int{19, 7, 11})
		check(1000601, 9, 11, false, [3]int{19, 7, 9})
		check(0, 0, 0, false, [3]int{19, 7, 9})
	}
}
