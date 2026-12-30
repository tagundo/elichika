package user_member_guild_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_member_guild"
	"elichika/tests/gametest"
	"elichika/userdata"

	"context"
	"fmt"
	"math/rand"
	"sort"
	"strings"
	"testing"
	"time"

	"xorm.io/xorm/contexts"
)

func previousMemberGuildId(player *gametest.Player) (id int32) {
	player.Update(func(session *userdata.Session) { id = user_member_guild.GetCurrentMemberGuildId(session) - 1 })
	return
}

func addPoints(server *gametest.Server, userId, memberGuildId, memberMasterId, totalPoint int32) {
	server.T.Helper()
	server.Exec("INSERT INTO u_member_guild (user_id, member_guild_id, member_master_id, total_point) VALUES (?, ?, ?, ?)",
		userId, memberGuildId, memberMasterId, totalPoint)
}

func TestChannelRankingCountsTheTopPlayers(t *testing.T) {
	// a channel with one player who has 500 points, against one with 60 players who have 20 points each
	for _, test := range []struct {
		language            string
		counted, otherTotal int32
		playerOrder         int32
	}{
		{"en", 20, 400, 1},
		{"ja", 50, 1000, 2},
	} {
		t.Run(test.language, func(t *testing.T) {
			server := gametest.NewServer(t)
			player := server.NewPlayer(1001, test.language)
			player.Update(func(session *userdata.Session) {
				session.UserStatus.MemberGuildMemberMasterId = generic.NewNullable(int32(1))
			})
			memberGuildId := previousMemberGuildId(player)
			addPoints(server, 1001, memberGuildId, 1, 500)
			for i := int32(0); i < 60; i++ {
				addPoints(server, 2000+i, memberGuildId, 2, 20)
			}

			ranking := response.FetchMemberGuildSelectResponse{}
			player.Call("/memberGuild/fetchMemberGuildSelect", nil, &ranking)
			averages, orders := map[int32]int32{}, map[int32]int32{}
			for _, channel := range ranking.PreviousMemberGuildRanking.Channels.Slice {
				averages[channel.MemberMasterId], orders[channel.MemberMasterId] = channel.TotalPoint, channel.Order
			}
			if averages[1] != 500/test.counted || averages[2] != 20 || orders[1] != test.playerOrder || orders[2] != 3-test.playerOrder {
				t.Errorf("wrong ranking: averages %v, orders %v", averages, orders)
			}

			// the first visit after the result pays the reward
			player.Update(func(session *userdata.Session) {
				if _, hasReward := user_member_guild.CheckPreviousMemberGuildReward(session); !hasReward {
					t.Fatal("there must be a reward")
				}
			})
			top := response.FetchMemberGuildTopResponse{}
			player.Call("/memberGuild/fetchMemberGuildTop", nil, &top)
			totals := map[int32]int32{}
			for _, info := range top.MemberGuildTopStatus.MemberGuildRankingResultAnimationInfo.Slice {
				totals[info.MemberMasterId] = info.MemberGuildRankingPoint
			}
			if totals[1] != 500 || totals[2] != test.otherTotal {
				t.Errorf("wrong channel totals: %v", totals)
			}
			paid := []string{}
			if err := server.Engine.Table("u_present_item").Where("user_id = 1001 AND present_route_type = ?",
				enum.PresentRouteTypeMemberGuildOutsideRankingReward).Cols("param_client").Find(&paid); err != nil {
				t.Fatal(err)
			}
			if len(paid) != 1 || paid[0] != fmt.Sprintf("%q", fmt.Sprint(test.playerOrder)) {
				t.Errorf("reward was paid for order %v, expected %v", paid, test.playerOrder)
			}
		})
	}
}

// The average of a channel with few players is often 0, but the rewards are still paid by the total.
func TestChannelsWithTheSameAverageAreOrderedByTotal(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	memberGuildId := previousMemberGuildId(player)
	for i := int32(1); i <= 9; i++ {
		addPoints(server, 2000+i, memberGuildId, i, i)
	}
	ranking := response.FetchMemberGuildSelectResponse{}
	player.Call("/memberGuild/fetchMemberGuildSelect", nil, &ranking)
	for i, channel := range ranking.PreviousMemberGuildRanking.Channels.Slice[:9] {
		if channel.TotalPoint != 0 || channel.Order != int32(i)+1 || channel.MemberMasterId != 9-int32(i) {
			t.Errorf("wrong channel at %d: %+v", i, channel)
		}
	}
}

type statementCounter struct{ count int }

func (counter *statementCounter) BeforeProcess(c *contexts.ContextHook) (context.Context, error) {
	counter.count++
	return c.Ctx, nil
}

func (counter *statementCounter) AfterProcess(c *contexts.ContextHook) error { return nil }

