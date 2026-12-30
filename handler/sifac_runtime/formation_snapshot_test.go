package sifac_runtime

import (
	"context"
	"elichika/db"
	"errors"
	"os"
	"path/filepath"
	"testing"
	"xorm.io/xorm"
)

// The ordinary game server reads the master through DatabaseSync at startup.
// A second connection can still SELECT while that snapshot blocks COMMIT.
func TestFormationStartupSnapshot(t *testing.T) {
	root := os.Getenv("FORMATION_FIXTURES")
	if root == "" {
		t.Skip("needs GL and JP master fixtures")
	}
	for _, reg := range []string{"gl", "jp"} {
		t.Run(reg, func(t *testing.T) {
			raw, err := os.ReadFile(filepath.Join(root, "db-"+reg+".sqlite"))
			if err != nil {
				t.Fatal(err)
			}
			path := filepath.Join(t.TempDir(), "masterdata.db")
			if err = os.WriteFile(path, raw, 0600); err != nil {
				t.Fatal(err)
			}
			master, err := db.NewDatabase(path)
			if err != nil {
				t.Fatal(err)
			}
			defer master.Close()
			read := func(want int) {
				var stage int
				master.Do(func(s *xorm.Session) {
					_, err = s.SQL("SELECT live_stage_master_id-1900000000 FROM m_live_3d_asset WHERE id=9351002").Get(&stage)
				})
				if err != nil || stage != want {
					t.Fatalf("master stage=%d want=%d err=%v", stage, want, err)
				}
			}
			ctx := context.Background()
			read(11)
			a, err := change(ctx, path, selection{Live: 93510})
			if err != nil || a.Stages != [3]int{11, 11, 11} {
				t.Fatal(a, err)
			}
			edit := selection{93510, 1000702, 19, 11}
			_, err = change(ctx, path, edit)
			var se interface{ Code() int }
			if !errors.As(err, &se) || se.Code() != 5 {
				t.Fatalf("expected SQLITE_BUSY, got %v", err)
			}
			t.Log("before release: MV 93510 read succeeded, save blocked by SQLite 5")
			if err = master.ReleaseMasterSnapshot(); err != nil {
				t.Fatal(err)
			}
			read(11)
			a, err = change(ctx, path, edit)
			if err != nil || a.Stages != [3]int{19, 11, 11} {
				t.Fatal(a, err)
			}
			read(19)
			a, err = change(ctx, path, selection{93510, 1000801, 7, 11})
			if err != nil || a.Stages != [3]int{19, 7, 11} {
				t.Fatal(a, err)
			}
			a, err = change(ctx, path, selection{93510, 1000601, 5, 11})
			if err != nil || a.Stages != [3]int{19, 7, 5} {
				t.Fatal(a, err)
			}
			t.Log("after release: saved all slots and read committed hall using original session")
		})
	}
}
