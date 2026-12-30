package user_suit_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_suit"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const (
	own50Suits = int32(306600001)
	own60Suits = int32(306600002)
	own70Suits = int32(306600003)
)

func TestSuitMissionsStartWithTheOwnedSuits(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	expect := func(missionId, count int32, cleared bool) {
		t.Helper()
		resp := response.FetchMissionResponse{}
		player.Call("/mission/fetchMission", nil, &resp)
		mission, exist := resp.UserModel.UserMissionByMissionId.Get(missionId)
		if !exist {
			t.Fatalf("mission %d is not shown", missionId)
		}
		if mission.MissionCount != count || mission.IsCleared != cleared {
			t.Fatalf("expected %d suits (cleared: %v), got %+v", count, cleared, mission)
		}
	}
	receive := func(missionId int32) {
		t.Helper()
		player.Call("/mission/receiveReward", request.MissionRewardRequest{MissionIds: generic.Array[int32]{Slice: []int32{missionId}}}, nil)
	}
	clearNewBadge := func() {
		t.Helper()
		player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	}
	// an account from another tool: it has suits, but no missions
	newSuits := []client.UserSuit{}
	if err := server.Engine.Table("u_suit").Where("user_id = 1001").OrderBy("suit_master_id").Limit(3, 64).Find(&newSuits); err != nil || len(newSuits) != 3 {
		t.Fatal(newSuits, err)
	}
	server.Exec("DELETE FROM u_suit WHERE suit_master_id >= ?", newSuits[0].SuitMasterId)
	server.Exec("DELETE FROM u_mission")

	expect(own50Suits, 64, true)
	receive(own50Suits)
	expect(own60Suits, 64, true)
	receive(own60Suits)
	expect(own70Suits, 64, false)
	clearNewBadge()

	player.Update(func(session *userdata.Session) {
		user_suit.InsertUserSuits(session, newSuits[:2])
	})
	expect(own70Suits, 66, false)
	// the first suit that is counted can also be the one that starts the mission
	server.Exec("DELETE FROM u_mission WHERE mission_m_id = ?", own70Suits)
	player.Update(func(session *userdata.Session) {
		user_suit.InsertUserSuit(session, newSuits[2].SuitMasterId)
	})
	expect(own70Suits, 67, false)
	clearNewBadge()

	// a mission that was started without the owned suits catches up, and progress is never taken away
	server.Exec("UPDATE u_mission SET mission_count = 1 WHERE mission_m_id = ?", own70Suits)
	expect(own70Suits, 67, false)
	server.Exec("UPDATE u_mission SET mission_count = 69 WHERE mission_m_id = ?", own70Suits)
	expect(own70Suits, 69, false)
}