// expectChannels compares one week with the points of its players, member id -> points
func expectChannels(t *testing.T, term client.MemberGuildRankingOneTerm, points map[int32][]int, members, channels int) {
	t.Helper()
	totals := map[int32]int{}
	sorted := []int{}
	for memberId, players := range points {
		sort.Sort(sort.Reverse(sort.IntSlice(players)))
		for i := 0; i < 20 && i < len(players); i++ {
			totals[memberId] += players[i]
		}
		sorted = append(sorted, totals[memberId])
	}
	for len(sorted) < members {
		sorted = append(sorted, 0)
	}
	sort.Sort(sort.Reverse(sort.IntSlice(sorted)))
	if term.Channels.Size() != channels {
		t.Fatalf("week %d has %d channels, expected %d", term.MemberGuildId, term.Channels.Size(), channels)
	}
	seen := map[int32]bool{}
	for i, cell := range term.Channels.Slice {
		total := totals[cell.MemberMasterId]
		if seen[cell.MemberMasterId] || total != sorted[i] || int(cell.TotalPoint) != total/20 || int(cell.Order) != i+1 {
			t.Fatalf("week %d: wrong channel at %d: %+v, its total is %d and the ranking is %v",
				term.MemberGuildId, i, cell, total, sorted)
		}
		seen[cell.MemberMasterId] = true
	}
}

func TestChannelRankingOfAYear(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	session := player.Session()
	defer session.Close()
	period := session.Gamedata.MemberGuildPeriod
	// the fourth day of a week in October 2026, while that week is still running
	const currentId = int32(289)
	session.Time = time.Unix(period.StartAt+period.OneCycleSecs*int64(currentId-1), 0).AddDate(0, 0, 3)

	random := rand.New(rand.NewSource(1))
	memberIds := []int32{}
	for memberId := range session.Gamedata.Member {
		memberIds = append(memberIds, memberId)
	}
	sort.Slice(memberIds, func(i, j int) bool { return memberIds[i] < memberIds[j] })
	weeks := map[int32]map[int32][]int{}
	for id := currentId - 60; id <= currentId; id++ {
		weeks[id] = map[int32][]int{}
		if random.Intn(8) == 0 { // nobody played
			continue
		}
		rows := []string{}
		for userId := 2000; userId < 2400; userId++ {
			// most players are in the first few channels, so some have more than 20 players
			memberId := memberIds[random.Intn(1+random.Intn(len(memberIds)))]
			point := random.Intn(200) * random.Intn(3)
			weeks[id][memberId] = append(weeks[id][memberId], point)
			rows = append(rows, fmt.Sprintf("(%d, %d, %d, %d)", userId, id, memberId, point))
		}
		if _, err := session.Db.Exec("INSERT INTO u_member_guild (user_id, member_guild_id, member_master_id, total_point) VALUES " +
			strings.Join(rows, ", ")); err != nil {
			t.Fatal(err)
		}
	}

	counter := &statementCounter{}
	server.Engine.AddHook(counter)
	for year, next := range map[int32]int32{2025: 2026, 2026: 0} {
		counter.count = 0
		ranking := user_member_guild.FetchMemberGuildRankingYear(session, year)
		if counter.count > 1 {
			t.Errorf("%d: %d statements for %d weeks", year, counter.count, ranking.MemberGuildRankingList.Size())
		}
		if ranking.ViewYear != year || ranking.PreviousYear.Value != year-1 || ranking.NextYear.Value != next {
			t.Errorf("%d: wrong years %d, %v, %v", year, ranking.ViewYear, ranking.PreviousYear, ranking.NextYear)
		}
		ids := []int32{}
		for id := int32(1); id <= currentId; id++ {
			if user_member_guild.GetMemberGuildIdYear(session, id) == year {
				ids = append(ids, id)
			}
		}
		if len(ids) < 40 || ranking.MemberGuildRankingList.Size() != len(ids) {
			t.Fatalf("%d: %d weeks, expected %d", year, ranking.MemberGuildRankingList.Size(), len(ids))
		}
		for i, term := range ranking.MemberGuildRankingList.Slice {
			if term.MemberGuildId != ids[i] {
				t.Fatalf("%d: week %d is in place of %d", year, term.MemberGuildId, ids[i])
			}
			channels := 10
			if term.MemberGuildId == currentId {
				channels = len(memberIds)
			}
			expectChannels(t, term, weeks[term.MemberGuildId], len(memberIds), channels)
		}
	}
	if ranking := user_member_guild.FetchMemberGuildRankingYear(session, 2020); ranking.MemberGuildRankingList.Size() != 0 || ranking.NextYear.Value != 2021 {
		t.Errorf("wrong ranking before the first week: %+v", ranking)
	}
}

func TestChannelRankingWithoutAChannel(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	addPoints(server, 2000, previousMemberGuildId(player), 2, 500)

	ranking := response.FetchMemberGuildRankingResponse{}
	player.Call("/memberGuild/fetchMemberGuildRanking", nil, &ranking)
	if ranking.MemberGuildRanking.MemberGuildRankingList.Size() == 0 {
		t.Error("the ranking between the channels is missing")
	}
	if ranking.MemberGuildUserRankingList.Size() != 0 {
		t.Errorf("there is a ranking within a channel: %+v", ranking.MemberGuildUserRankingList)
	}
	if server.Count("u_member_guild", "user_id = 1001") != 0 {
		t.Error("the player was added to a channel")
	}

	player.Call("/memberGuild/joinMemberGuild", request.JoinMemberGuildRequest{MemberMasterId: 2}, nil)
	player.Call("/memberGuild/fetchMemberGuildRanking", nil, &ranking)
	if ranking.MemberGuildUserRankingList.Size() != 1 {
		t.Errorf("the ranking within the channel is missing: %+v", ranking.MemberGuildUserRankingList)
	}
}
