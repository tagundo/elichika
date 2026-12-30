package user_beginner_challenge_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/subsystem/user_mission"
	"elichika/subsystem/user_story_member"
	"elichika/subsystem/user_story_side"
	"elichika/tests/gametest"
	"elichika/userdata"

	"context"
	"fmt"
	"strings"
	"testing"

	"xorm.io/xorm/contexts"
)

// statementCounter counts the SQL statements of a server from the moment it is added
type statementCounter struct {
	total, cellWrites int
}

func (counter *statementCounter) BeforeProcess(hook *contexts.ContextHook) (context.Context, error) {
	counter.total++
	if strings.Contains(hook.SQL, "u_beginner_challenge_cell") && !strings.HasPrefix(hook.SQL, "SELECT") {
		counter.cellWrites++
	}
	return hook.Ctx, nil
}

func (counter *statementCounter) AfterProcess(*contexts.ContextHook) error { return nil }

func countStatements(server *gametest.Server, action func()) statementCounter {
	counter := &statementCounter{}
	server.Engine.AddHook(counter)
	action()
	return *counter
}

func goHome(player *gametest.Player) {
	player.T.Helper()
	req := request.FetchBootstrapRequest{}
	req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeNewBadge)
	player.Call("/bootstrap/fetchBootstrap", req, nil)
}

const liveDifficultyId = int32(10001101)

// startLive starts a live with the first deck and returns the request that finishes it
func startLive(player *gametest.Player) request.FinishLiveRequest {
	player.T.Helper()
	started := response.StartLiveResponse{}
	player.Call("/live/start", request.StartLiveRequest{LiveDifficultyId: liveDifficultyId, DeckId: 1, LpMagnification: 1}, &started)
	parties := []client.UserLiveParty{}
	err := player.Engine.Table("u_live_party").Where("user_id = ? AND user_live_deck_id = 1", player.UserId).OrderBy("party_id").Find(&parties)
	if err != nil || len(parties) != 3 {
		player.T.Fatal("the first deck has no parties: ", err)
	}
	req := request.FinishLiveRequest{LiveId: started.Live.LiveId, LiveFinishStatus: enum.LiveFinishStatusSucceeded}
	req.LiveScore.CurrentScore = 1000
	for _, note := range started.Live.LiveStage.LiveNotes.Slice {
		req.LiveScore.ResultDict.Set(note.Id, client.LiveNoteScore{JudgeType: enum.JudgeTypeMiss})
	}
	for _, party := range parties {
		for _, card := range []int32{party.CardMasterId1.Value, party.CardMasterId2.Value, party.CardMasterId3.Value} {
			req.LiveScore.CardStatDict.Set(int32(req.LiveScore.CardStatDict.Size()), client.LiveCardStat{CardMasterId: card, GotVoltage: 100, SkillTriggeredCount: 1})
		}
	}
	return req
}

func playLive(player *gametest.Player) {
	player.T.Helper()
	player.Call("/live/finish", startLive(player), nil)
}

// cells returns what is stored for the beginner goals, without the ones that are still empty.
// Stories, panels and books are only counted when the goals are read, so go home before.
func cells(player *gametest.Player) string {
	player.T.Helper()
	stored := []client.ChallengeCell{}
	if err := player.Engine.Table("u_beginner_challenge_cell").Where("user_id = ?", player.UserId).OrderBy("cell_id").Find(&stored); err != nil {
		player.T.Fatal(err)
	}
	if len(stored) != 30 {
		player.T.Errorf("%d goals are stored", len(stored))
	}
	result := []string{}
	for _, cell := range stored {
		if cell.IsRewardReceived {
			result = append(result, fmt.Sprintf("%d:%d received", cell.CellId, cell.Progress))
		} else if cell.Progress != 0 {
			result = append(result, fmt.Sprintf("%d:%d", cell.CellId, cell.Progress))
		}
	}
	return strings.Join(result, ", ")
}

