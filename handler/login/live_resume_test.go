package login

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/subsystem/user_live"
	"elichika/userdata"
	"elichika/userdata/database"
	"testing"

	"xorm.io/xorm"
)

// A song can be in the masterdata of one region only, and be removed while a player has not finished a
// live of it. The login answered HTTP 500 then, every time.
func TestAnUnfinishedLiveOfAMissingSongDoesNotStopTheLogin(t *testing.T) {
	engine, err := xorm.NewEngine("sqlite", t.TempDir()+"/userdata.db")
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	engine.SetMaxOpenConns(1)
	database.InitTables(engine)
	db := engine.NewSession()
	defer db.Close()
	const added, tower int32 = 93220301, 30001301
	game := func(ids ...int32) *gamedata.Gamedata {
		result := &gamedata.Gamedata{LiveDifficulty: map[int32]*gamedata.LiveDifficulty{
			tower: {UnlockPattern: enum.LiveUnlockPatternTowerOnly}}}
		for _, id := range ids {
			result.LiveDifficulty[id] = &gamedata.LiveDifficulty{ConsumedLP: 15}
		}
		return result
	}
	session := &userdata.Session{UserId: 5, Db: db, Gamedata: game(added)}
	user_live.SaveUserLive(session, client.Live{LiveId: 7}, request.StartLiveRequest{LiveDifficultyId: added, DeckId: 3})
	resume := generic.NewNullable(client.LiveResume{LiveDifficultyId: added, DeckId: 3, ConsumedLp: 15})
	none := generic.Nullable[client.LiveResume]{}

	if got := liveResume(session); got != resume {
		t.Fatalf("an unfinished live is not offered: %+v", got)
	}
	session.Gamedata = game()
	if got := liveResume(session); got != none {
		t.Fatalf("a live of a missing song is offered: %+v", got)
	}
	session.Gamedata = game(added) // The other region still has the song.
	if got := liveResume(session); got != resume {
		t.Fatalf("the login of one region took the live from the other: %+v", got)
	}

	user_live.SaveUserLive(session, client.Live{LiveId: 8}, request.StartLiveRequest{LiveDifficultyId: tower})
	if got := liveResume(session); got != none {
		t.Fatalf("a live of an event is offered: %+v", got)
	}
	if exist, _, _ := user_live.LoadUserLive(session); exist {
		t.Fatal("a live of an event stays")
	}
}
