package user_account

import (
	"elichika/gamedata"
	"testing"
)

func TestInitialCardIdForMemberWithCustomSuit(t *testing.T) {
	m1 := int32(1)
	m2 := int32(2)
	gd := &gamedata.Gamedata{
		Member: map[int32]*gamedata.Member{
			1: {
				Id:         1,
				MemberInit: gamedata.MemberInit{SuitMasterId: 300807}, // non-card suit ID
			},
			2: {
				Id:         2,
				MemberInit: gamedata.MemberInit{SuitMasterId: 100021001}, // matches starter R card
			},
		},
		Card: map[int32]*gamedata.Card{
			100011001: {Id: 100011001, Member: &gamedata.Member{Id: m1}},
			100021001: {Id: 100021001, Member: &gamedata.Member{Id: m2}},
		},
	}

	if got := initialCardIdForMember(gd, 1); got != 100011001 {
		t.Fatalf("expected starter card 100011001 for member 1 with custom suit, got %d", got)
	}
	if got := initialCardIdForMember(gd, 2); got != 100021001 {
		t.Fatalf("expected 100021001 for member 2, got %d", got)
	}
}
