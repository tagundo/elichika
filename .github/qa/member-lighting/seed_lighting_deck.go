// QA only (member-lighting device check; derived from .github/qa/same-member/seed_custom_mv_deck.go).
// Store one Custom MV deck for the single synthetic account of a disposable host runtime, through
// the server's own user_live_mv.SetLiveMvDeck and session finalizers (the code path /liveMv/saveDeck
// uses). A song-scoped MV costume that the account does not own yet is granted first with the same
// row the server's login writes for every scoped MV costume (userdata grantScopedMvSuits: a UserSuit
// with only SuitMasterId), because the account was made before the pack was installed. Build it from
// the server module directory and run it in that directory before the server starts. It refuses any
// runtime that is not the marked disposable one or that holds more than one account. Never run it on
// real user data.
package main

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/locale"
	"elichika/subsystem/user_live_mv"
	"elichika/subsystem/user_suit"
	"elichika/userdata"

	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"slices"

	"github.com/gin-gonic/gin"
)

type deckSlot struct {
	Position int32 `json:"position"`
	MemberID int32 `json:"memberId"`
	SuitID   int32 `json:"suitId"`
}

type deckRequest struct {
	LiveID int32      `json:"liveId"`
	Slots  []deckSlot `json:"slots"`
}

func main() {
	cwd, err := os.Getwd()
	if err != nil {
		panic(err)
	}
	wanted, err := filepath.Abs(os.Getenv("ELICHIKA_TEST_RUNTIME"))
	if err != nil || os.Getenv("ELICHIKA_TEST_RUNTIME") == "" || wanted != cwd {
		panic("requires the exact disposable ELICHIKA_TEST_RUNTIME working directory")
	}
	var request deckRequest
	if err := json.Unmarshal([]byte(os.Getenv("SAME_MEMBER_DECK")), &request); err != nil {
		panic("SAME_MEMBER_DECK must be one JSON deck")
	}
	if request.LiveID <= 0 || len(request.Slots) == 0 || len(request.Slots) > 12 {
		panic("invalid deck")
	}
	seen := map[int32]bool{}
	for _, slot := range request.Slots {
		if slot.Position < 1 || slot.Position > 12 || slot.MemberID <= 0 || slot.SuitID <= 0 || seen[slot.Position] {
			panic("invalid deck slot")
		}
		seen[slot.Position] = true
	}
	userdata.Init()
	var users []int32
	if err := userdata.Engine.Table("u_status").Cols("user_id").Find(&users); err != nil || len(users) != 1 {
		panic("the disposable runtime must hold exactly one synthetic account")
	}
	local, ok := locale.Locales["en"]
	if !ok {
		panic("missing en locale")
	}
	ctx, _ := gin.CreateTestContext(nil)
	ctx.Set("gamedata", local.Gamedata)
	ctx.Set("dictionary", local.Dictionary)
	ctx.Set("locale", local)
	session := userdata.GetSession(ctx, users[0])
	if session == nil {
		panic("the synthetic account has no session")
	}
	defer session.Close()
	if _, exists := session.Gamedata.Live[request.LiveID]; !exists {
		panic(fmt.Sprintf("live %d is not in the master data", request.LiveID))
	}
	var granted []int32
	var members generic.Dictionary[int32, int32]
	var suits generic.Dictionary[int32, generic.Nullable[int32]]
	var views generic.Dictionary[int32, int32]
	for _, slot := range request.Slots {
		suit, exists := session.Gamedata.Suit[slot.SuitID]
		if !exists || suit.Member == nil || suit.Member.Id != slot.MemberID {
			panic(fmt.Sprintf("suit %d does not belong to member %d in the master data", slot.SuitID, slot.MemberID))
		}
		if !user_suit.HasSuit(session, slot.SuitID) {
			if !slices.Contains(session.Gamedata.ScopedMvSuitIDs, slot.SuitID) {
				panic(fmt.Sprintf("the synthetic account does not own suit %d", slot.SuitID))
			}
			// The login grant of userdata.grantScopedMvSuits, written by the suit finalizer.
			session.UserModel.UserSuitBySuitId.Set(slot.SuitID, client.UserSuit{SuitMasterId: slot.SuitID})
			granted = append(granted, slot.SuitID)
		}
		members.Set(slot.Position, slot.MemberID)
		suits.Set(slot.Position, generic.NewNullable(slot.SuitID))
	}
	user_live_mv.SetLiveMvDeck(session, request.LiveID, enum.LiveMvDeckTypeCustom, members, suits, views)
	session.Finalize()

	// Read the row back through a fresh query, not the session's in-memory model.
	var stored client.UserLiveMvDeck
	found, err := userdata.Engine.Table("u_live_mv_deck_custom").
		Where("user_id = ? AND live_master_id = ?", users[0], request.LiveID).Get(&stored)
	if err != nil || !found {
		panic(fmt.Sprintf("the Custom MV deck for live %d was not stored", request.LiveID))
	}
	for _, id := range granted {
		owned, err := userdata.Engine.Table("u_suit").Where("user_id = ? AND suit_master_id = ?", users[0], id).
			Exist(&client.UserSuit{})
		if err != nil || !owned {
			panic(fmt.Sprintf("the scoped MV costume %d was not granted", id))
		}
	}
	encoded, err := json.Marshal(stored)
	if err != nil {
		panic(err)
	}
	fmt.Printf("scoped MV costumes granted before the deck: %v\n", granted)
	fmt.Printf("custom MV deck stored: %s\n", encoded)
}
