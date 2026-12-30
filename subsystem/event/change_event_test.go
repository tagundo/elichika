package event_test

import (
	"elichika/config"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverstate"
	"elichika/subsystem/event"
	"elichika/tests/gametest"

	"fmt"
	"testing"
	"time"
)

const marathonEventId = int32(30001)
const miningEventId = int32(31005)

// Events that start on the same day also publish their results at the same time.
func TestSwitchingEventsOnTheSameDay(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	period := "7_days"
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.EventAutoSchedulerPeriod = &period })
	gametest.UseEventState(t, nil, []serverstate.ScheduledTask{{TaskName: "event_auto_scheduler"}})

	event.ChangeEvent(marathonEventId)
	server.Exec("INSERT INTO u_event_marathon (user_id, event_master_id, event_point) VALUES (?, ?, ?)", 1001, marathonEventId, 5000)
	event.ChangeEvent(miningEventId)
	server.Exec("INSERT INTO u_event_mining (user_id, event_master_id, event_point) VALUES (?, ?, ?)", 1001, miningEventId, 5000)
	event.ChangeEvent(marathonEventId)

	for _, trigger := range []int32{enum.InfoTriggerTypeEventMarathonShowResult, enum.InfoTriggerTypeEventMiningShowResult} {
		// starting the marathon event again clears its own result
		want := 1
		if trigger == enum.InfoTriggerTypeEventMarathonShowResult {
			want = 0
		}
		if got := server.Count("u_info_trigger_basic", "user_id = 1001 AND info_trigger_type = ?", trigger); got != want {
			t.Fatalf("trigger type %d: %d rows, want %d", trigger, got, want)
		}
	}
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
}

// In the pause between two events the next one is already chosen, and its start is scheduled. After a
// selected event, which starts at any time of the day, the pause can be almost a day long.
func TestSelectingAnEventInThePauseBetweenEvents(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	useEventPeriod(t, "7_days")
	start := time.Now().Unix() + 3600
	next := serverstate.EventActive{
		EventId: marathonEventId, EventType: enum.EventType1Marathon,
		StartAt: start, ExpiredAt: start + 1000, ResultAt: start + 2000, EndAt: start + 3000,
	}
	for _, selected := range []int32{miningEventId, marathonEventId} {
		gametest.UseEventState(t, []serverstate.EventActive{next},
			[]serverstate.ScheduledTask{{Time: start, TaskName: "event_marathon_start", Params: fmt.Sprint(marathonEventId)}})
		event.ChangeEvent(selected)
		requireRunningEvent(t, selected)
		if tasks := gametest.ScheduledTasks(t); len(tasks) != 1 {
			t.Fatal("only the result of the selected event may be scheduled: ", tasks)
		}
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if active := gamedata.Instance.EventActive.GetEventValue(); active == nil || active.EventId != selected {
			t.Fatalf("the selected event was replaced: %+v", active)
		}
	}
}