func TestBeginnerGoalsFollowTheActionsOfThePlayer(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	progress := func(conditionType, count int32) {
		player.Update(func(session *userdata.Session) {
			user_mission.UpdateProgress(session, conditionType, nil, nil, user_mission.AddProgressHandler, count)
		})
	}
	train := func(card int32, cellIds ...int32) {
		req := request.ActivateTrainingTreeCellRequest{CardMasterId: card}
		req.CellMasterIds.Slice = cellIds
		player.Call("/trainingTree/activateTrainingTreeCell", req, nil)
	}
	readMainStory := func(chapterId int32) {
		cellId := player.Context("en").MustGet("gamedata").(*gamedata.Gamedata).StoryMainChapter[chapterId].LastCellId
		player.Call("/story/finishUserStoryMain", request.StoryMainRequest{CellId: cellId}, nil)
	}
	const firstChallenge = "500101:1 received, 500102:3 received, 500103:1 received, 500104:3 received, 500105:1 received, "
	for _, step := range []struct {
		name   string
		action func()
		stored string
	}{
		{"new account", func() {}, "500202:24"},
		{"live", func() { playLive(player) }, "500101:1, 500202:24"},
		{"lessons", func() { progress(enum.MissionClearConditionTypeCountLesson, 3) }, "500101:1, 500102:3, 500104:3, 500202:24"},
		{"level", func() {
			player.Call("/trainingTree/levelUpCard", request.LevelUpCardRequest{CardMasterId: 100011001, AdditionalLevel: 39}, nil)
		}, "500101:1, 500102:3, 500103:1, 500104:3, 500202:24"},
		// the goals for training belong to a later challenge, and only the current one is counted
		{"training", func() { train(100011001, 1, 2, 3) }, "500101:1, 500102:3, 500103:1, 500104:3, 500202:24"},
		{"main story", func() { readMainStory(1) }, "500101:1, 500102:3, 500103:1, 500104:3, 500105:1, 500202:24"},
		{"rewards", func() {
			player.Call("/challenge/receiveRewardBeginner", request.ChallengeBeginnerRewardRequest{ChallengeId: 1}, nil)
		}, firstChallenge + "500202:24"},
		{"live in the second challenge", func() { playLive(player) }, firstChallenge + "500201:1, 500202:24"},
		{"training in the second challenge", func() { train(100011001, 4, 5) }, firstChallenge + "500201:1, 500202:24, 500204:2"},
		{"skipped live", func() {
			player.Call("/live/skip", request.SkipLiveRequest{LiveDifficultyMasterId: liveDifficultyId, DeckId: 1, TicketUseCount: 5}, nil)
		}, firstChallenge + "500201:6, 500202:24, 500204:2"},
		{"stories", func() {
			player.Update(func(session *userdata.Session) {
				user_story_member.InsertMemberStory(session, 1000101)
				user_story_member.InsertMemberStory(session, 1000102)
				user_story_side.InsertStorySide(session, 121110011)
			})
			player.Call("/communicationMember/finishUserStoryMember", request.FinishUserStoryMemberRequest{StoryMemberMasterId: 1000101}, nil)
			player.Call("/communicationMember/finishUserStorySide", request.FinishUserStorySideRequest{StorySideMasterId: 121110011}, nil)
		}, firstChallenge + "500201:6, 500202:24, 500204:2, 500604:1, 500605:1"},
		{"bond board", func() {
			player.Call("/member/openMemberLovePanel", request.OpenMemberLovePanelRequest{
				MemberId: 1, MemberLovePanelId: 1001, MemberLovePanelCellIds: generic.Array[int32]{Slice: []int32{1001, 1002}},
			}, nil)
		}, firstChallenge + "500201:6, 500202:24, 500204:2, 500601:2, 500602:2, 500603:2, 500604:1, 500605:1"},
		{"stories are reset", func() { player.Exec("UPDATE u_story_member SET is_new = 1") }, firstChallenge + "500201:6, 500202:24, 500204:2, 500601:2, 500602:2, 500603:2, 500605:1"},
		{"nothing", func() {}, firstChallenge + "500201:6, 500202:24, 500204:2, 500601:2, 500602:2, 500603:2, 500605:1"},
	} {
		step.action()
		goHome(player)
		if stored := cells(player); stored != step.stored {
			t.Errorf("%s:\nexpected %s\nstored   %s", step.name, step.stored, stored)
		}
	}
}

func TestLiveDoesNotRewriteTheBeginnerGoals(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	goHome(player)
	playLive(player) // the first one creates the missions that are not shown at home
	finish := startLive(player)
	live := countStatements(player.Server, func() { player.Call("/live/finish", finish, nil) })
	if live.total > 500 || live.cellWrites > 1 {
		t.Fatalf("too many statements for a finished live: %+v", live)
	}
	if home := countStatements(player.Server, func() { goHome(player) }); home.cellWrites != 0 {
		t.Fatalf("going home rewrote the beginner goals: %+v", home)
	}
}
