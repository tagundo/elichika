package live

import (
	"elichika/client"
	"elichika/config"
	"elichika/gamedata"
	"elichika/userdata"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"os"
	"path/filepath"
	"strings"
	"testing"

	"github.com/gin-gonic/gin"
)

func TestChartlessMVNeverStartsOrSkipsRhythmGameplay(t *testing.T) {
	oldRoot := config.RootPath
	config.RootPath = t.TempDir()
	t.Cleanup(func() { config.RootPath = oldRoot })
	stages := filepath.Join(config.RootPath, "assets", "stages")
	if err := os.MkdirAll(stages, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(stages, "507.json"), []byte(`{"live_difficulty_id":507}`), 0o600); err != nil {
		t.Fatal(err)
	}

	status := client.UserStatus{LastLiveDifficultyId: 507, LatestLiveDeckId: 2, LivePointFullAt: 60, Rank: 15}
	session := &userdata.Session{
		UserStatus: &status,
		Gamedata: &gamedata.Gamedata{LiveDifficulty: map[int32]*gamedata.LiveDifficulty{
			507: {}, 90000: {},
		}},
	}
	for _, tc := range []struct {
		name string
		body json.RawMessage
		call func(*gin.Context)
	}{
		{"start", json.RawMessage(`{"live_difficulty_id":90000,"deck_id":7}`), start},
		{"skip", json.RawMessage(`{"live_difficulty_master_id":90000,"deck_id":7}`), skip},
	} {
		t.Run(tc.name, func(t *testing.T) {
			recorder := httptest.NewRecorder()
			ctx, _ := gin.CreateTestContext(recorder)
			ctx.Set("session", session)
			ctx.Set("reqBody", &tc.body)
			tc.call(ctx)
			if recorder.Code != http.StatusBadRequest || !strings.Contains(recorder.Body.String(), "No rhythm chart") {
				t.Fatalf("unexpected response %d: %s", recorder.Code, recorder.Body.String())
			}
			if status.LastLiveDifficultyId != 507 || status.LatestLiveDeckId != 2 || status.LivePointFullAt != 60 || status.Rank != 15 {
				t.Fatalf("missing chart changed the session: %+v", status)
			}
		})
	}
	if ctx, _ := gin.CreateTestContext(httptest.NewRecorder()); !requireRhythmChart(ctx, session, 507) {
		t.Fatal("an installed difficulty must still reach the original gameplay path")
	}
}

// MV-only songs list chartless Beginner and Intermediate aliases of their Advanced chart
// (clientdb/upgrades/mv_difficulty_aliases.go). They exist only for the music select.
func TestMVOnlyDifficultyAliasesNeverStartOrSkipRhythmGameplay(t *testing.T) {
	oldRoot := config.RootPath
	config.RootPath = t.TempDir()
	t.Cleanup(func() { config.RootPath = oldRoot })
	stages := filepath.Join(config.RootPath, "assets", "stages")
	if err := os.MkdirAll(stages, 0o700); err != nil {
		t.Fatal(err)
	}
	if err := os.WriteFile(filepath.Join(stages, "93002301.json"), []byte(`{"live_difficulty_id":93002301}`), 0o600); err != nil {
		t.Fatal(err)
	}

	status := client.UserStatus{LastLiveDifficultyId: 10001101, LatestLiveDeckId: 2}
	session := &userdata.Session{
		UserStatus: &status,
		Gamedata: &gamedata.Gamedata{LiveDifficulty: map[int32]*gamedata.LiveDifficulty{
			93002101: {LiveDifficultyId: 93002101, LiveDifficultyType: 10},
			93002201: {LiveDifficultyId: 93002201, LiveDifficultyType: 20},
			93002301: {LiveDifficultyId: 93002301, LiveDifficultyType: 30},
		}},
	}
	for _, alias := range []string{"93002101", "93002201"} {
		for _, tc := range []struct {
			name string
			body json.RawMessage
			call func(*gin.Context)
		}{
			{"start", json.RawMessage(`{"live_difficulty_id":` + alias + `,"deck_id":7}`), start},
			{"skip", json.RawMessage(`{"live_difficulty_master_id":` + alias + `,"deck_id":7}`), skip},
		} {
			t.Run(tc.name+"-"+alias, func(t *testing.T) {
				recorder := httptest.NewRecorder()
				ctx, _ := gin.CreateTestContext(recorder)
				ctx.Set("session", session)
				ctx.Set("reqBody", &tc.body)
				tc.call(ctx)
				if recorder.Code != http.StatusBadRequest || !strings.Contains(recorder.Body.String(), "No rhythm chart") {
					t.Fatalf("unexpected response %d: %s", recorder.Code, recorder.Body.String())
				}
				if status.LastLiveDifficultyId != 10001101 || status.LatestLiveDeckId != 2 {
					t.Fatalf("an alias changed the session: %+v", status)
				}
			})
		}
	}
	if ctx, _ := gin.CreateTestContext(httptest.NewRecorder()); !requireRhythmChart(ctx, session, 93002301) {
		t.Fatal("the Advanced chart must still reach the original gameplay path")
	}
}
