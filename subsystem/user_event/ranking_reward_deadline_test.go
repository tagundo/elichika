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
	"time"
)

// The rewards are sent with the first request after the result time, which can be long after it.
func TestRankingRewardsExpire30DaysAfterTheyWereSent(t *testing.T) {
	const day = int64(24 * 60 * 60)
	for _, test := range []struct {
		eventId, eventType int32
		task               string
		routes             []int32
	}{
		{marathonEventId, enum.EventType1Marathon, "event_marathon_result", []int32{enum.PresentRouteTypeEventMarathonRankingReward}},
		{miningEventId, enum.EventType1Mining, "event_mining_result", []int32{
			enum.PresentRouteTypeEventMiningPointRankingReward, enum.PresentRouteTypeEventMiningVoltageRankingReward}},
	} {
		t.Run(test.task, func(t *testing.T) {
			server := gametest.NewServer(t)
			player := server.NewPlayer(1001, "en")
			event := runningEvent(test.eventId, test.eventType)
			event.StartAt -= 50 * day
			event.ExpiredAt, event.ResultAt = event.StartAt+100, event.StartAt+200 // the server was off for 50 days
			liveId := gamedata.Instance.EventMining[miningEventId].TopStatus.EventMiningCompetitionMasterRows.Slice[0].LiveId
			server.Exec("INSERT INTO u_event_marathon (user_id, event_master_id, event_point) VALUES (1001, ?, 5000)", marathonEventId)
			server.Exec("INSERT INTO u_event_mining (user_id, event_master_id, event_point) VALUES (1001, ?, 5000)", miningEventId)
			server.Exec("INSERT INTO u_event_mining_music_best_score (user_id, live_id, live_difficulty_id, score) VALUES (1001, ?, 1, 1000)", liveId)
			userdata.ResetRankings()
			gametest.UseEventState(t, []serverstate.EventActive{event},
				[]serverstate.ScheduledTask{{Time: event.ResultAt, TaskName: test.task, Params: fmt.Sprint(test.eventId)}})

			before := time.Now().Unix()
			presents := response.FetchPresentResponse{}
			player.Call("/present/fetch", nil, &presents)
			after := time.Now().Unix()
			for _, route := range test.routes {
				rewards, titles := 0, 0
				for _, present := range presents.PresentItems.Slice {
					if present.PresentRouteType != route {
						continue
					}
					if present.Content.ContentType == enum.ContentTypeEmblem {
						titles++
						if present.ExpiredAt.HasValue {
							t.Fatalf("route %d: the title of the event expires", route)
						}
						continue
					}
					rewards++
					if deadline := present.ExpiredAt.Value; deadline < before+30*day || deadline > after+30*day {
						t.Fatalf("route %d: the reward expires %d days from now", route, (deadline-after)/day)
					}
				}
				if rewards == 0 || titles == 0 {
					t.Fatalf("route %d: there are %d rewards and %d titles", route, rewards, titles)
				}
			}
		})
	}
}
