package sifac_runtime

import (
	"context"
	"elichika/config"
	"elichika/router"
	"encoding/json"
	"errors"
	"io"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestFormationSave(t *testing.T) {
	for _, regionName := range []string{"gl", "jp"} {
		t.Run(regionName, func(t *testing.T) {
			file := filepath.Join(t.TempDir(), "masterdata.db")
			ctx := context.Background()
			if root := os.Getenv("FORMATION_FIXTURES"); root != "" {
				data, err := os.ReadFile(filepath.Join(root, "db-"+regionName+".sqlite"))
				if err != nil {
					t.Fatal(err)
				}
				if err = os.WriteFile(file, data, 0600); err != nil {
					t.Fatal(err)
				}
			} else {
				db, err := openMaster(file, "rwc")
				if err != nil {
					t.Fatal(err)
				}
				_, err = db.Exec(`
CREATE TABLE _elichika_sifac_song(live_id INTEGER);
INSERT INTO _elichika_sifac_song VALUES(93500);
CREATE TABLE _elichika_sifac_bank(id TEXT);
INSERT INTO _elichika_sifac_bank VALUES(printf('%064d',0));
CREATE TABLE m_live_stage(id INTEGER,stage_model_asset_path TEXT);
INSERT INTO m_live_stage VALUES(1900000011,'sfbody_st011_1'),(1900000019,'sfbody_st019_1');
CREATE TABLE m_live_3d_asset(id INTEGER,live_stage_master_id INTEGER);
INSERT INTO m_live_3d_asset VALUES(9350001,1900000011),(9350002,1900000011),(9350003,1900000011);
CREATE TABLE m_live_mv(live_id INTEGER,position INTEGER,live_stage_master_id INTEGER,live_3d_asset_master_id INTEGER);
INSERT INTO m_live_mv VALUES(93500,2,1000801,9350001),(93500,1,1000702,9350002),(93500,3,1000601,9350003);`)
				db.Close()
				if err != nil {
					t.Fatal(err)
				}
			}
			read := func(want [3]int) {
				a, err := change(ctx, file, selection{Live: 93500})
				if err != nil || a.Stages != want {
					t.Fatalf("read %v: %v", a, err)
				}
			}
			read([3]int{11, 11, 11})
			req := selection{93500, 1000601, 19, 11}
			for i := 0; i < 2; i++ {
				if a, err := change(ctx, file, req); err != nil || a.Stages != [3]int{11, 11, 19} {
					t.Fatalf("write %v: %v", a, err)
				}
			}
			for _, s := range []selection{{93500, 1000601, 101, 19}, {93500, 1000601, 10, 19}, {93500, 1, 11, 19}, {1, 0, 0, 0}} {
				if _, err := change(ctx, file, s); !errors.Is(err, invalid) {
					t.Fatal(s, err)
				}
			}
			if _, err := change(ctx, file, selection{93500, 1000601, 11, 11}); !errors.Is(err, stale) {
				t.Fatal(err)
			}
			db, err := openMaster(file, "rw")
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()
			var count int
			if err = db.QueryRow("SELECT COUNT(*) FROM _elichika_sifac_stage_choices_v1 WHERE live_id=93500 AND hall=11 AND outdoor=11 AND special=19 AND revision=(SELECT id FROM _elichika_sifac_bank)").Scan(&count); err != nil || count != 1 {
				t.Fatal(count, err)
			}
			if _, err = db.Exec("CREATE TRIGGER rollback_test BEFORE UPDATE ON _elichika_sifac_stage_choices_v1 BEGIN SELECT RAISE(ABORT,'test'); END"); err != nil {
				t.Fatal(err)
			}
			if _, err = change(ctx, file, selection{93500, 1000702, 19, 11}); err == nil {
				t.Fatal("unexpected commit")
			}
			read([3]int{11, 11, 19})
		})
	}
}
func TestFormationGuard(t *testing.T) {
	for _, header := range []string{"RemoteAddr", "Host", "Origin", "X-Forwarded-For", "Forwarded", "Sec-Fetch-Site", "X-Elichika-Formation", "valid"} {
		w := httptest.NewRecorder()
		c, _ := gin.CreateTestContext(w)
		r := httptest.NewRequest("POST", "http://localhost:8080/sifac/runtime/formation", strings.NewReader("{}"))
		r.Header.Set("Content-Type", "application/json")
		r.Header.Set("X-Elichika-Formation", "1")
		r.RemoteAddr = "127.0.0.1:5544"
		want := http.StatusForbidden
		switch header {
		case "RemoteAddr":
			r.RemoteAddr = "192.0.2.1:5544"
		case "Host":
			r.Host = "example.net:8080"
		case "valid":
			want = http.StatusUnprocessableEntity
		default:
			r.Header.Set(header, "external")
		}
		c.Request = r
		region("").formation(c)
		c.Writer.WriteHeaderNow()
		if w.Code != want {
			t.Errorf("%s got %d want %d", header, w.Code, want)
		}
	}
}

// Optional catalog integration. Fixtures contain only the five required tables
// from a rolled-back preflight. Never point the server at an installed game.
func TestFormationHTTP(t *testing.T) {
	root := os.Getenv("FORMATION_FIXTURES")
	if root == "" {
		t.Skip("no regional preflight snapshots supplied")
	}
	oldGL, oldJP := config.GlMasterdataPath, config.JpMasterdataPath
	defer func() { config.GlMasterdataPath, config.JpMasterdataPath = oldGL, oldJP }()
	config.GlMasterdataPath, config.JpMasterdataPath = t.TempDir(), t.TempDir()
	for _, s := range []struct{ r, dir string }{{"gl", config.GlMasterdataPath}, {"jp", config.JpMasterdataPath}} {
		data, err := os.ReadFile(filepath.Join(root, "db-"+s.r+".sqlite"))
		if err != nil {
			t.Fatal(err)
		}
		dest := filepath.Join(s.dir, "masterdata.db")
		if err = os.WriteFile(dest, data, 0600); err != nil {
			t.Fatal(err)
		}
		db, err := openMaster(dest, "rw")
		if err != nil {
			t.Fatal(err)
		}
		rows, err := db.Query("SELECT live_id FROM _elichika_sifac_song")
		if err != nil {
			t.Fatal(err)
		}
		count := 0
		for rows.Next() {
			var live int
			if err = rows.Scan(&live); err != nil {
				t.Fatal(err)
			}
			if _, err = change(context.Background(), dest, selection{Live: live}); err != nil {
				t.Fatal(s.r, live, err)
			}
			count++
		}
		if rows.Err() != nil || count != 65 {
			t.Fatal(rows.Err(), count)
		}
		rows.Close()
		db.Close()
	}
	engine := gin.New()
	router.InProcessRouter(engine, "", "test")
	server := httptest.NewServer(engine)
	defer server.Close()
	send := func(regionPath, body string, want int, stages [3]int) {
		req, err := http.NewRequest("POST", server.URL+"/sifac/runtime"+regionPath+"/formation", strings.NewReader(body))
		if err != nil {
			t.Fatal(err)
		}
		req.Header.Set("Content-Type", "application/json")
		req.Header.Set("X-Elichika-Formation", "1")
		response, err := server.Client().Do(req)
		if err != nil {
			t.Fatal(err)
		}
		defer response.Body.Close()
		raw, err := io.ReadAll(response.Body)
		if err != nil || response.StatusCode != want {
			t.Fatal(regionPath, want, response.StatusCode, string(raw), err)
		}
		if want == 200 || want == 409 {
			var result assignment
			if json.Unmarshal(raw, &result) != nil || result.Live != 93500 || result.Stages != stages {
				t.Fatal(regionPath, string(raw))
			}
		}
	}
	for _, prefix := range []string{"", "/jp"} {
		send(prefix, `{"live":93500}`, 200, [3]int{11, 11, 11})
		send(prefix, `{"live":93500,"slot":1000601,"stage":19,"expected":11}`, 200, [3]int{11, 11, 19})
		send(prefix, `{"live":93500,"slot":1000601,"stage":11,"expected":11}`, 409, [3]int{11, 11, 19})
		send(prefix, `{"live":93500,"slot":1000801,"stage":19,"expected":11}`, 200, [3]int{11, 19, 19})
		send(prefix, `{"live":93500,"slot":1000702,"stage":19,"expected":11}`, 200, [3]int{19, 19, 19})
		send(prefix, `{"live":93500,"extra":false}`, 400, [3]int{})
	}
}
