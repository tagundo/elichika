package scheduled_task_test

import (
	"elichika/client"
	"elichika/enum"
	"elichika/scheduled_task"
	"elichika/serverstate"
	"elichika/tests/gametest"
	"elichika/userdata"

	"fmt"
	"slices"
	"sync"
	"testing"
	"time"

	"xorm.io/xorm"
)

const marathonEventId = int32(30001)

func addMarathonPoints(server *gametest.Server, userId, points int32) {
	server.T.Helper()
	server.Exec("INSERT INTO u_event_marathon (user_id, event_master_id, event_point) VALUES (?, ?, ?)", userId, marathonEventId, points)
}

func dueMarathonResult(t *testing.T) {
	t.Helper()
	now := time.Now().Unix()
	gametest.UseEventState(t, []serverstate.EventActive{{
		EventId: marathonEventId, EventType: enum.EventType1Marathon,
		StartAt: now - 10000, ExpiredAt: now - 2000, ResultAt: now - 1000, EndAt: now + 10000,
	}}, []serverstate.ScheduledTask{{Time: now - 1000, TaskName: "event_marathon_result", Params: fmt.Sprint(marathonEventId)}})
}

// The request that comes in first after the result time can be one that saves nothing.
func TestEventRewardsAreKeptWhenTheRequestIsNotCommitted(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	addMarathonPoints(server, 1001, 5000)
	dueMarathonResult(t)

	session := player.Session()
	session.UserStatus.Rank = 1
	session.Close() // no Finalize: a login page, an export or a request that failed

	rewards := server.Count("u_present_item", "user_id = 1001 AND present_route_type = ?", enum.PresentRouteTypeEventMarathonRankingReward)
	if rewards == 0 {
		t.Fatal("the ranking rewards were lost with the request")
	}
	if server.Count("u_info_trigger_basic", "user_id = 1001 AND info_trigger_type = ?", enum.InfoTriggerTypeEventMarathonShowResult) != 1 {
		t.Fatal("the result screen was lost with the request")
	}
	if tasks := gametest.ScheduledTasks(t); !slices.Equal(tasks, []string{"event_marathon_end"}) {
		t.Fatal("unexpected tasks: ", tasks)
	}
	if server.Count("u_status", "user_id = 1001 AND rank = 1") != 0 {
		t.Fatal("the request itself must still be rolled back")
	}
	player.Update(func(*userdata.Session) {})
	if again := server.Count("u_present_item", "user_id = 1001 AND present_route_type = ?", enum.PresentRouteTypeEventMarathonRankingReward); again != rewards {
		t.Fatalf("rewards were paid again: %d, then %d", rewards, again)
	}
}

// Each of these tasks makes the next one due, like the tasks that end one event and start another.
const forcedTasks = 40

func init() {
	scheduled_task.AddScheduledTaskHandler("event_test_chain", func(db *xorm.Session, task scheduled_task.ScheduledTask) {
		number := task.Priority + 1
		if number < forcedTasks {
			scheduled_task.AddScheduledTask(scheduled_task.ScheduledTask{Time: 1, TaskName: task.TaskName, Priority: number})
		}
	})
}

func TestRequestsLeaveTheTasksToAForcedRun(t *testing.T) {
	server := gametest.NewServer(t)
	stop := make(chan struct{})
	finished := sync.WaitGroup{}
	for userId := int32(1001); userId <= 1002; userId++ {
		player := server.NewPlayer(userId, "en")
		finished.Add(1)
		go func() {
			defer finished.Done()
			for {
				select {
				case <-stop:
					return
				default:
					session := player.Session()
					session.Close()
				}
			}
		}()
	}
	defer finished.Wait()
	defer close(stop)

	gametest.UseEventState(t, nil, []serverstate.ScheduledTask{{Time: time.Now().Unix() + 1000, TaskName: "event_test_chain"}})
	forced := 0
	scheduled_task.ForceRun(func(task serverstate.ScheduledTask) (bool, bool) {
		forced++
		return true, task.Priority == forcedTasks-1
	})
	if forced != forcedTasks {
		t.Fatalf("%d of %d tasks were run by the forced run", forced, forcedTasks)
	}
}

// failingTask writes to the user data and then fails while fail is true
var fail bool

func init() {
	scheduled_task.AddScheduledTaskHandler("event_test_failing", func(db *xorm.Session, task scheduled_task.ScheduledTask) {
		if _, err := db.Exec("UPDATE u_status SET free_sns_coin = free_sns_coin + 1"); err != nil {
			panic(err)
		}
		if fail {
			panic("test failure")
		}
	})
}

func gems(t *testing.T, server *gametest.Server) int {
	t.Helper()
	status := client.UserStatus{}
	if _, err := server.Engine.Table("u_status").Get(&status); err != nil {
		t.Fatal(err)
	}
	return int(status.FreeSnsCoin)
}

func TestFailingTaskDoesNotBlockRequestsAndIsRetried(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	before := gems(t, server)
	gametest.UseEventState(t, nil, []serverstate.ScheduledTask{{Time: 1, TaskName: "event_test_failing"}})
	fail = true
	for i := 0; i < 2; i++ {
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
	}
	if gems(t, server) != before || len(gametest.ScheduledTasks(t)) != 1 {
		t.Fatal("a failed task must leave nothing behind and stay scheduled")
	}
	fail = false
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
	if gems(t, server) != before+1 || len(gametest.ScheduledTasks(t)) != 0 {
		t.Fatal("the task was not run once it could succeed")
	}
}

func TestForcedTaskIsRolledBackWhenItFails(t *testing.T) {
	server := gametest.NewServer(t)
	server.NewPlayer(1001, "en")
	before := gems(t, server)
	gametest.UseEventState(t, nil, []serverstate.ScheduledTask{{Time: time.Now().Unix() + 1000, TaskName: "event_test_failing"}})
	run := func() (failed bool) {
		defer func() { failed = recover() != nil }()
		scheduled_task.ForceRun(func(serverstate.ScheduledTask) (bool, bool) { return true, false })
		return
	}
	fail = true
	if !run() || !run() {
		t.Fatal("the admin must see that the change failed")
	}
	if gems(t, server) != before {
		t.Fatal("a failed event change left its changes behind")
	}
	fail = false
	if run() || gems(t, server) != before+1 {
		t.Fatal("the change must work once after the failures")
	}
}
