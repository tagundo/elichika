package event_test

import (
	"elichika/enum"
	"elichika/gamedata"
	"elichika/log"
	"elichika/serverstate"
	"elichika/tests/gametest"

	"bytes"
	"io"
	"testing"
	"time"
)

// Events are disabled by default, and almost every request asks for the active event.
func TestNoActiveEventIsRemembered(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gametest.UseEventState(t, nil, nil)
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
	gamedata.GamedataByLocale["en"].EventActive.GetEventValue()

	output := &bytes.Buffer{}
	log.SetOutput(output)
	defer log.SetOutput(io.Discard)
	for i := 0; i < 5; i++ {
		if event := gamedata.GamedataByLocale["en"].EventActive.GetActiveEvent(time.Now()); event != nil {
			t.Fatalf("there is no event: %+v", event)
		}
	}
	if lines := bytes.Count(output.Bytes(), []byte("event active")); lines != 0 {
		t.Fatalf("the event was read %d times again", lines)
	}

	// an event that starts later has to be found
	now := time.Now().Unix()
	started := serverstate.EventActive{
		EventId: marathonEventId, EventType: enum.EventType1Marathon,
		StartAt: now - 1000, ExpiredAt: now + 1000, ResultAt: now + 2000, EndAt: now + 3000,
	}
	gametest.UseEventState(t, []serverstate.EventActive{started}, nil)
	for language, data := range gamedata.GamedataByLocale {
		if event := data.EventActive.GetActiveEvent(time.Now()); event == nil || *event != started {
			t.Fatalf("%s: the active event is %+v", language, event)
		}
	}
}
