package user_member_guild_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_info_trigger"
	"elichika/subsystem/user_member_guild"
	"elichika/tests/gametest"
	"elichika/userdata"

	"fmt"
	"testing"
)

const channelId = int32(5)

type rewardPlayer struct {
	*gametest.Player
	currentId int32
}

func newRewardPlayer(t *testing.T) *rewardPlayer {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) {
		session.UserStatus.MemberGuildMemberMasterId = generic.NewNullable(channelId)
	})
	return &rewardPlayer{player, previousMemberGuildId(player) + 1}
}

// week counts back from the current one
func (player *rewardPlayer) addPoints(week, points int32) {
	addPoints(player.Server, player.UserId, player.currentId-week, channelId, points)
}

// addRank gives the player points for this rank, the players before them are in the same channel
func (player *rewardPlayer) addRank(week, rank int32) {
	player.addPoints(week, 500)
	for i := int32(1); i < rank; i++ {
		addPoints(player.Server, 2000+i, player.currentId-week, channelId, 600)
	}
}

// nextWeek moves everything one week into the past
func (player *rewardPlayer) nextWeek() {
	player.Update(func(session *userdata.Session) {
		cycle := session.Gamedata.MemberGuildPeriod.OneCycleSecs
		for _, sql := range []string{
			// in two steps, or two weeks have the same id in between
			"UPDATE u_member_guild SET member_guild_id = member_guild_id + 100000",
			"UPDATE u_member_guild SET member_guild_id = member_guild_id - 100001",
			"UPDATE u_member_guild_ranking_reward_received SET member_guild_id = member_guild_id - 1",
			fmt.Sprintf("UPDATE u_info_trigger_basic SET limit_at = limit_at - %d WHERE info_trigger_type = %d",
				cycle, enum.InfoTriggerTypeMemberGuildRankingShowResult),
		} {
			if _, err := session.Db.Exec(sql); err != nil {
				player.T.Fatal(err)
			}
		}
	})
}

// the last time that the server looked for a reward was during this week
func (player *rewardPlayer) setLastVisit(week int32) {
	player.Exec("DELETE FROM u_member_guild_ranking_reward_received")
	player.Exec("INSERT INTO u_member_guild_ranking_reward_received (user_id, member_guild_id) VALUES (?, ?)", player.UserId, player.currentId-week-1)
}

// the trigger that the server made for the result of this week
func (player *rewardPlayer) addTrigger(week int32) {
	player.Update(func(session *userdata.Session) {
		_, resultAt := user_member_guild.GetMemberGuildStartAndEnd(session, player.currentId-week)
		user_info_trigger.AddTriggerBasic(session, client.UserInfoTriggerBasic{
			InfoTriggerType: enum.InfoTriggerTypeMemberGuildRankingShowResult,
			LimitAt:         generic.NewNullable(resultAt + session.Gamedata.MemberGuildPeriod.OneCycleSecs),
		})
	})
}

func (player *rewardPlayer) openHome() []client.UserInfoTriggerMemberGuildRankingShowResultRow {
	player.T.Helper()
	bootstrap := response.FetchBootstrapResponse{}
	player.Call("/bootstrap/fetchBootstrap", request.FetchBootstrapRequest{}, &bootstrap)
	return bootstrap.UserInfoTrigger.UserInfoTriggerMemberGuildRankingShowResultRows.Slice
}

func (player *rewardPlayer) openChannel() (isResult bool) {
	player.T.Helper()
	top := response.FetchMemberGuildTopResponse{}
	player.Call("/memberGuild/fetchMemberGuildTop", nil, &top)
	return top.MemberGuildTopStatus.IsTopRankingDisplay
}

