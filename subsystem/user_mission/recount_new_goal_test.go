package user_mission_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

// A goal keeps its "new" mark until the player has seen it. It must not stand still until then.
func TestNewGoalIsRecounted(t *testing.T) {
	const reachRank = int32(301100001)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	setRank := func(rank int32) {
		player.Update(func(session *userdata.Session) { session.UserStatus.Rank = rank })
	}
	goal := func() client.UserMission {
		t.Helper()
		goHome(player)
		resp := response.FetchMissionResponse{UserModel: &client.UserModel{}}
		player.Call("/mission/fetchMission", nil, &resp)
		userMission, exist := resp.UserModel.UserMissionByMissionId.Get(reachRank)
		if !exist {
			t.Fatal("the player does not have the goal")
		}
		return *userMission
	}
	setRank(3)
	if first := goal(); !first.IsNew || first.IsCleared || first.MissionCount != 3 {
		t.Fatalf("unexpected goal of a new player: %+v", first)
	}
	setRank(7)
	if after := goal(); !after.IsNew || !after.IsCleared || after.MissionCount != 7 {
		t.Fatalf("the goal still has the old count: %+v", after)
	}
}
