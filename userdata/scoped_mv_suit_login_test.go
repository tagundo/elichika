package userdata_test

import (
	"elichika/client"
	"elichika/generic"
	"elichika/userdata"
	"reflect"
	"testing"
	"time"

	"xorm.io/xorm"
)

func TestLoginGrantsScopedMvSuitToExistingAccount(t *testing.T) {
	engine, game, ctx := homeSuitFixture(t)
	const clone int32 = 1000930001
	game.ScopedMvSuitIDs = []int32{clone}
	chosen := client.UserLiveMvDeck{LiveMasterId: 93000,
		MemberMasterId1: generic.NewNullable(int32(1)), SuitMasterId1: generic.NewNullable(int32(100))}
	for _, table := range []string{"u_live_mv_deck", "u_live_mv_deck_custom"} {
		if _, err := engine.Table(table).Insert(generic.UserIdWrapper[client.UserLiveMvDeck]{UserId: homeSuitUserID, Object: &chosen}); err != nil {
			t.Fatal(err)
		}
	}
	openLogin := func() (*userdata.Session, *xorm.Session) {
		db := engine.NewSession()
		t.Cleanup(func() { db.Close() })
		if err := db.Begin(); err != nil {
			t.Fatal(err)
		}
		// Use a test-owned transaction so starting a login does not access
		// the unrelated server scheduling database in embedded test mode.
		parent := &userdata.Session{Db: db, Time: time.Now()}
		return userdata.GetSessionWithSharedDb(ctx, homeSuitUserID, parent), db
	}
	session, db := openLogin()
	before := homeSuitSnapshotInSession(t, session.Db)
	response := session.Login()
	suit, exists := response.UserModel.UserSuitBySuitId.Get(clone)
	if !exists || suit == nil || suit.SuitMasterId != clone || suit.IsNew {
		t.Fatal("a previously created account did not receive the scoped costume at login")
	}
	session.Finalize()
	if err := db.Commit(); err != nil {
		t.Fatal(err)
	}
	db.Close()

	second, _ := openLogin()
	second.Login()
	after := homeSuitSnapshotInSession(t, second.Db)
	if len(after["u_suit"]) != len(before["u_suit"])+1 {
		t.Fatal("the scoped grant was not persisted exactly once")
	}
	for _, table := range []string{"u_member", "u_live_deck", "u_live_mv_deck", "u_live_mv_deck_custom"} {
		if !reflect.DeepEqual(before[table], after[table]) {
			t.Fatalf("the scoped grant changed manual choices in %s", table)
		}
	}
}
