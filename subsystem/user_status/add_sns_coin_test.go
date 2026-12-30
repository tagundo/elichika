package user_status_test

import (
	"elichika/client"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const tenCardDraw = int32(22306152) // costs 500 gems

func TestGemCostTakesPaidGemsAfterTheFreeOnes(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	for _, test := range []struct {
		name          string
		before, after [3]int32 // free, apple, google
	}{
		{"enough free gems", [3]int32{600, 300, 400}, [3]int32{100, 300, 400}},
		{"free and paid gems", [3]int32{10, 1000, 400}, [3]int32{0, 510, 400}},
		{"both kinds of paid gems", [3]int32{10, 300, 400}, [3]int32{0, 0, 210}},
		{"not enough gems", [3]int32{10, 20, 30}, [3]int32{0, 0, 0}},
	} {
		player.Update(func(session *userdata.Session) {
			session.UserStatus.FreeSnsCoin, session.UserStatus.AppleSnsCoin, session.UserStatus.GoogleSnsCoin =
				test.before[0], test.before[1], test.before[2]
		})
		player.Call("/gacha/draw", map[string]any{"gacha_draw_master_id": tenCardDraw}, nil)
		status := client.UserStatus{}
		if _, err := server.Engine.Table("u_status").Where("user_id = 1001").Get(&status); err != nil {
			t.Fatal(err)
		}
		if gems := [3]int32{status.FreeSnsCoin, status.AppleSnsCoin, status.GoogleSnsCoin}; gems != test.after {
			t.Errorf("%s: %v gems after the draw instead of %v", test.name, gems, test.after)
		}
	}
}
