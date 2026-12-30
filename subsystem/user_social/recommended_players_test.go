package user_social_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/tests/gametest"

	"sort"
	"testing"
	"time"
)

// copyPlayer adds an account that other players can see, without the time a complete account takes
func copyPlayer(server *gametest.Server, fromUserId, userId, rank int32, lastLoginAt int64) {
	server.T.Helper()
	for _, table := range []string{"u_status", "u_card"} {
		server.Exec("CREATE TEMP TABLE copied AS SELECT * FROM "+table+" WHERE user_id = ? LIMIT 1", fromUserId)
		server.Exec("UPDATE copied SET user_id = ?", userId)
		server.Exec("INSERT INTO " + table + " SELECT * FROM copied")
		server.Exec("DROP TABLE copied")
	}
	server.Exec("UPDATE u_status SET rank = ?, last_login_at = ?, recommend_card_master_id = (SELECT card_master_id FROM u_card WHERE user_id = ?) WHERE user_id = ?",
		rank, lastLoginAt, userId, userId)
}

func expectUserIds(t *testing.T, name string, userIds []int32, expected ...int32) {
	t.Helper()
	sort.Slice(userIds, func(i, j int) bool { return userIds[i] < userIds[j] })
	if len(userIds) != len(expected) {
		t.Fatalf("%s: players are %v, expected %v", name, userIds, expected)
	}
	for i := range userIds {
		if userIds[i] != expected[i] {
			t.Fatalf("%s: players are %v, expected %v", name, userIds, expected)
		}
	}
}

func TestRecommendedPlayers(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	now := time.Now().Unix()
	// the players who can't be recommended on the friend screen are the ones who logged in last
	const friend, applied, pending, lowRank, noCard, inactive = 1002, 1003, 1004, 1005, 1006, 1007
	server.NewPlayer(applied, "en")
	server.NewPlayer(pending, "en")
	for _, userId := range []int32{friend, lowRank, noCard, inactive} {
		copyPlayer(server, 1001, userId, 10, now)
	}
	server.Exec("UPDATE u_status SET rank = 2 WHERE user_id = ?", lowRank)
	server.Exec("UPDATE u_status SET recommend_card_master_id = 1 WHERE user_id = ?", noCard)
	server.Exec("UPDATE u_status SET last_login_at = ? WHERE user_id = ?", now-100*86400, inactive)
	for userId, otherUserId := range map[int32]int32{1001: friend, friend: 1001} {
		server.Exec("INSERT INTO u_friend_status (user_id, other_user_id, friend_approved_at, request_status, is_request_pending, is_new) VALUES (?, ?, '1', ?, 0, 0)",
			userId, otherUserId, enum.FriendRequestStatusFriend)
	}
	server.Player(pending, "en").Call("/friend/apply", request.ApplyFriendRequest{UserId: 1001}, nil)

	fetch := func() (recommended, partners []int32) {
		list := response.FriendListResponse{}
		player.Call("/friend/fetchFriendList", nil, &list)
		expectUserIds(t, "requests", []int32{list.FriendViewList.FriendList.Slice[0].UserId,
			list.FriendViewList.FriendApplicationList.Slice[0].UserId, list.FriendViewList.FriendApprovalPendingList.Slice[0].UserId},
			friend, applied, pending)
		for _, user := range list.FriendViewList.RecomendPlayerList.Slice {
			recommended = append(recommended, user.UserId)
		}
		live := response.FetchLiveParntersResponse{}
		player.Call("/livePartners/fetch", nil, &live)
		for _, user := range live.PartnerSelectState.LivePartners.Slice {
			partners = append(partners, user.UserId)
		}
		return
	}

	// the response to a new request shows the list again
	applyResponse := response.FriendListResponse{}
	player.Call("/friend/apply", request.ApplyFriendRequest{UserId: applied}, &applyResponse)
	if size := applyResponse.FriendViewList.RecomendPlayerList.Size(); size != 0 {
		t.Errorf("%d players are recommended, but there is nobody else", size)
	}

	// an open request doesn't take away the guest, on either side
	_, partners := fetch()
	expectUserIds(t, "partners", partners, 1001, friend, applied, pending)
	for _, userId := range []int32{applied, pending} {
		live := response.FetchLiveParntersResponse{}
		server.Player(userId, "en").Call("/livePartners/fetch", nil, &live)
		isPartner := false
		for _, user := range live.PartnerSelectState.LivePartners.Slice {
			isPartner = isPartner || user.UserId == 1001
		}
		if !isPartner {
			t.Errorf("player 1001 is not a partner for player %d", userId)
		}
	}

	expected := []int32{}
	for i := int32(0); i < 15; i++ {
		copyPlayer(server, 1001, 2000+i, 10, now-1000-int64(i))
		expected = append(expected, 2000+i)
	}
	recommended, partners := fetch()
	expectUserIds(t, "recommended", recommended, expected...)
	expectUserIds(t, "partners", partners, append([]int32{1001, friend, applied, pending}, expected...)...)

	for i := int32(15); i < 60; i++ {
		copyPlayer(server, 1001, 2000+i, 10, now-1000-int64(i))
	}
	recommended, partners = fetch()
	if len(recommended) != 20 || len(partners) != 22 {
		t.Fatalf("%d players are recommended, there are %d partners", len(recommended), len(partners))
	}
	seen := map[int32]bool{}
	for _, userId := range recommended {
		if userId < 2000 || seen[userId] {
			t.Errorf("wrong players are recommended: %v", recommended)
		}
		seen[userId] = true
	}
}
