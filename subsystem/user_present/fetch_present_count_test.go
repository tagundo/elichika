package user_present_test

import (
	"elichika/client"
	"elichika/enum"
	"elichika/item"
	"elichika/subsystem/user_present"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

func TestPresentCountIgnoresExpiredPresents(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	count := func() int32 {
		session := player.Session()
		defer session.Close()
		return user_present.FetchPresentCount(session)
	}
	before := count()
	player.Update(func(session *userdata.Session) {
		present := client.PresentItem{Content: item.SkipTicket.Amount(1), PresentRouteType: enum.PresentRouteTypeAdminPresent}
		user_present.AddPresent(session, present)
		user_present.AddPresentWithDuration(session, present, 1000)
		user_present.AddPresentWithDuration(session, present, -1000)
		user_present.AddPresentWithDuration(session, present, 0)
		if inSameSecond := user_present.FetchPresentCount(session); inSameSecond != before+2 {
			t.Errorf("a present that expires now is still counted: %d instead of %d", inSameSecond, before+2)
		}
	})
	badge := count()
	box := fetch(player)
	if badge != before+2 || int(badge) != box.PresentItems.Size() || badge != box.PresentCount {
		t.Errorf("the badge shows %d, the box has %d presents and shows %d", badge, box.PresentItems.Size(), box.PresentCount)
	}
}
