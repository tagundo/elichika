package userdata_test

import (
	"elichika/enum"
	"elichika/gamedata"
	"elichika/userdata"
	"testing"
	"time"
)

func TestLoginGrantsDefaultUnlocksWithoutPersisting(t *testing.T) {
	engine, game, ctx := homeSuitFixture(t)
	memberID := int32(1)
	game.Suit[300] = &gamedata.Suit{Id: 300, MemberMId: &memberID}
	game.CustomBackground = map[int32]*gamedata.CustomBackground{
		3999: {Id: 3999},
	}
	game.Emblem = map[int32]*gamedata.Emblem{
		10500521: {Id: 10500521},
	}
	game.ReferenceBook = map[int32]*gamedata.ReferenceBook{
		1001: {Id: 1001},
		1014: {Id: 1014},
	}

	db := engine.NewSession()
	defer db.Close()
	if err := db.Begin(); err != nil {
		t.Fatal(err)
	}
	parent := &userdata.Session{Db: db, Time: time.Now()}
	session := userdata.GetSessionWithSharedDb(ctx, homeSuitUserID, parent)
	resp := session.Login()

	if _, ok := resp.UserModel.UserSuitBySuitId.Get(300); !ok {
		t.Fatal("expected default suit 300 to be unlocked at login")
	}
	if _, ok := resp.UserModel.UserCustomBackgroundById.Get(3999); !ok {
		t.Fatal("expected default custom background 3999 to be unlocked at login")
	}
	if _, ok := resp.UserModel.UserEmblemByEmblemId.Get(10500521); !ok {
		t.Fatal("expected default emblem 10500521 to be unlocked at login")
	}
	if _, ok := resp.UserModel.UserReferenceBookById.Get(1001); !ok {
		t.Fatal("expected reference book 1001 to be unlocked at login")
	}
	if _, ok := resp.UserModel.UserReferenceBookById.Get(1014); !ok {
		t.Fatal("expected reference book 1014 to be unlocked at login")
	}
	for sceneType := enum.UnlockSceneTypeLesson; sceneType <= enum.UnlockSceneTypeMemberGuild; sceneType++ {
		scene, ok := resp.UserModel.UserUnlockScenesByEnum.Get(sceneType)
		if !ok || scene.Status != enum.UnlockSceneStatusOpened {
			t.Fatalf("expected unlock scene %d to be opened at login", sceneType)
		}
	}

	session.Finalize()
	if err := db.Commit(); err != nil {
		t.Fatal(err)
	}

	for _, table := range []string{"u_emblem", "u_reference_book", "u_unlock_scenes"} {
		cnt, err := engine.Table(table).Where("user_id = ?", homeSuitUserID).Count()
		if err != nil {
			t.Fatal(err)
		}
		if cnt != 0 {
			t.Fatalf("expected 0 persisted rows in %s for default unlocks, got %d", table, cnt)
		}
	}
	if cnt, err := engine.Table("u_custom_background").Where("user_id = ? AND custom_background_master_id = ?", homeSuitUserID, 3999).Count(); err != nil {
		t.Fatal(err)
	} else if cnt != 0 {
		t.Fatalf("expected 0 persisted rows in u_custom_background for default background 3999, got %d", cnt)
	}
	if cnt, err := engine.Table("u_suit").Where("user_id = ? AND suit_master_id = ?", homeSuitUserID, 300).Count(); err != nil {
		t.Fatal(err)
	} else if cnt != 0 {
		t.Fatalf("expected 0 persisted rows in u_suit for default suit 300, got %d", cnt)
	}

	// Verify PopulateUserModelField also includes default emblems outside login.
	checkSession := userdata.GetSession(ctx, homeSuitUserID)
	defer checkSession.Close()
	checkSession.PopulateUserModelField("UserEmblemByEmblemId")
	if _, ok := checkSession.UserModel.UserEmblemByEmblemId.Get(10500521); !ok {
		t.Fatal("expected PopulateUserModelField(UserEmblemByEmblemId) to include default emblem")
	}
}
