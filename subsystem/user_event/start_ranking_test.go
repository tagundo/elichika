package user_event_test

import (
	"elichika/subsystem/user_event/marathon"
	"elichika/subsystem/user_event/mining"
	"elichika/tests/gametest"

	"testing"
)

// A player can open the event page after one event ended and before the next one is started.
func TestRestartedEventHasAnEmptyRanking(t *testing.T) {
	const marathonEventId, miningEventId = int32(30001), int32(31005)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	server.Exec("INSERT INTO u_event_marathon (user_id, event_master_id, event_point) VALUES (1001, ?, 5000)", marathonEventId)
	server.Exec("INSERT INTO u_event_mining (user_id, event_master_id, event_point) VALUES (1001, ?, 5000)", miningEventId)
	marathon.ResetRanking()
	mining.ResetPointRanking()

	session := player.Session()
	defer session.Close()
	ranked := func() (int, int) {
		return len(marathon.GetRanking(session.Db, marathonEventId).GetRange(1, 100)),
			len(mining.GetPointRanking(session.Db, miningEventId).GetRange(1, 100))
	}
	if inMarathon, inMining := ranked(); inMarathon != 1 || inMining != 1 {
		t.Fatal("the points of the last event are not in the rankings")
	}
	marathon.StartEventMarathon(session.Db, marathonEventId)
	mining.StartEventMining(session.Db, miningEventId)
	if inMarathon, inMining := ranked(); inMarathon != 0 || inMining != 0 {
		t.Fatalf("the events start with %d and %d ranked players", inMarathon, inMining)
	}
}
