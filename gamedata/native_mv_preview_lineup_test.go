package gamedata

import (
	"elichika/nativepreview"
	"testing"

	"xorm.io/xorm"
)

func TestValidatePreviewLineupUsesLiveAndSelectedCatalog(t *testing.T) {
	engine, err := xorm.NewEngine("sqlite", t.TempDir()+"/masterdata.db")
	if err != nil {
		t.Fatal(err)
	}
	defer engine.Close()
	_, err = engine.Exec(`
		CREATE TABLE m_live_mv (live_id INTEGER);
		CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER, member_master_id INTEGER);
		CREATE TABLE m_live_override_member_mapping (mapping_id INTEGER, position INTEGER, member_master_id INTEGER, member_non_playable_master_id INTEGER);
		CREATE TABLE m_suit_view (suit_master_id INTEGER, view_status INTEGER, model_asset_path TEXT);
		INSERT INTO m_live_mv VALUES (1);
		INSERT INTO m_live_member_mapping VALUES (1,1,9), (1,3,209);
		INSERT INTO m_live_override_member_mapping VALUES (1,1,209,NULL), (1,2,NULL,991), (1,4,NULL,NULL);
		INSERT INTO m_suit_view VALUES (202,2,'model-alt');`)
	if err != nil {
		t.Fatal(err)
	}
	db := engine.NewSession()
	defer db.Close()
	nico, rina := int32(9), int32(209)
	game := &Gamedata{
		Member: map[int32]*Member{nico: {Id: nico}, rina: {Id: rina}},
		Suit: map[int32]*Suit{
			101: {MemberMId: &nico}, 202: {MemberMId: &rina}, 1_000_000_021: {MemberMId: &nico},
		},
		ScopedMvSuitIDs: []int32{1_000_000_021},
	}
	first := nativepreview.LineupMember{Position: 1, MemberID: nico, SuitID: 101, ViewStatus: 1}
	last := nativepreview.LineupMember{Position: 3, MemberID: rina, SuitID: 202, ViewStatus: 2}
	for _, tc := range []struct {
		name       string
		live, deck int32
		members    []nativepreview.LineupMember
		valid      bool
	}{
		{"Original retains NPC default", 1, 1, []nativepreview.LineupMember{first, last}, true},
		{"Customize retains NPC default", 1, 2, []nativepreview.LineupMember{first, last}, true},
		{"Customize replaces members by position", 1, 2, []nativepreview.LineupMember{{Position: 1, MemberID: rina, SuitID: 202, ViewStatus: 2}, {Position: 3, MemberID: nico, SuitID: 101, ViewStatus: 1}}, true},
		{"Original lineup is fixed", 1, 1, []nativepreview.LineupMember{{Position: 1, MemberID: rina, SuitID: 202, ViewStatus: 2}, last}, false},
		{"wrong owner", 1, 1, []nativepreview.LineupMember{{Position: 1, MemberID: nico, SuitID: 202, ViewStatus: 1}, last}, false},
		{"another song's scoped outfit", 1, 1, []nativepreview.LineupMember{{Position: 1, MemberID: nico, SuitID: 1_000_000_021, ViewStatus: 1}, last}, false},
		{"unavailable face variant", 1, 1, []nativepreview.LineupMember{{Position: 1, MemberID: nico, SuitID: 101, ViewStatus: 2}, last}, false},
		{"incomplete playable lineup", 1, 2, []nativepreview.LineupMember{first}, false},
		{"invalid live", 2, 1, []nativepreview.LineupMember{first, last}, false},
	} {
		t.Run(tc.name, func(t *testing.T) {
			err := validatePreviewLineup(db, game, 1, &nativepreview.Lineup{LiveID: tc.live, DeckType: tc.deck, Members: tc.members})
			if (err == nil) != tc.valid {
				t.Fatalf("validation error = %v, valid = %t", err, tc.valid)
			}
		})
	}
}
