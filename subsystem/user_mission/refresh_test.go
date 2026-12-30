package user_mission_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_mission"
	"elichika/tests/gametest"
	"elichika/userdata"

	"context"
	"fmt"
	"reflect"
	"slices"
	"strings"
	"testing"

	"xorm.io/xorm/contexts"
)

const (
	// the second one is unlocked by the first one and continues its count
	clearLives500  = int32(301400001)
	clearLives1000 = int32(301400002)
	dailyLesson    = int32(100000149)
)

var missionTables = []string{"u_mission", "u_daily_mission", "u_weekly_mission"}

// statementCounter counts the SQL statements of a server from the moment it is added
type statementCounter struct {
	total, missionWrites int
}

func (counter *statementCounter) BeforeProcess(hook *contexts.ContextHook) (context.Context, error) {
	counter.total++
	if strings.Contains(hook.SQL, "_mission") && !strings.HasPrefix(hook.SQL, "SELECT") {
		counter.missionWrites++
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

// goHome returns the number on the mission button
func goHome(player *gametest.Player) int32 {
	player.T.Helper()
	req := request.FetchBootstrapRequest{}
	req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeNewBadge)
	resp := response.FetchBootstrapResponse{}
	player.Call("/bootstrap/fetchBootstrap", req, &resp)
	return resp.FetchBootstrapNewBadgeResponse.Value.UnreceivedMission
}

// fetchMissions returns the missions in the response, ready to be compared
func fetchMissions(player *gametest.Player) response.FetchMissionResponse {
	player.T.Helper()
	resp := response.FetchMissionResponse{}
	player.Call("/mission/fetchMission", nil, &resp)
	slices.Sort(resp.MissionMasterIdList.Slice) // sent in a random order
	resp.UserModel.UserStatus.BootstrapSifidCheckAt = 0
	return resp
}

func storedMissions(player *gametest.Player) map[string][]map[string]string {
	player.T.Helper()
	result := map[string][]map[string]string{}
	for _, table := range missionTables {
		rows, err := player.Engine.QueryString(fmt.Sprintf("SELECT * FROM %s WHERE user_id = %d ORDER BY mission_m_id", table, player.UserId))
		if err != nil || len(rows) == 0 {
			player.T.Fatalf("no rows in %s: %v", table, err)
		}
		result[table] = rows
	}
	return result
}

func addProgress(player *gametest.Player, conditionType, count int32) {
	player.T.Helper()
	player.Update(func(session *userdata.Session) {
		user_mission.UpdateProgress(session, conditionType, nil, nil, user_mission.AddProgressHandler, count)
	})
}

func receiveRewards(player *gametest.Player, missionIds ...int32) {
	player.T.Helper()
	player.Call("/mission/receiveReward", request.MissionRewardRequest{MissionIds: generic.Array[int32]{Slice: missionIds}}, nil)
}

func newMissionPlayer(t *testing.T) *gametest.Player {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	goHome(player)
	player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	addProgress(player, enum.MissionClearConditionTypeCountClearedLive, 600)
	addProgress(player, enum.MissionClearConditionTypeCountLesson, 1)
	receiveRewards(player, clearLives500)
	return player
}

func TestHomeRefreshDoesNotRewriteMissions(t *testing.T) {
	player := newMissionPlayer(t)
	badge := goHome(player)
	stored, shown := storedMissions(player), fetchMissions(player)
	if badge == 0 || shown.MissionMasterIdList.Size() < 500 {
		t.Fatalf("badge %d, %d missions", badge, shown.MissionMasterIdList.Size())
	}

	count := countStatements(player.Server, func() {
		if again := goHome(player); again != badge {
			t.Errorf("the badge went from %d to %d", badge, again)
		}
	})
	if count.missionWrites != 0 || count.total > 400 {
		t.Errorf("too many statements for a home refresh: %+v", count)
	}
	count = countStatements(player.Server, func() {
		if again := fetchMissions(player); !reflect.DeepEqual(shown, again) {
			t.Error("the response changed without a reason")
		}
	})
	if count.missionWrites != 0 {
		t.Errorf("showing the missions rewrote them: %+v", count)
	}
	if again := storedMissions(player); !reflect.DeepEqual(stored, again) {
		t.Error("the stored missions changed without a reason")
	}
}

func TestChangedMissionsAreStillStored(t *testing.T) {
	player := newMissionPlayer(t)
	expect := func(table string, missionId, count int32, isCleared bool) {
		t.Helper()
		if player.Count(table, "user_id = ? AND mission_m_id = ? AND mission_count = ? AND is_cleared = ?", player.UserId, missionId, count, isCleared) != 1 {
			t.Errorf("mission %d is not stored with count %d, cleared %v", missionId, count, isCleared)
		}
	}
	missions := fetchMissions(player)
	mission, exist := missions.UserModel.UserMissionByMissionId.Get(clearLives1000)
	if !exist || mission.MissionCount != 600 || mission.IsCleared {
		t.Fatalf("the unlocked mission did not keep the count: %+v", mission)
	}
	expect("u_mission", clearLives500, 600, true)
	expect("u_mission", clearLives1000, 600, false)
	addProgress(player, enum.MissionClearConditionTypeCountClearedLive, 400)
	expect("u_mission", clearLives1000, 1000, true)

	expect("u_daily_mission", dailyLesson, 1, true)
	player.Exec("UPDATE u_daily_mission SET cleared_expired_at = '1' WHERE mission_m_id = ?", dailyLesson)
	goHome(player) // the next day
	expect("u_daily_mission", dailyLesson, 1, false)
	if player.Count("u_daily_mission", "mission_m_id = ? AND mission_start_count = 1 AND is_new = 1", dailyLesson) != 1 {
		t.Error("the daily mission did not start again")
	}

	// a mission that the player can not have at the moment is not shown, but its row is kept
	player.Exec("UPDATE u_mission SET is_received_reward = 0 WHERE mission_m_id = ?", clearLives500)
	missions = fetchMissions(player)
	if missions.UserModel.UserMissionByMissionId.Has(clearLives1000) || slices.Contains(missions.MissionMasterIdList.Slice, clearLives1000) {
		t.Error("a locked mission is shown")
	}
	expect("u_mission", clearLives1000, 1000, true)
}
