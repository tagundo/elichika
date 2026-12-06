package nativepreview

import (
	"strings"
	"testing"
)

func TestParsePreviewLineup(t *testing.T) {
	const valid = `{"liveId":93,"deckType":2,"members":[{"position":1,"memberId":9,"suitId":101,"viewStatus":1},{"position":12,"memberId":9,"suitId":102,"viewStatus":1}]}`
	if lineup, err := parseLineup(""); lineup != nil || err != nil {
		t.Fatalf("absent lineup: %v %v", lineup, err)
	}
	if lineup, err := parseLineup(valid); err != nil || len(lineup.Members) != 2 || lineup.Members[1].SuitID != 102 {
		t.Fatalf("valid slot-specific costumes: %v %v", lineup, err)
	}
	for _, bad := range []string{
		`null`,
		valid + `{}`,
		strings.Replace(valid, `"deckType":2`, `"deckType":1`, 1),
		strings.Replace(valid, `"deckType":2`, `"deckType":3`, 1),
		strings.Replace(valid, `"position":12`, `"position":1`, 1),
		strings.Replace(valid, `"position":12`, `"position":13`, 1),
		strings.Replace(valid, `"position":12`, `"position":"12"`, 1),
		strings.Replace(valid, `"viewStatus":1`, `"viewStatus":2`, 1),
		strings.Replace(valid, `"viewStatus":1`, `"viewStatus":3`, 1),
		strings.Replace(valid, `"suitId":101`, `"suitId":0`, 1),
		strings.Replace(valid, `"liveId":93`, `"liveId":93,"unknown":true`, 1),
	} {
		if _, err := parseLineup(bad); err == nil {
			t.Fatalf("unexpected accepted lineup %s", bad)
		}
	}
}
