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

func useEventPeriod(t *testing.T, period string) {
	t.Helper()
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.EventAutoSchedulerPeriod = &period })
}

// requireRunningEvent checks that points can be earned in the event right now
func requireRunningEvent(t *testing.T, eventId int32) {
	t.Helper()
	now := time.Now().Unix()
	active := gamedata.Instance.EventActive.GetActiveEventUnix(now)
	if active == nil || active.EventId != eventId || active.ExpiredAt <= now {
		t.Fatalf("event %d is not running: %+v", eventId, active)
	}
}

// Such a row was written for an event frequency that does not exist.
func TestActiveEventWithImpossibleTimes(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	useEventPeriod(t, "7_days")
	at := time.Now().Unix() - 1000
	for _, broken := range []struct {
		eventId, eventType int32
		startTask          string
	}{
		{marathonEventId, enum.EventType1Marathon, "event_marathon_start"},
		{miningEventId, enum.EventType1Mining, "event_mining_start"},
	} {
		gametest.UseEventState(t, []serverstate.EventActive{{
			EventId: broken.eventId, EventType: broken.eventType, StartAt: at, ExpiredAt: at, ResultAt: at, EndAt: at,
		}}, []serverstate.ScheduledTask{{Time: at, TaskName: broken.startTask, Params: fmt.Sprint(broken.eventId)}})

		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if tasks := gametest.ScheduledTasks(t); len(tasks) != 0 {
			t.Fatal("the broken event blocks the scheduled tasks: ", tasks)
		}
		event.ScheduleEvent(broken.eventId)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		requireRunningEvent(t, broken.eventId)
	}
}
