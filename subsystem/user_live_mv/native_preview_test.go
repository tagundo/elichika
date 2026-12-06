package user_live_mv

import (
	"elichika/client"
	"elichika/generic"
	"elichika/nativepreview"
	"encoding/json"
	"testing"
)

func TestPreviewLoginModelKeepsAccountState(t *testing.T) {
	const live, member, existing = int32(93), int32(209), int32(500)
	base := &client.UserModel{}
	base.UserMemberByMemberId.Set(member, client.UserMember{MemberMasterId: member, ViewStatus: 1, SuitMasterId: existing})
	base.UserSuitBySuitId.Set(existing, client.UserSuit{SuitMasterId: existing})
	base.UserLiveMvDeckById.Set(live, client.UserLiveMvDeck{LiveMasterId: live, SuitMasterId1: generic.NewNullable(existing)})
	base.UserLiveMvDeckCustomById.Set(live+1, client.UserLiveMvDeck{LiveMasterId: live + 1, SuitMasterId1: generic.NewNullable(existing)})
	before, err := json.Marshal(base)
	if err != nil {
		t.Fatal(err)
	}
	lineup := &nativepreview.Lineup{LiveID: live, DeckType: 2, Members: []nativepreview.LineupMember{
		{Position: 1, MemberID: member, SuitID: 600, ViewStatus: 2},
		{Position: 12, MemberID: member, SuitID: 601, ViewStatus: 2},
	}}
	model, err := previewLoginModel(base, lineup)
	if err != nil {
		t.Fatal(err)
	}
	deck := model.UserLiveMvDeckCustomById.GetOnly(live)
	if deck.SuitMasterId1 != generic.NewNullable(int32(600)) || deck.SuitMasterId12 != generic.NewNullable(int32(601)) ||
		deck.MemberMasterId1 != generic.NewNullable(member) || deck.MemberMasterId12 != generic.NewNullable(member) ||
		!model.UserLiveMvDeckCustomById.Has(live+1) || model.UserLiveMvDeckById.GetOnly(live).SuitMasterId1.Value != existing {
		t.Fatalf("preview altered another slot, song or deck: %+v", deck)
	}
	if row := model.UserMemberByMemberId.GetOnly(member); row.ViewStatus != 2 || row.SuitMasterId != existing ||
		!model.UserSuitBySuitId.Has(600) || !model.UserSuitBySuitId.Has(601) {
		t.Fatalf("unexpected preview member or ownership: %+v", row)
	}
	after, err := json.Marshal(base)
	if err != nil || string(after) != string(before) {
		t.Fatal("preview login mutated the persistent account model")
	}
	lineup.DeckType = 1
	lineup.Members = lineup.Members[:1]
	model, err = previewLoginModel(base, lineup)
	if err != nil || model.UserLiveMvDeckById.GetOnly(live).SuitMasterId1 != generic.NewNullable(int32(600)) ||
		model.UserLiveMvDeckCustomById.Has(live) {
		t.Fatalf("Original preview did not apply only its own deck: %v", err)
	}
}
