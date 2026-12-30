package event

import (
	"elichika/scheduled_task"
	"elichika/serverstate"
	"elichika/utils"

	"strings"
	"sync"

	"xorm.io/xorm"
)

// one change at a time
var changeMutex sync.Mutex

var isDirectEventChanging bool
var targetedEventId int32

// select the event directly instead of waiting for the scheduler, it starts at once
// while events are disabled the selected event is opened too, and nothing follows it
func ChangeEvent(eventId int32) {
	changeMutex.Lock()
	defer changeMutex.Unlock()
	isDirectEventChanging = true
	targetedEventId = eventId
	defer func() { isDirectEventChanging = false }()

	cancelPlannedEvent()
	continueEventChain() // there has to be a task to run
	scheduled_task.ForceRun(func(task serverstate.ScheduledTask) (bool, bool) {
		if task.TaskName == "event_marathon_start" {
			return true, true // run the task and then stop
		} else if task.TaskName == "event_mining_start" {
			return true, true // run the task and then stop
		}
		return strings.HasPrefix(task.TaskName, "event"), false // run the task if it's event related, to clean up existing events, then stop
	})
}

// Between two events the next one is already chosen, and its start is scheduled. Nobody has played it, so it's
// left out. Otherwise its start would be taken for the start of the selected event, which would never come.
// This is committed together with the next task that is added or run.
func cancelPlannedEvent() {
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		_, err = session.Table("s_scheduled_task").In("task_name", "event_marathon_start", "event_mining_start").
			Delete(&serverstate.ScheduledTask{})
	})
	utils.CheckErr(err)
}
