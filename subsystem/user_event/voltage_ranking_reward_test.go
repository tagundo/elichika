package user_event_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverstate"
	"elichika/tests/gametest"
	"elichika/userdata"

	"fmt"
	"testing"
)

func TestVoltageRankingRewardsNameTheVoltageRank(t *testing.T) {
	server := gametest.NewServer(t)
	event := runningEvent(miningEventId, enum.EventType1Mining)
	event.ExpiredAt, event.ResultAt = event.StartAt+100, event.StartAt+200
	gametest.UseEventState(t, []serverstate.EventActive{event}, nil)
	liveId := gamedata.Instance.EventMining[miningEventId].TopStatus.EventMiningCompetitionMasterRows.Slice[0].LiveId
	// more points for one of them, more voltage for the other one
	for userId, scores := range map[int32]struct{ points, voltage int32 }{1001: {5000, 1000000}, 1002: {4000, 2000000}} {
		server.NewPlayer(userId, "en")
		server.Exec("INSERT INTO u_event_mining (user_id, event_master_id, event_point) VALUES (?, ?, ?)", userId, miningEventId, scores.points)
		server.Exec("INSERT INTO u_event_mining_music_best_score (user_id, live_id, live_difficulty_id, score) VALUES (?, ?, ?, ?)", userId, liveId, 1, scores.voltage)
	}
	userdata.ResetRankings()
	gametest.UseEventState(t, []serverstate.EventActive{event},
		[]serverstate.ScheduledTask{{Time: event.ResultAt, TaskName: "event_mining_result", Params: fmt.Sprint(miningEventId)}})

	for userId, ranks := range map[int32]map[int32]string{
		1001: {enum.PresentRouteTypeEventMiningPointRankingReward: "1", enum.PresentRouteTypeEventMiningVoltageRankingReward: "2"},
		1002: {enum.PresentRouteTypeEventMiningPointRankingReward: "2", enum.PresentRouteTypeEventMiningVoltageRankingReward: "1"},
	} {
		presents := response.FetchPresentResponse{}
		server.Player(userId, "en").Call("/present/fetch", nil, &presents)
		for route, rank := range ranks {
			rewards := 0
			for _, present := range presents.PresentItems.Slice {
				if present.PresentRouteType != route {
					continue
				}
				rewards++
				if present.ParamClient.Value != rank {
					t.Fatalf("user %d: route %d says rank %q, want %q", userId, route, present.ParamClient.Value, rank)
				}
			}
			if rewards == 0 {
				t.Fatalf("user %d has no reward of route %d", userId, route)
			}
		}
	}
}