// expectPresents checks the rank in the channel of all rewards that were paid until now
func (player *rewardPlayer) expectPresents(ranks ...string) {
	player.T.Helper()
	paid := []string{}
	err := player.Engine.Table("u_present_item").Where("user_id = ? AND present_route_type = ?",
		player.UserId, enum.PresentRouteTypeMemberGuildInsideRankingReward).OrderBy("id").Cols("param_client").Find(&paid)
	if err != nil {
		player.T.Fatal(err)
	}
	for i := range ranks {
		ranks[i] = fmt.Sprintf("%q", ranks[i])
	}
	outside := player.Count("u_present_item", "user_id = ? AND present_route_type = ? AND present_route_id = ?",
		player.UserId, enum.PresentRouteTypeMemberGuildOutsideRankingReward, channelId)
	if fmt.Sprint(paid) != fmt.Sprint(ranks) || outside != len(ranks) {
		player.T.Fatalf("the channel rewards are for the ranks %v and %d for the channel, expected %v", paid, outside, ranks)
	}
}

func (player *rewardPlayer) expectNoMorePresents(ranks ...string) {
	player.T.Helper()
	for i := 0; i < 2; i++ {
		if rows := player.openHome(); len(rows) != 0 {
			player.T.Fatalf("there is still a result: %+v", rows)
		}
		if player.openChannel() {
			player.T.Fatal("the channel still shows a result")
		}
	}
	player.expectPresents(append([]string{}, ranks...)...)
	if player.Count("u_info_trigger_basic", "info_trigger_type = ?", enum.InfoTriggerTypeMemberGuildRankingShowResult) != 0 {
		player.T.Fatal("there is still a trigger")
	}
}

func TestChannelRewardIsPaidWithTheResult(t *testing.T) {
	player := newRewardPlayer(t)
	player.setLastVisit(1)
	player.addPoints(1, 500)
	player.addPoints(2, 500)
	rows := player.openHome()
	if len(rows) != 1 || rows[0].MemberGuildId != player.currentId-1 {
		t.Fatalf("wrong result: %+v", rows)
	}
	if again := player.openHome(); len(again) != 1 || again[0] != rows[0] {
		t.Fatalf("the result changed from %+v to %+v", rows, again)
	}
	player.expectPresents()
	if !player.openChannel() {
		t.Fatal("the channel doesn't show the result")
	}
	player.expectPresents("1")
	player.Call("/infoTrigger/readMemberGuildRankingResult", request.ReadInfoTriggerRequest{TriggerId: rows[0].TriggerId}, nil)
	player.expectNoMorePresents("1")
}

func TestChannelRewardIsPaidWhenTheResultIsReadFirst(t *testing.T) {
	player := newRewardPlayer(t)
	player.addPoints(1, 500)
	rows := player.openHome()
	if len(rows) != 1 {
		t.Fatalf("wrong result: %+v", rows)
	}
	for i := 0; i < 2; i++ {
		player.Call("/infoTrigger/readMemberGuildRankingResult", request.ReadInfoTriggerRequest{TriggerId: rows[0].TriggerId}, nil)
	}
	player.expectNoMorePresents("1")
}

func TestMissedChannelRewardOfTheLatestWeekIsPaid(t *testing.T) {
	for name, prepare := range map[string]func(player *rewardPlayer){
		"skipped a week": func(player *rewardPlayer) {
			player.setLastVisit(2)
		},
		"skipped a year": func(player *rewardPlayer) {
			player.setLastVisit(50)
		},
		"didn't open the channel": func(player *rewardPlayer) {
			player.setLastVisit(1)
			player.addTrigger(2)
		},
		// what earlier versions left behind when the home screen was loaded once more
		"trigger expired before the update": func(player *rewardPlayer) {
			player.setLastVisit(0)
			player.addTrigger(2)
		},
		"played this week": func(player *rewardPlayer) {
			player.setLastVisit(1)
			player.addTrigger(2)
			player.addPoints(0, 10)
		},
		"opens the channel before the home screen": func(player *rewardPlayer) {
			player.setLastVisit(1)
			player.addTrigger(2)
			if player.openChannel() {
				player.T.Fatal("the channel shows the result of another week")
			}
			player.expectPresents()
		},
	} {
		t.Run(name, func(t *testing.T) {
			player := newRewardPlayer(t)
			player.addPoints(4, 500)
			player.addRank(2, 4)
			prepare(player)
			if rows := player.openHome(); len(rows) != 0 {
				t.Fatalf("there is a result for a week without points: %+v", rows)
			}
			player.expectPresents("4")
			player.expectNoMorePresents("4")
		})
	}
}

