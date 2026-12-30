package user_present_test

import (
	"elichika/config"
	"elichika/enum"
	"elichika/subsystem/user_login_bonus"
	"elichika/subsystem/user_member_guild"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

// deadlines returns the seconds until each present of a route expires, 0 if it never does.
func deadlines(player *gametest.Player, route, routeId int32) []int64 {
	player.T.Helper()
	result := []int64{}
	for _, present := range fetch(player).PresentItems.Slice {
		if present.PresentRouteType != route || present.PresentRouteId.Value != routeId {
			continue
		}
		if present.ExpiredAt.HasValue {
			result = append(result, present.ExpiredAt.Value-present.PostedAt)
		} else {
			result = append(result, 0)
		}
	}
	return result
}

func requireDeadlines(t *testing.T, name string, got []int64, want int64) {
	t.Helper()
	if len(got) == 0 {
		t.Fatalf("%s: there are no presents", name)
	}
	for _, deadline := range got {
		if deadline != want {
			t.Fatalf("%s: the presents expire after %v seconds, want %d", name, got, want)
		}
	}
}

// Rewards that are given again and again pile up if they never expire.
func TestRepeatedRewardsExpireAfter30Days(t *testing.T) {
	const memberId, days30 = int32(1), int64(30 * 24 * 60 * 60)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) { user_member_guild.JoinMemberGuild(session, memberId) })
	player.Call("/memberGuild/cheerMemberGuild", map[string]any{"cheer_item_amount": 3}, nil)
	cheers := deadlines(player, enum.PresentRouteTypeMemberGuildSupportReward, memberId)
	if len(cheers) != 3 {
		t.Fatalf("3 cheers gave %d presents", len(cheers))
	}
	requireDeadlines(t, "cheer", cheers, days30)

	timeZone := "Asia/Tokyo"
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.TimeZone = &timeZone })
	location, err := time.LoadLocation(timeZone)
	if err != nil {
		t.Fatal(err)
	}
	birthday := time.Date(time.Now().Year()+1, time.August, 3, 12, 0, 0, 0, location) // of member 1
	player.Update(func(session *userdata.Session) {
		session.Time = birthday
		user_login_bonus.GetBootstrapLoginBonus(session)
	})
	requireDeadlines(t, "daily login bonus", deadlines(player, enum.PresentRouteTypeLoginBonus, 1000002), days30)
	requireDeadlines(t, "birthday login bonus", deadlines(player, enum.PresentRouteTypeLoginBonus, 1000003), days30)
	// a player gets this one only once
	requireDeadlines(t, "beginner login bonus", deadlines(player, enum.PresentRouteTypeLoginBonus, 1000001), 0)
}
