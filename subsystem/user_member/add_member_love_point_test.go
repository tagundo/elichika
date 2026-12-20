package user_member

import (
	"elichika/client"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/userdata"
	"elichika/userdata/database"
	"testing"
	"time"

	"xorm.io/xorm"
)

func TestAddMemberLovePointCapsAtMasterLoveLevelMax(t *testing.T) {
	engine, err := xorm.NewEngine("sqlite", t.TempDir()+"/userdata.db")
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	engine.SetMaxOpenConns(1)
	database.InitTables(engine)

	db := engine.NewSession()
	defer db.Close()
	if err := db.Begin(); err != nil {
		t.Fatal(err)
	}

	const userID int32 = 123456
	const memberID int32 = 1
	const maxMasterLovePoint int32 = 13181880
	const initLovePointLimit int32 = 185162780

	status := client.UserStatus{Rank: 1}
	if _, err := db.Table("u_status").Insert(generic.UserIdWrapper[client.UserStatus]{UserId: userID, Object: &status}); err != nil {
		t.Fatal(err)
	}
	um := client.UserMember{
		MemberMasterId: memberID,
		LoveLevel:      1,
		LovePoint:      0,
		LovePointLimit: initLovePointLimit,
	}
	if _, err := db.Table("u_member").Insert(generic.UserIdWrapper[client.UserMember]{UserId: userID, Object: &um}); err != nil {
		t.Fatal(err)
	}
	umPanel := client.MemberLovePanel{MemberId: memberID}
	if _, err := db.Table("u_member_love_panel").Insert(generic.UserIdWrapper[client.MemberLovePanel]{UserId: userID, Object: &umPanel}); err != nil {
		t.Fatal(err)
	}

	gd := &gamedata.Gamedata{
		Member: map[int32]*gamedata.Member{
			memberID: {
				Id:                 memberID,
				LoveLevelRewards:   make([][]client.Content, 3),
				LoveLevelRewardIds: make([]int32, 3),
			},
		},
		MemberLoveLevelCount:     2,
		MemberLoveLevelLovePoint: []int32{0, 0, maxMasterLovePoint},
	}

	session := userdata.GetBasicSession(db, time.Now(), userID)
	session.Gamedata = gd
	session.UserModel.UserMemberByMemberId.Set(memberID, um)
	session.MemberLovePanelDiffs[memberID] = umPanel

	added := AddMemberLovePoint(session, memberID, initLovePointLimit)
	if added != maxMasterLovePoint {
		t.Fatalf("expected added love point to cap at %d, got %d", maxMasterLovePoint, added)
	}
	gotMember := GetMember(session, memberID)
	if gotMember.LovePoint != maxMasterLovePoint {
		t.Fatalf("expected member LovePoint=%d, got %d", maxMasterLovePoint, gotMember.LovePoint)
	}

	addedAgain := AddMemberLovePoint(session, memberID, 1000)
	if addedAgain != 0 {
		t.Fatalf("expected 0 love point added when already at cap, got %d", addedAgain)
	}
	if gotMember.LovePoint != maxMasterLovePoint {
		t.Fatalf("expected member LovePoint to stay %d, got %d", maxMasterLovePoint, gotMember.LovePoint)
	}
}
