package userdata_test

import (
	"elichika/client"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/userdata"
	"testing"
	"time"
)

// GL and JP share the account, but an added song can be in one of them only, or be removed again.
func TestNormalizeLiveChartsForgetsOnlyMissingSongs(t *testing.T) {
	const added, stock int32 = 93220301, 10002301
	engine, game, ctx := homeSuitFixture(t)
	if _, err := engine.Exec("UPDATE u_status SET last_live_difficulty_id=?, max_score_live_difficulty_master_id=?, "+
		"max_combo_live_difficulty_master_id=?", added, "93220301", "10002301"); err != nil {
		t.Fatal(err)
	}
	profile := client.UserSetProfile{VoltageLiveDifficultyId: stock, CommboLiveDifficultyId: added}
	deck := client.UserLiveMvDeck{LiveMasterId: added / 1000}
	if _, err := engine.Table("u_set_profile").Insert(generic.UserIdWrapper[client.UserSetProfile]{UserId: homeSuitUserID, Object: &profile}); err != nil {
		t.Fatal(err)
	}
	if _, err := engine.Table("u_live_mv_deck_custom").Insert(generic.UserIdWrapper[client.UserLiveMvDeck]{UserId: homeSuitUserID, Object: &deck}); err != nil {
		t.Fatal(err)
	}
	login := func(charts ...int32) client.UserModel {
		game.LiveDifficulty = map[int32]*gamedata.LiveDifficulty{}
		for _, id := range charts {
			game.LiveDifficulty[id] = &gamedata.LiveDifficulty{LiveDifficultyId: id}
		}
		db := engine.NewSession()
		defer db.Close()
		if err := db.Begin(); err != nil {
			t.Fatal(err)
		}
		session := userdata.GetSessionWithSharedDb(ctx, homeSuitUserID, &userdata.Session{Db: db, Time: time.Now()})
		model := session.Login().UserModel
		session.NormalizeLiveCharts()
		session.Finalize()
		if err := db.Commit(); err != nil {
			t.Fatal(err)
		}
		return *model
	}
	type charts struct {
		last          int32
		score, combo  generic.Nullable[int32]
		voltage, best int32
	}
	seen := func(model client.UserModel) charts {
		if !model.UserLiveMvDeckCustomById.Has(added / 1000) {
			t.Fatal("a formation of the song is gone")
		}
		shown := model.UserSetProfileById.GetOnly(0)
		return charts{model.UserStatus.LastLiveDifficultyId, model.UserStatus.MaxScoreLiveDifficultyMasterId,
			model.UserStatus.MaxComboLiveDifficultyMasterId, shown.VoltageLiveDifficultyId, shown.CommboLiveDifficultyId}
	}
	none, combo := generic.Nullable[int32]{}, generic.NewNullable(stock)

	if got, want := seen(login(stock, added)), (charts{added, generic.NewNullable(added), combo, stock, added}); got != want {
		t.Fatalf("the login changed charts the region has: %+v", got)
	}
	missing := charts{userdata.DefaultLastLiveDifficultyId, none, combo, stock, 0}
	if got := seen(login(stock)); got != missing {
		t.Fatalf("the login names a chart the region does not have: %+v", got)
	}
	// The status is saved, the showcase is not: the other region still shows its song.
	if got, want := seen(login(stock, added, userdata.DefaultLastLiveDifficultyId)),
		(charts{userdata.DefaultLastLiveDifficultyId, none, combo, stock, added}); got != want {
		t.Fatalf("after a login without the song: %+v", got)
	}
}
