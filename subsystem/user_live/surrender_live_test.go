package user_live_test

import (
	"elichika/client/request"
	"elichika/enum"
	"elichika/generic"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

// missingLp returns how many LP are left to recover.
func missingLp(player *gametest.Player) int32 {
	player.T.Helper()
	missing := int32(0)
	player.Update(func(session *userdata.Session) {
		if left := session.UserStatus.LivePointFullAt - session.Time.Unix(); left > 0 {
			interval := int64(session.Gamedata.ConstantInt[enum.ConstantIntLivePointRecoverlyAt])
			missing = int32((left + interval - 1) / interval)
		}
	})
	return missing
}

func TestQuittingALiveTakesLpOnlyWhenLpIsUsed(t *testing.T) {
	server := gametest.NewServer(t)
	for i, mode := range []struct {
		name string
		cost int32
	}{{"free", 0}, {"comfortable", 0}, {"original", 5}} {
		gametest.UseResourceConfig(t, mode.name)
		player := server.NewPlayer(1001+int32(i), "en")
		if missing := missingLp(player); missing != 0 {
			t.Fatalf("%s: a new player misses %d LP", mode.name, missing)
		}
		startLive(player, request.StartLiveRequest{LiveDifficultyId: 10001101}) // costs 10 LP
		result := struct {
			LpDiff generic.Nullable[int32] `json:"lp_diff"`
		}{}
		player.Call("/live/surrender", nil, &result)
		if missing := missingLp(player); missing != mode.cost {
			t.Fatalf("%s: quitting took %d LP instead of %d", mode.name, missing, mode.cost)
		}
		if !result.LpDiff.HasValue || result.LpDiff.Value != mode.cost {
			t.Fatalf("%s: the player is told %v instead of %d LP", mode.name, result.LpDiff, mode.cost)
		}
	}
}
