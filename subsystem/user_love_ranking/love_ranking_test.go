package user_love_ranking_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_love_ranking"
	"elichika/tests/gametest"

	"fmt"
	"testing"
	"time"
)

// The group totals are generated at most once a minute for the whole process, so
// every request here is made one hour after the last one.
var clock = time.Now()

func fetchRanking(player *gametest.Player, rankingType, condition int32, rankingOrder generic.Nullable[int32]) response.FetchLoveRankingResponse {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	clock = clock.Add(time.Hour)
	session.Time = clock
	resp := user_love_ranking.FetchLoveRanking(session, rankingType, condition, rankingOrder)
	session.Finalize()
	return resp
}

// setLovePoints gives a player bond points with Honoka (member 1) and none with the others
func setLovePoints(server *gametest.Server, userId, lovePoint int32) {
	server.T.Helper()
	server.Exec("UPDATE u_member SET love_point = 0 WHERE user_id = ?", userId)
	server.Exec("UPDATE u_member SET love_point = ? WHERE user_id = ? AND member_master_id = 1", lovePoint, userId)
}

func expectRanking(t *testing.T, resp response.FetchLoveRankingResponse, myOrder int32, expected ...[3]int32) {
	t.Helper()
	list := [][3]int32{} // user id, bond points, order
	for _, data := range resp.LoveRankingData.Slice {
		list = append(list, [3]int32{data.RankingUser.UserId, data.LovePoint, data.Order})
	}
	if fmt.Sprint(list) != fmt.Sprint(expected) {
		t.Errorf("ranking is %v, expected %v", list, expected)
	}
	if resp.MyRankingOrder.Value != myOrder || resp.MyRankingOrder.HasValue != (myOrder != 0) {
		t.Errorf("own order is %v, expected %v", resp.MyRankingOrder, myOrder)
	}
}

var allConditions = map[string]int32{
	"member":  enum.LoveRankingConditionTypeMember1,
	"group":   enum.LoveRankingConditionTypeMuse,
	"subunit": enum.LoveRankingConditionTypePrintemps,
	"all":     enum.LoveRankingConditionTypeAll,
}

func TestRankingContainsTheFirstPlace(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	setLovePoints(server, 1001, 100)
	for name, condition := range allConditions {
		t.Run(name+" alone", func(t *testing.T) {
			expectRanking(t, fetchRanking(player, enum.LoveRankingTypeAll, condition, generic.Nullable[int32]{}), 1,
				[3]int32{1001, 100, 1})
		})
	}
	for userId, lovePoint := range map[int32]int32{1002: 500, 1003: 20, 1004: 0} {
		server.NewPlayer(userId, "en")
		setLovePoints(server, userId, lovePoint)
	}
	for name, condition := range allConditions {
		t.Run(name, func(t *testing.T) {
			expectRanking(t, fetchRanking(player, enum.LoveRankingTypeAll, condition, generic.Nullable[int32]{}), 2,
				[3]int32{1002, 500, 1}, [3]int32{1001, 100, 2}, [3]int32{1003, 20, 3})
			// the list starts 124 places before the requested order
			expectRanking(t, fetchRanking(player, enum.LoveRankingTypeAll, condition, generic.NewNullable(int32(126))), 2,
				[3]int32{1001, 100, 2}, [3]int32{1003, 20, 3})
		})
	}
}

func TestRankingAfterATieBeforeTheList(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	setLovePoints(server, 1001, 20)
	for _, userId := range []int32{1002, 1003} {
		server.NewPlayer(userId, "en")
		setLovePoints(server, userId, 500)
	}
	for name, condition := range allConditions {
		t.Run(name, func(t *testing.T) {
			// the list starts with the second one of the tied players
			resp := fetchRanking(player, enum.LoveRankingTypeAll, condition, generic.NewNullable(int32(126)))
			if len(resp.LoveRankingData.Slice) != 2 {
				t.Fatalf("unexpected ranking: %+v", resp.LoveRankingData.Slice)
			}
			first := resp.LoveRankingData.Slice[0]
			expectRanking(t, resp, 3, [3]int32{first.RankingUser.UserId, 500, 1}, [3]int32{1001, 20, 3})
		})
	}
}

func TestRankingIsUpToDateForAPlayerWithoutPoints(t *testing.T) {
	server := gametest.NewServer(t)
	viewer := server.NewPlayer(1001, "en")
	server.NewPlayer(1002, "en")
	setLovePoints(server, 1001, 0)
	setLovePoints(server, 1002, 500)
	for _, lovePoint := range []int32{500, 700} {
		setLovePoints(server, 1002, lovePoint)
		expectRanking(t, fetchRanking(viewer, enum.LoveRankingTypeAll, enum.LoveRankingConditionTypeMuse, generic.Nullable[int32]{}), 0,
			[3]int32{1002, lovePoint, 1})
	}
}

func TestFriendRankingStartsWithTheMostPoints(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	setLovePoints(server, 1001, 100)
	for userId, lovePoint := range map[int32]int32{1002: 20, 1003: 500, 1004: 70, 1005: 900} {
		server.NewPlayer(userId, "en")
		setLovePoints(server, userId, lovePoint)
		if userId != 1005 { // the only one who is not a friend
			server.Exec("INSERT INTO u_friend_status (user_id, other_user_id, friend_approved_at, request_status, is_request_pending, is_new) VALUES (1001, ?, '1', ?, 0, 0)",
				userId, enum.FriendRequestStatusFriend)
		}
	}
	for name, condition := range allConditions {
		t.Run(name, func(t *testing.T) {
			resp := response.FetchLoveRankingResponse{}
			player.Call("/loveRanking/fetch", request.FetchLoveRankingRequest{
				LoveRankingType: enum.LoveRankingTypeFriend, Condition: condition}, &resp)
			expectRanking(t, resp, 2, [3]int32{1003, 500, 1}, [3]int32{1001, 100, 2}, [3]int32{1004, 70, 3}, [3]int32{1002, 20, 4})
		})
	}
}
