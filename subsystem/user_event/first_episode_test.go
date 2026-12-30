package user_event_test

import (
	"elichika/client"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverstate"
	"elichika/subsystem/user_event/marathon"
	"elichika/subsystem/user_event/mining"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

const marathonEventId = int32(30001)

// this event ranks the 5 best clears of 3 songs, the others only 3 clears
const miningEventId = int32(31005)

// runningEvent is an event that was started 1000 seconds ago
func runningEvent(eventId, eventType int32) serverstate.EventActive {
	now := time.Now().Unix()
	return serverstate.EventActive{
		EventId: eventId, EventType: eventType,
		StartAt: now - 1000, ExpiredAt: now + 1000, ResultAt: now + 2000, EndAt: now + 3000,
	}
}

func TestFirstEpisodeStaysInTheEventStoryList(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	for _, event := range []struct {
		eventId, eventType int32
		addPoint           func(*userdata.Session, int32, *client.LiveResultActiveEvent)
	}{
		{marathonEventId, enum.EventType1Marathon, marathon.AddEventPoint},
		{miningEventId, enum.EventType1Mining, mining.AddEventPoint},
	} {
		gametest.UseEventState(t, []serverstate.EventActive{runningEvent(event.eventId, event.eventType)}, nil)
		userdata.ResetRankings()
		episodes := map[int32]int32{}
		for _, story := range gamedata.Instance.EventStory {
			if story.EventMasterId == event.eventId {
				episodes[story.StoryNumber] = story.StoryEventId
			}
		}
		server.Exec("DELETE FROM u_story_event_history")
		play := func(points int32) client.LiveResultActiveEvent {
			result := client.LiveResultActiveEvent{}
			player.Update(func(session *userdata.Session) { event.addPoint(session, points, &result) })
			return result
		}
		requireEpisodes := func(numbers ...int32) {
			t.Helper()
			for _, number := range numbers {
				if rows := server.Count("u_story_event_history", "user_id = 1001 AND story_event_id = ?", episodes[number]); rows != 1 {
					t.Fatalf("event %d: episode %d is %d times in the list", event.eventId, number, rows)
				}
			}
			if rows := server.Count("u_story_event_history", "user_id = 1001"); rows != len(numbers) {
				t.Fatalf("event %d: %d episodes are in the list, want %v", event.eventId, rows, numbers)
			}
		}

		if result := play(1); result.OpenedEventStory.HasValue {
			t.Fatalf("event %d: the first episode was already open", event.eventId)
		}
		requireEpisodes(1)
		if result := play(2000); !result.OpenedEventStory.HasValue {
			t.Fatalf("event %d: the second episode was not announced", event.eventId)
		}
		requireEpisodes(1, 2)
	}
}
