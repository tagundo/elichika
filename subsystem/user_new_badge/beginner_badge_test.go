package user_new_badge_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_mission"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const (
	firstChallenge   = int32(1)
	oneLessonCell    = int32(500102)
	threeLessonsCell = int32(500104)
	// reference books, in the challenge after the first one
	referenceBookCell = int32(500202)
)

func expectBeginnerBadge(player *gametest.Player, expected int32) {
	player.T.Helper()
	bootstrap := response.FetchBootstrapResponse{}
	req := request.FetchBootstrapRequest{}
	req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeNewBadge)
	player.Call("/bootstrap/fetchBootstrap", req, &bootstrap)
	if badge := bootstrap.FetchBootstrapNewBadgeResponse.Value.UnreceivedChallengeBeginner; badge != expected {
		player.T.Fatalf("the beginner badge is %d, expected %d", badge, expected)
	}
}

func finishLesson(player *gametest.Player) {
	player.T.Helper()
	player.Update(func(session *userdata.Session) {
		user_mission.UpdateProgress(session, enum.MissionClearConditionTypeCountLesson, nil, nil, user_mission.AddProgressHandler, int32(1))
	})
}

func TestBeginnerBadgeCountsCollectableRewards(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	collect := func(cellId int32) {
		t.Helper()
		player.Call("/challenge/receiveRewardBeginner", request.ChallengeBeginnerRewardRequest{
			ChallengeId: firstChallenge, ChallengeCellId: generic.NewNullable(cellId),
		}, nil)
	}
	expectBeginnerBadge(player, 0)
	// this one can not be collected before the first challenge is completed
	if player.Count("u_beginner_challenge_cell", "user_id = ? AND cell_id = ? AND progress >= 14", player.UserId, referenceBookCell) != 1 {
		t.Fatal("the reference book goal of the second challenge is not reached")
	}
	finishLesson(player)
	expectBeginnerBadge(player, 1)
	finishLesson(player)
	expectBeginnerBadge(player, 1)
	finishLesson(player)
	expectBeginnerBadge(player, 2)
	collect(oneLessonCell)
	expectBeginnerBadge(player, 1)
	collect(threeLessonsCell)
	expectBeginnerBadge(player, 0)
}

func TestBeginnerBadgeIsEmptyDuringTheTutorialAndAtTheEnd(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	finishLesson(player)
	expectBeginnerBadge(player, 1)
	player.Exec("UPDATE u_status SET tutorial_phase = ? WHERE user_id = ?", enum.TutorialPhaseGacha, player.UserId)
	expectBeginnerBadge(player, 0)
	player.Exec("UPDATE u_status SET tutorial_phase = ? WHERE user_id = ?", enum.TutorialPhaseTutorialEnd, player.UserId)
	player.Exec("UPDATE u_beginner_challenge_cell SET is_reward_received = 1 WHERE user_id = ?", player.UserId)
	expectBeginnerBadge(player, 0)
}
