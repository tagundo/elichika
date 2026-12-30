package member_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/tests/gametest"

	"testing"
)

const (
	bondBoardMissionId = int32(900003303) // "Unlock 15 tiles on Shioriko's bond board", the reward is a costume
	shioriko           = int32(210)
)

func fetchBondBoardMission(player *gametest.Player) client.UserMission {
	player.T.Helper()
	resp := response.FetchMissionResponse{}
	player.Call("/mission/fetchMission", nil, &resp)
	mission, exist := resp.UserModel.UserMissionByMissionId.Get(bondBoardMissionId)
	if !exist {
		player.T.Fatal("the mission is not shown")
	}
	return *mission
}

func TestBondBoardMissionCountsOpenTiles(t *testing.T) {
	const suitId = int32(321003)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	server.Exec("DELETE FROM u_suit WHERE user_id = 1001 AND suit_master_id = ?", suitId)
	if before := fetchBondBoardMission(player); before.MissionCount != 0 || before.IsCleared {
		t.Fatalf("unexpected mission at the start: %+v", before)
	}
	player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)

	openTile(player, shioriko, 1210, 2210, 3210, 4210, 5210)
	openTile(player, shioriko, 11210, 12210)
	openTile(player, memberId, 1001, 2001, 3001, 4001, 5001) // another member
	if half := fetchBondBoardMission(player); half.MissionCount != 7 || half.IsCleared {
		t.Fatalf("unexpected mission after 7 tiles: %+v", half)
	}
	openTile(player, shioriko, 13210, 14210, 15210)
	openTile(player, shioriko, 21210, 22210, 23210, 24210, 25210)
	if done := fetchBondBoardMission(player); done.MissionCount != 15 || !done.IsCleared {
		t.Fatalf("unexpected mission after 15 tiles: %+v", done)
	}
	player.Call("/mission/receiveReward", request.MissionRewardRequest{MissionIds: generic.Array[int32]{Slice: []int32{bondBoardMissionId}}}, nil)
	if server.Count("u_suit", "user_id = 1001 AND suit_master_id = ?", suitId) != 1 {
		t.Fatal("the costume was not received")
	}
}

// A goal keeps its "new" mark until the player has opened the list of goals.
func TestBondBoardMissionIsCountedWhileItIsNew(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	expect := func(count int32, cleared bool) {
		t.Helper()
		if mission := fetchBondBoardMission(player); mission.MissionCount != count || mission.IsCleared != cleared || !mission.IsNew {
			t.Fatalf("expected %d tiles (cleared: %v), got %+v", count, cleared, mission)
		}
	}
	expect(0, false)
	openTile(player, shioriko, 1210, 2210, 3210, 4210, 5210)
	openTile(player, memberId, 1001, 2001, 3001, 4001, 5001) // another member
	expect(5, false)

	// a goal that missed open tiles counts them with the next one
	server.Exec("UPDATE u_mission SET mission_count = 0 WHERE mission_m_id = ?", bondBoardMissionId)
	openTile(player, shioriko, 11210, 12210, 13210, 14210, 15210)
	expect(10, false)
	openTile(player, shioriko, 21210, 22210, 23210, 24210, 25210)
	expect(15, true)
}