func TestOnlyTheLatestMissedChannelRewardIsPaid(t *testing.T) {
	for name, prepare := range map[string]func(player *rewardPlayer){
		"triggers": func(player *rewardPlayer) {
			player.setLastVisit(1)
			player.addTrigger(4)
			player.addTrigger(3)
			player.addTrigger(2)
		},
		// played last week too, but the home screen was not loaded then
		"no check": func(player *rewardPlayer) {
			player.setLastVisit(2)
			player.addTrigger(3)
		},
	} {
		t.Run(name, func(t *testing.T) {
			player := newRewardPlayer(t)
			for week := int32(1); week <= 4; week++ {
				player.addRank(week, week)
			}
			prepare(player)
			// the week before the last one is paid, and the last one is still shown in the channel
			for i := 0; i < 2; i++ {
				rows := player.openHome()
				if len(rows) != 1 || rows[0].MemberGuildId != player.currentId-1 {
					t.Fatalf("wrong result: %+v", rows)
				}
				player.expectPresents("2")
			}
			if !player.openChannel() {
				t.Fatal("the channel doesn't show the result")
			}
			player.expectNoMorePresents("2", "1")
		})
	}
}

func TestEveryWeekIsPaidOnceWithoutOpeningTheChannel(t *testing.T) {
	player := newRewardPlayer(t)
	expected := []string{}
	for week := int32(1); week <= 6; week++ {
		player.openHome()
		player.openHome()
		player.nextWeek()
		player.addRank(1, week)
		// the week that just ended has a result now, and the one before it was missed
		if rows := player.openHome(); len(rows) != 1 || rows[0].MemberGuildId != player.currentId-1 {
			t.Fatalf("wrong result: %+v", rows)
		}
		if week > 1 {
			expected = append(expected, fmt.Sprint(week-1))
		}
		player.expectPresents(append([]string{}, expected...)...)
	}
	player.openChannel()
	player.expectNoMorePresents(append(expected, "6")...)
}

func TestResultThatIsReadAfterTheNextWeekIsPaid(t *testing.T) {
	player := newRewardPlayer(t)
	player.addRank(1, 2)
	rows := player.openHome()
	if len(rows) != 1 {
		t.Fatalf("wrong result: %+v", rows)
	}
	player.nextWeek()
	player.addRank(1, 1)
	player.Call("/infoTrigger/readMemberGuildRankingResult", request.ReadInfoTriggerRequest{TriggerId: rows[0].TriggerId}, nil)
	player.expectPresents("2")
	player.openHome()
	player.openChannel()
	player.expectNoMorePresents("2", "1")
}

func TestPresentBadgeCountsTheMissedChannelReward(t *testing.T) {
	player := newRewardPlayer(t)
	player.addPoints(2, 500)
	player.setLastVisit(1)
	player.addTrigger(2)
	req := request.FetchBootstrapRequest{}
	req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeNewBadge)
	bootstrap := response.FetchBootstrapResponse{}
	player.Call("/bootstrap/fetchBootstrap", req, &bootstrap)
	player.expectPresents("1")
	badge := int(bootstrap.FetchBootstrapNewBadgeResponse.Value.UnreceivedPresentBox)
	if count := player.Count("u_present_item", "user_id = ?", player.UserId); badge != count {
		t.Fatalf("the badge is %d, but there are %d presents", badge, count)
	}
}

func TestChannelRewardsThatWereCheckedAreNotPaidAgain(t *testing.T) {
	for name, prepare := range map[string]func(player *rewardPlayer){
		"received last week": func(player *rewardPlayer) { player.setLastVisit(1) },
		"received this week": func(player *rewardPlayer) {
			player.addPoints(1, 500)
			player.setLastVisit(0)
		},
		"mark of a later week": func(player *rewardPlayer) {
			player.addPoints(1, 500)
			player.setLastVisit(-3)
		},
		// the points came with an account from another server, which had paid them
		"no mark": func(player *rewardPlayer) {},
	} {
		t.Run(name, func(t *testing.T) {
			player := newRewardPlayer(t)
			player.addPoints(2, 500)
			prepare(player)
			player.expectNoMorePresents()
		})
	}
}
