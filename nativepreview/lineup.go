package nativepreview

import (
	"elichika/enum"
	"encoding/json"
	"errors"
	"io"
	"strings"
)

const LineupEnvironment = "ELICHIKA_MV_PREVIEW_LINEUP"

// Lineup carries the editor's resolved playable performers for one preview.
type Lineup struct {
	LiveID   int32          `json:"liveId"`
	DeckType int32          `json:"deckType"`
	Members  []LineupMember `json:"members"`
}

type LineupMember struct {
	Position   int32 `json:"position"`
	MemberID   int32 `json:"memberId"`
	SuitID     int32 `json:"suitId"`
	ViewStatus int32 `json:"viewStatus"`
}

func parseLineup(raw string) (*Lineup, error) {
	if raw == "" {
		return nil, nil
	}
	invalid := errors.New("invalid native MV preview lineup")
	if len(raw) > 4096 {
		return nil, invalid
	}
	var lineup Lineup
	decoder := json.NewDecoder(strings.NewReader(raw))
	decoder.DisallowUnknownFields()
	if err := decoder.Decode(&lineup); err != nil || decoder.Decode(new(json.RawMessage)) != io.EOF {
		return nil, invalid
	}
	if lineup.LiveID <= 0 || (lineup.DeckType != enum.LiveMvDeckTypeOriginal && lineup.DeckType != enum.LiveMvDeckTypeCustom) ||
		len(lineup.Members) == 0 || len(lineup.Members) > 12 {
		return nil, invalid
	}
	var previous int32
	byMember := make(map[int32]LineupMember, len(lineup.Members))
	for _, member := range lineup.Members {
		if member.Position <= previous || member.Position > 12 || member.MemberID <= 0 || member.SuitID <= 0 ||
			(member.ViewStatus != 1 && member.ViewStatus != 2) {
			return nil, invalid
		}
		if other, ok := byMember[member.MemberID]; ok && (member.ViewStatus != other.ViewStatus ||
			(lineup.DeckType == enum.LiveMvDeckTypeOriginal && member.SuitID != other.SuitID)) {
			return nil, errors.New("native MV preview lineup conflicts with the original member's outfit or face selection")
		}
		previous = member.Position
		byMember[member.MemberID] = member
	}
	return &lineup, nil
}
