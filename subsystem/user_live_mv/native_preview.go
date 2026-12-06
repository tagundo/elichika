package user_live_mv

import (
	"elichika/client"
	"elichika/config"
	"elichika/enum"
	"elichika/generic"
	"elichika/nativepreview"
	"fmt"
)

// NativePreviewLoginModel applies the launch's lineup only to the private login response.
func NativePreviewLoginModel(userID int32, base *client.UserModel) (*client.UserModel, error) {
	preview := config.NativePreview
	if preview.Root == "" || preview.UserID != userID || preview.Lineup == nil {
		return base, nil
	}
	return previewLoginModel(base, preview.Lineup)
}

func previewLoginModel(base *client.UserModel, lineup *nativepreview.Lineup) (*client.UserModel, error) {
	model := *base
	model.UserSuitBySuitId = base.UserSuitBySuitId.Copy()
	model.UserMemberByMemberId = base.UserMemberByMemberId.Copy()
	var members generic.Dictionary[int32, int32]
	var suits generic.Dictionary[int32, generic.Nullable[int32]]
	for _, slot := range lineup.Members {
		member, _ := base.UserMemberByMemberId.Get(slot.MemberID)
		if member == nil {
			return nil, fmt.Errorf("native MV preview lineup slot %d has no account member", slot.Position)
		}
		selected := *member
		selected.ViewStatus = slot.ViewStatus
		model.UserMemberByMemberId.Set(slot.MemberID, selected)
		if !model.UserSuitBySuitId.Has(slot.SuitID) {
			model.UserSuitBySuitId.Set(slot.SuitID, client.UserSuit{SuitMasterId: slot.SuitID})
		}
		members.Set(slot.Position, slot.MemberID)
		suits.Set(slot.Position, generic.NewNullable(slot.SuitID))
	}
	deck := buildLiveMvDeck(lineup.LiveID, members, suits)
	if lineup.DeckType == enum.LiveMvDeckTypeOriginal {
		model.UserLiveMvDeckById = base.UserLiveMvDeckById.Copy()
		model.UserLiveMvDeckById.Set(lineup.LiveID, deck)
	} else {
		model.UserLiveMvDeckCustomById = base.UserLiveMvDeckCustomById.Copy()
		model.UserLiveMvDeckCustomById.Set(lineup.LiveID, deck)
	}
	return &model, nil
}
