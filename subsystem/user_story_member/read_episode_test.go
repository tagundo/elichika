package user_story_member_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_story_member"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const (
	readOneEpisodeMission  = int32(300900001)
	readOneEpisodeBeginner = int32(500604)
)

func expectReadEpisodes(player *gametest.Player, expected int32) {
	player.T.Helper()
	missions := response.FetchMissionResponse{}
	player.Call("/mission/fetchMission", nil, &missions)
	mission, exist := missions.UserModel.UserMissionByMissionId.Get(readOneEpisodeMission)
	if !exist || mission.MissionCount != expected || mission.IsCleared != (expected > 0) {
		player.T.Fatalf("expected %d read episodes in the mission: %+v", expected, mission)
	}
	player.Call("/challenge/fetchBeginner", nil, nil)
	progress := []int32{}
	err := player.Engine.Table("u_beginner_challenge_cell").Where("user_id = ? AND cell_id = ?", player.UserId, readOneEpisodeBeginner).
		Cols("progress").Find(&progress)
	if err != nil || len(progress) != 1 || progress[0] != expected {
		player.T.Fatalf("expected %d read episodes in the beginner challenge: %v %v", expected, progress, err)
	}
}

func TestOnlyReadEpisodesCount(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	stories := []int32{1000101, 1000102, 1000103}
	player.Update(func(session *userdata.Session) {
		for _, story := range stories {
			user_story_member.InsertMemberStory(session, story)
		}
	})
	expectReadEpisodes(player, 0)
	player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	expectReadEpisodes(player, 0)
	for i := 0; i < 2; i++ { // reading it again changes nothing
		player.Call("/communicationMember/finishUserStoryMember", request.FinishUserStoryMemberRequest{
			StoryMemberMasterId: stories[0], IsAutoMode: generic.NewNullable(false),
		}, nil)
		expectReadEpisodes(player, 1)
	}
}
