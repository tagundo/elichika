package scheduled_task

import (
	"elichika/log"
	"elichika/serverstate"
	"elichika/userdata/database"
	"elichika/utils"

	"fmt"
	"sync"
	"time"

	"xorm.io/xorm"
)

// this module handle scheduled server sided tasks
// for example:
// - cleaning up outdated data
// - start / end event period
// - pay out rewards
// - other things
// because the server might not be up all the time, the tasks are actually handled in the following manner:
// - tasks are processed "occasionally":
//   - for now, everytime a proper request come in, we try to process tasks
//   - but we can also add server startup or regular interval or whatever
//
// - everytime tasks are processed, they are done from earliest to latest, if their timestamp is not exceeding the current timestamp
// - scheduled tasks happening at the same time are ordered by priority:
//   - lower priority number is processed first
//
// - if the schedule tasks have the same time and priority, then the order are not guaranteed
// - scheduled tasks are allowed to spawn new scheduled tasks:
//   - this can allow for repeating tasks
//   - or lead to multistage tasks.
//
// - scheduled tasks also take a string params, allowing for stuffs
type ScheduledTask = serverstate.ScheduledTask

// the general task take a session to the user database
type TaskHandler = func(*xorm.Session, ScheduledTask)

var taskHandlers = map[string]TaskHandler{}

func AddScheduledTaskHandler(taskName string, handler TaskHandler) {
	_, exist := taskHandlers[taskName]
	if exist {
		log.Panic(fmt.Sprint("task already has handler: ", taskName))
	}
	taskHandlers[taskName] = handler
}

func AddScheduledTask(scheduledTask ScheduledTask) {
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		_, err = session.Table("s_scheduled_task").Insert(scheduledTask)
		if err != nil {
			return
		}
		err = session.Commit()
		if err != nil {
			return
		}
		err = session.Begin()
	})
	utils.CheckErr(err)
}

func HandleScheduledTasks(userdata_db *xorm.Session, currentTime time.Time) {
	for {
		run, failed := handleNextTask(userdata_db, currentTime)
		if !run {
			return
		}
		// the task was committed or rolled back, so the caller's transaction has to start again
		err := userdata_db.Begin()
		utils.CheckErr(err)
		if failed {
			// the task is still there and will be tried again with the next request
			return
		}
	}
}

// taskMutex keeps a committed task from running again before it is removed.
// The userdata connection is always taken first, so while this mutex is held
// nothing may wait for a new userdata transaction.
var taskMutex sync.Mutex

// forcedRuns is the number of ForceRun calls that are still working, guarded by taskMutex.
// Requests leave the tasks alone during that time. The forced tasks make other tasks due, and
// ForceRun would miss the one it has to stop at if a request ran it in between.
var forcedRuns int

func changeForcedRuns(change int) {
	taskMutex.Lock()
	defer taskMutex.Unlock()
	forcedRuns += change
}

// forget what a failed task did to the server state
func rollbackServerstate() {
	serverstate.Database.Do(func(session *xorm.Session) {
		session.Rollback()
		session.Begin()
	})
}

// run the first due task, return whether there was one and whether it failed
func handleNextTask(userdata_db *xorm.Session, currentTime time.Time) (run bool, failed bool) {
	taskMutex.Lock()
	defer taskMutex.Unlock()
	if forcedRuns > 0 {
		return false, false
	}
	tasks := []ScheduledTask{}
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		err = session.Table("s_scheduled_task").OrderBy("time, priority").Limit(1).Find(&tasks)
	})
	utils.CheckErr(err)
	if len(tasks) == 0 || (tasks[0].Time > currentTime.Unix()) {
		return false, false
	}
	defer func() {
		// a task that fails must not take down every request from here on
		if err := recover(); err != nil {
			log.Println("Warning: scheduled task failed: ", tasks[0], err)
			userdata_db.Rollback()
			rollbackServerstate()
			run, failed = true, true
		}
	}()
	runTask(userdata_db, tasks[0])
	return true, false
}

// Run a task and remove it. What the task did to the user data is committed here,
// it must not depend on the request that happened to come in when the task was due:
// that request can still fail or have nothing to save.
// The task is only removed after that, so it is run again if the server stops in between.
func runTask(userdata_db *xorm.Session, task ScheduledTask) {
	handler, exist := taskHandlers[task.TaskName]
	if !exist {
		log.Println("Warning: Ignored task with no handler: ", task.TaskName)
	} else {
		handler(userdata_db, task)
	}
	utils.CheckErr(userdata_db.Commit())
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		_, err = session.Table("s_scheduled_task").Where("time = ? AND task_name = ? AND priority = ? AND params = ?",
			task.Time, task.TaskName, task.Priority, task.Params).Delete(&ScheduledTask{})
		if err == nil {
			err = session.Commit()
		}
		if err == nil {
			err = session.Begin()
		}
	})
	utils.CheckErr(err)
}

// repeatedly select the tasks, check them, and run them if necessary
// this is useful to clear out some tasks early
// for each iteration, select at most 1 task to do and then continue to the next iteration
// - the check function should return whether a task should be run or not
// - it should also return if the force run should be terminated or not
// - if no task is run, then the termination happens anyway
// - note that if a task is run, then it is run first, then termination happen, if signified

func ForceRun(check func(ScheduledTask) (bool, bool)) {
	changeForcedRuns(1)
	defer changeForcedRuns(-1)
	userdata_db := database.Engine.NewSession()
	// closing without a commit is a rollback, so a task that fails leaves nothing behind
	defer userdata_db.Close()
	for {
		// each task has one transaction, it also keeps the players' requests out
		// while a task uses the rankings that are kept in memory
		err := userdata_db.Begin()
		utils.CheckErr(err)
		run, terminate := forceNextTask(userdata_db, check)
		if terminate || !run {
			return
		}
	}
}

func forceNextTask(userdata_db *xorm.Session, check func(ScheduledTask) (bool, bool)) (bool, bool) {
	taskMutex.Lock()
	defer taskMutex.Unlock()
	defer func() {
		if err := recover(); err != nil {
			rollbackServerstate()
			panic(err) // whoever forced the task has to know
		}
	}()
	tasks := []ScheduledTask{}
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		err = session.Table("s_scheduled_task").OrderBy("time, priority").Find(&tasks)
	})
	utils.CheckErr(err)
	for _, task := range tasks {
		run, terminate := check(task)
		if run {
			runTask(userdata_db, task)
		}
		if run || terminate {
			// the tasks are fetched again for the next one, as some might have been added
			return run, terminate
		}
	}
	return false, true
}
