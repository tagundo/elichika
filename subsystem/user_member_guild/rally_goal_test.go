package user_member_guild_test

import (
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_member_guild"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

// The day of the channel ends at noon. An update or a changed timezone setting moves that noon once, and
// the reward for the day before that must still be paid.
func TestRallyGoalRewardWhenTheTimeZoneChanges(t *testing.T) {
	noon := time.Date(2026, 12, 23, 12, 0, 0, 0, time.UTC)
	for _, test := range []struct {
		zone  string
		after time.Duration
		want  int
	}{
		{"UTC", 0, 1},
		{"UTC", 23 * time.Hour, 1},
		{"UTC", 24 * time.Hour, 0},
		{"Asia/Seoul", time.Hour, 1},
		{"Asia/Seoul", 23 * time.Hour, 1},
		{"Asia/Seoul", 24 * time.Hour, 0},
		{"America/Los_Angeles", time.Hour, 1},
		{"America/Los_Angeles", 23 * time.Hour, 1},
	} {
		zone, err := time.LoadLocation(test.zone)
		if err != nil {
			t.Fatal(err)
		}
		server := gametest.NewServer(t)
		players := []*gametest.Player{server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")}
		visit := func(player *gametest.Player) {
			player.Update(func(session *userdata.Session) {
				session.Time = noon.Add(test.after).In(zone)
				session.UserStatus.MemberGuildMemberMasterId = generic.NewNullable(channelId)
				userMemberGuild := user_member_guild.GetCurrentUserMemberGuild(session)
				resetAt := int64(userMemberGuild.DailySupportPointResetAt)
				if resetAt <= session.Time.Unix() || resetAt > session.Time.Unix()+24*60*60 || userMemberGuild.DailySupportPoint != 0 {
					t.Errorf("%s, %s: the points were not reset until %d: %+v", test.zone, test.after, session.Time.Unix(), userMemberGuild)
				}
			})
		}
		for _, player := range players {
			player.Update(func(session *userdata.Session) {
				session.Time = noon.Add(test.after)
				// both players are needed for the goal
				points := session.Gamedata.MemberGuildPointClearReward[channelId].TargetPoint/2 + 1
				if _, err := session.Db.Exec(`INSERT INTO u_member_guild (user_id, member_guild_id, member_master_id, total_point,
					daily_support_point, daily_love_point, daily_support_point_reset_at) VALUES (?, ?, ?, ?, ?, 0, ?)`,
					player.UserId, user_member_guild.GetCurrentMemberGuildId(session), channelId, points, points, noon.Unix()); err != nil {
					t.Fatal(err)
				}
			})
		}
		for _, player := range []*gametest.Player{players[0], players[1], players[0]} {
			visit(player)
		}
		for _, player := range players {
			paid := player.Count("u_present_item", "user_id = ? AND present_route_type = ?", player.UserId, enum.PresentRouteTypeMemberGuildPointClearReward)
			if paid != test.want {
				t.Errorf("%s, %s: player %d got %d rewards, want %d", test.zone, test.after, player.UserId, paid, test.want)
			}
		}
	}
}
