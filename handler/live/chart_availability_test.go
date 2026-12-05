package live

import (
	"elichika/client"
	"elichika/config"
	"elichika/gamedata"
	"elichika/userdata"
	"encoding/json"
	"fmt"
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
			507: {}, 93000101: {}, 93000201: {},
		}},
	}
	for _, tc := range []struct {
		name       string
		difficulty string
		call       func(*gin.Context)
	}{
		{"start", "live_difficulty_id", start},
		{"skip", "live_difficulty_master_id", skip},
	} {
		for _, id := range []int32{93000101, 93000201} {
			t.Run(fmt.Sprintf("%s/%d", tc.name, id), func(t *testing.T) {
				recorder := httptest.NewRecorder()
				ctx, _ := gin.CreateTestContext(recorder)
				ctx.Set("session", session)
				body := json.RawMessage(fmt.Sprintf(`{"%s":%d,"deck_id":7}`, tc.difficulty, id))
				ctx.Set("reqBody", &body)
				tc.call(ctx)
				if recorder.Code != http.StatusBadRequest || !strings.Contains(recorder.Body.String(), "No rhythm chart") {
					t.Fatalf("unexpected response %d: %s", recorder.Code, recorder.Body.String())
				}
				if status.LastLiveDifficultyId != 507 || status.LatestLiveDeckId != 2 || status.LivePointFullAt != 60 || status.Rank != 15 {
					t.Fatalf("missing chart changed the session: %+v", status)
				}
			})
		}
	}
	if ctx, _ := gin.CreateTestContext(httptest.NewRecorder()); !requireRhythmChart(ctx, session, 507) {
		t.Fatal("an installed difficulty must still reach the original gameplay path")
	}
}
