package user_daily_theater_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/tests/gametest"

	"testing"
)

const (
	readThreeMission = int32(310200001)
	readSevenMission = int32(310200002)
	firstTheaterId   = int32(1000001)
)

func openTheater(player *gametest.Player, id generic.Nullable[int32]) response.FetchDailyTheaterResponse {
	player.T.Helper()
	resp := response.FetchDailyTheaterResponse{}
	player.Call("/dailyTheater/fetchDailyTheater", request.FetchDailyTheaterRequest{DailyTheaterId: id}, &resp)
	return resp
}

func expectReadTheaters(player *gametest.Player, expected int32) {
	player.T.Helper()
	missions := response.FetchMissionResponse{}
	player.Call("/mission/fetchMission", nil, &missions)
	for id, required := range map[int32]int32{readThreeMission: 3, readSevenMission: 7} {
		mission, exist := missions.UserModel.UserMissionByMissionId.Get(id)
		if !exist || mission.MissionCount != expected || mission.IsCleared != (expected >= required) {
			player.T.Fatalf("mission %d with %d episodes read: %+v", id, expected, mission)
		}
	}
}

func TestReadingDailyTheatersClearsTheMissions(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	expectReadTheaters(player, 0)
	openTheater(player, generic.NewNullable(firstTheaterId))
	expectReadTheaters(player, 1)
	openTheater(player, generic.NewNullable(firstTheaterId))
	expectReadTheaters(player, 1)
	player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	openTheater(player, generic.NewNullable(firstTheaterId+1))
	expectReadTheaters(player, 2)
	openTheater(player, generic.NewNullable(firstTheaterId+1))
	expectReadTheaters(player, 2)
	openTheater(player, generic.NewNullable(firstTheaterId+2))
	expectReadTheaters(player, 3)

	status, responseType, _ := player.Request("/dailyTheater/fetchDailyTheater", request.FetchDailyTheaterRequest{DailyTheaterId: generic.NewNullable(int32(1))})
	if status != 200 || responseType != 1 {
		t.Fatalf("an unknown episode returned %d, %d", status, responseType)
	}
	expectReadTheaters(player, 3)
}

func TestReadingADailyTheaterKeepsItsLike(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	liked := func(expected bool) {
		t.Helper()
		if player.Count("u_daily_theater", "user_id = ? AND daily_theater_id = ? AND is_liked = ?", player.UserId, firstTheaterId, expected) != 1 {
			t.Fatalf("the like is not stored as %v", expected)
		}
	}
	openTheater(player, generic.NewNullable(firstTheaterId))
	liked(false)
	player.Call("/dailyTheater/setLike", request.DailyTheaterSetLikeRequest{DailyTheaterId: firstTheaterId, IsLike: true}, nil)
	liked(true)
	openTheater(player, generic.NewNullable(firstTheaterId))
	liked(true)
	expectReadTheaters(player, 1)
}

// The bundled account has a row for each of its liked episodes.
func TestLikedDailyTheatersCountAsRead(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Call("/mission/fetchMission", nil, nil)
	player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	for i := int32(0); i < 7; i++ {
		player.Exec("INSERT INTO u_daily_theater (user_id, daily_theater_id, is_liked) VALUES (?, ?, 1)", player.UserId, firstTheaterId+i)
	}
	expectReadTheaters(player, 7)
	openTheater(player, generic.NewNullable(firstTheaterId+100))
	expectReadTheaters(player, 8)
}
