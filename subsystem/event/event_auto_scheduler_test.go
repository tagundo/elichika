package event_test

import (
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverstate"
	"elichika/subsystem/event"
	"elichika/tests/gametest"

	"fmt"
	"testing"
	"time"

	"xorm.io/xorm"
)

func endedEvent() serverstate.EventActive {
	end := time.Now().Unix() - 10*24*3600
	return serverstate.EventActive{
		EventId: marathonEventId, EventType: enum.EventType1Marathon,
		StartAt: end - 7*24*3600, ExpiredAt: end - 24*3600, ResultAt: end - 23*3600, EndAt: end,
	}
}

func TestStoppedEventChainStartsAgain(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	ended := endedEvent()
	// the task that a server start adds if nothing is scheduled
	starter := []serverstate.ScheduledTask{{TaskName: "event_auto_scheduler"}}

	t.Run("server start", func(t *testing.T) {
		useEventPeriod(t, "7_days")
		gametest.UseEventState(t, []serverstate.EventActive{ended}, starter)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		requireRunningEvent(t, gamedata.Instance.EventAvailable.GetNextEvent(&ended))
	})
	t.Run("event scheduler page", func(t *testing.T) {
		useEventPeriod(t, "7_days")
		gametest.UseEventState(t, []serverstate.EventActive{ended}, nil)
		event.ScheduleEvent(miningEventId)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		requireRunningEvent(t, miningEventId)
	})
	t.Run("event selector page", func(t *testing.T) {
		useEventPeriod(t, "7_days")
		gametest.UseEventState(t, []serverstate.EventActive{ended}, nil)
		event.ChangeEvent(miningEventId)
		requireRunningEvent(t, miningEventId)
	})
	t.Run("running event is kept", func(t *testing.T) {
		useEventPeriod(t, "7_days")
		running := ended
		running.EndAt = time.Now().Unix() + 1000
		gametest.UseEventState(t, []serverstate.EventActive{running}, starter)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if active := gamedata.Instance.EventActive.GetEventValue(); active == nil || *active != running {
			t.Fatalf("the running event was replaced: %+v", active)
		}
	})
	t.Run("running event without tasks", func(t *testing.T) {
		useEventPeriod(t, "7_days")
		running := ended
		running.EndAt = time.Now().Unix() + 1000
		gametest.UseEventState(t, []serverstate.EventActive{running}, nil)
		event.ScheduleEvent(miningEventId)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if active := gamedata.Instance.EventActive.GetEventValue(); active == nil || *active != running {
			t.Fatalf("the running event was replaced: %+v", active)
		}
		// the scheduled event has to start after this one
		if tasks := gametest.ScheduledTasks(t); len(tasks) != 1 || tasks[0] != "event_auto_scheduler" {
			t.Fatal("nothing will start the next event: ", tasks)
		}
		tasks := []serverstate.ScheduledTask{}
		serverstate.Database.Do(func(session *xorm.Session) {
			if err := session.Table("s_scheduled_task").Find(&tasks); err != nil {
				t.Error(err)
			}
		})
		if tasks[0].Time != running.EndAt+1 {
			t.Fatalf("the next event is not started when this one ends: %+v", tasks)
		}
	})
	t.Run("events are disabled during an event", func(t *testing.T) {
		useEventPeriod(t, "disabled")
		now := time.Now().Unix()
		running := serverstate.EventActive{
			EventId: marathonEventId, EventType: enum.EventType1Marathon,
			StartAt: now - 1000, ExpiredAt: now + 1000, ResultAt: now + 2000, EndAt: now + 3000,
		}
		gametest.UseEventState(t, []serverstate.EventActive{running},
			[]serverstate.ScheduledTask{{Time: running.ResultAt, TaskName: "event_marathon_result", Params: fmt.Sprint(marathonEventId)}})
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		requireRunningEvent(t, marathonEventId)
	})
	t.Run("events are disabled", func(t *testing.T) {
		useEventPeriod(t, "disabled")
		gametest.UseEventState(t, []serverstate.EventActive{ended}, nil)
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if active := gamedata.Instance.EventActive.GetEventValue(); active == nil || *active != ended || len(gametest.ScheduledTasks(t)) != 0 {
			t.Fatalf("an event was started: %+v", active)
		}
		event.ChangeEvent(miningEventId)
		requireRunningEvent(t, miningEventId)
		// nothing follows the selected event
		over := *gamedata.Instance.EventActive.GetEventValue()
		length := over.EndAt - over.StartAt + 10
		over.StartAt, over.ExpiredAt, over.ResultAt, over.EndAt = over.StartAt-length, over.ExpiredAt-length, over.ResultAt-length, over.EndAt-length
		gametest.UseEventState(t, []serverstate.EventActive{over}, []serverstate.ScheduledTask{{TaskName: "event_auto_scheduler"}})
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		if active := gamedata.Instance.EventActive.GetEventValue(); active == nil || *active != over || len(gametest.ScheduledTasks(t)) != 0 {
			t.Fatalf("another event was started: %+v", active)
		}
	})
}

// The usual start is at 15:00. Counted from the day before, an event of one day that was selected before 15:00 was already over.
func TestSelectedEventStartsAtOnce(t *testing.T) {
	gametest.NewServer(t)
	for _, period := range []string{"1_day", "7_days", "disabled"} {
		t.Run(period, func(t *testing.T) {
			useEventPeriod(t, period)
			gametest.UseEventState(t, nil, nil)
			before := time.Now().Unix()
			event.ChangeEvent(marathonEventId)
			active := gamedata.Instance.EventActive.GetEventValue()
			if active == nil || active.EventId != marathonEventId || active.StartAt < before || active.StartAt > time.Now().Unix() {
				t.Fatalf("the selected event did not start at once: %+v", active)
			}
			if active.ExpiredAt-active.StartAt < 20*60*60 {
				t.Fatalf("the selected event is too short: %+v", active)
			}
		})
	}
}
