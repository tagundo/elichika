package gamedata

import (
	"elichika/enum"
	"elichika/nativepreview"
	"errors"
	"fmt"
	"slices"

	"xorm.io/xorm"
)

// ValidateNativeMvPreviewLineup uses the same read-only catalog chosen for the worker.
func (game *Gamedata) ValidateNativeMvPreviewLineup(lineup *nativepreview.Lineup) error {
	if lineup == nil {
		return nil
	}
	live := game.Live[lineup.LiveID]
	if live == nil || live.LiveMemberMappingId == nil {
		return errors.New("native MV preview lineup has no selected live")
	}
	var err error
	game.MasterdataDb.Do(func(db *xorm.Session) {
		err = validatePreviewLineup(db, game, *live.LiveMemberMappingId, lineup)
	})
	return err
}

func validatePreviewLineup(db *xorm.Session, game *Gamedata, mapping int32, lineup *nativepreview.Lineup) error {
	available, err := db.Table("m_live_mv").Where("live_id = ?", lineup.LiveID).Exist()
	if err != nil {
		return err
	}
	if !available {
		return errors.New("native MV preview lineup has no selected MV")
	}

	// Keep the base mapping first, as in the game's Original member resolution.
	// A non-playable member uses its own catalog and is never written to a user deck.
	var slots []struct {
		Position int32
		Member   *int32
	}
	err = db.SQL(`SELECT position, member_master_id AS member FROM (
		SELECT position, member_master_id, 0 AS priority, rowid AS source_rowid
		FROM m_live_member_mapping WHERE mapping_id = ? AND member_master_id > 0
		UNION ALL
		SELECT position, member_master_id, 1 AS priority, rowid AS source_rowid
		FROM m_live_override_member_mapping WHERE mapping_id = ?
		AND COALESCE(member_master_id, member_non_playable_master_id) > 0
	) WHERE position BETWEEN 1 AND 64 ORDER BY position, priority, source_rowid`, mapping, mapping).Find(&slots)
	if err != nil {
		return err
	}
	expected := make(map[int32]*int32, len(slots))
	var defaults []*int32
	var previous int32
	for _, slot := range slots {
		if slot.Position <= previous {
			continue
		}
		previous = slot.Position
		defaults = append(defaults, slot.Member)
		position := slot.Position
		if lineup.DeckType == enum.LiveMvDeckTypeCustom {
			position = int32(len(defaults))
		}
		expected[position] = slot.Member
	}
	selectedPositions := make(map[int32]bool, len(lineup.Members))
	selectedMembers := make(map[int32]bool, len(lineup.Members))
	for _, member := range lineup.Members {
		stockMember, exists := expected[member.Position]
		if !exists || (lineup.DeckType == enum.LiveMvDeckTypeOriginal && (stockMember == nil || member.MemberID != *stockMember)) {
			return fmt.Errorf("native MV preview lineup slot %d is unavailable in the selected deck", member.Position)
		}
		selectedPositions[member.Position] = true
		selectedMembers[member.MemberID] = true
		suit := game.Suit[member.SuitID]
		if suit == nil || suit.MemberMId == nil || *suit.MemberMId != member.MemberID || game.Member[member.MemberID] == nil {
			return fmt.Errorf("native MV preview lineup slot %d has a costume for another member", member.Position)
		}
		if slices.Contains(game.ScopedMvSuitIDs, member.SuitID) && (member.SuitID-1_000_000_000)/10 != lineup.LiveID {
			return fmt.Errorf("native MV preview lineup slot %d has another song's costume", member.Position)
		}
		if member.ViewStatus == 2 {
			available, err := db.Table("m_suit_view").Where("suit_master_id = ? AND view_status = ? AND model_asset_path <> ''",
				member.SuitID, member.ViewStatus).Exist()
			if err != nil {
				return err
			}
			if !available {
				return fmt.Errorf("native MV preview lineup slot %d has no selected face variant", member.Position)
			}
		}
	}
	missing := errors.New("native MV preview lineup is missing playable members")
	if lineup.DeckType == enum.LiveMvDeckTypeOriginal {
		for position, member := range expected {
			if member != nil && !selectedPositions[position] {
				return missing
			}
		}
		return nil
	}
	// Customize fills empty positions from the unselected stock lineup in order.
	// Only omit a slot if its resolved fallback remains a non-playable member.
	fallbacks := make([]*int32, 0, len(defaults))
	for _, member := range defaults {
		if member == nil || !selectedMembers[*member] {
			fallbacks = append(fallbacks, member)
		}
	}
	for position := int32(1); position <= int32(len(defaults)); position++ {
		if selectedPositions[position] {
			continue
		}
		if len(fallbacks) == 0 || fallbacks[0] != nil {
			return missing
		}
		fallbacks = fallbacks[1:]
	}
	return nil
}
