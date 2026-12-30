package serverstate

import (
	"path/filepath"
	"testing"

	"xorm.io/xorm"
)

// the rows of a server state that is in use
var existingRows = map[string]string{
	"s_event_active":    "INSERT INTO s_event_active VALUES (30001, 1, 11, 12, 13, 14)",
	"s_event_scheduled": "INSERT INTO s_event_scheduled VALUES (30002)",
	"s_scheduled_task":  "INSERT INTO s_scheduled_task VALUES (99, 'event_marathon_end', 5, '30001')",
}

func useDatabase(t *testing.T) {
	t.Helper()
	savedEngine, savedReset := engine, resetServer
	connection, err := xorm.NewEngine("sqlite", filepath.Join(t.TempDir(), "serverstate.db"))
	if err != nil {
		t.Fatal(err)
	}
	engine, resetServer = connection, false
	t.Cleanup(func() {
		connection.Close()
		engine, resetServer = savedEngine, savedReset
	})
}

func execute(t *testing.T, query string) {
	t.Helper()
	if _, err := engine.Exec(query); err != nil {
		t.Fatal(err)
	}
}

func count(t *testing.T, table, condition string) int64 {
	t.Helper()
	count, err := engine.Table(table).Where(condition).Count()
	if err != nil {
		t.Fatal(err)
	}
	return count
}

func TestNoticesAreAddedToAnExistingServerState(t *testing.T) {
	useDatabase(t)
	InitTables()
	// the file of a server from before there were notices
	execute(t, "DROP TABLE s_notice")
	execute(t, "DELETE FROM s_scheduled_task")
	for _, query := range existingRows {
		execute(t, query)
	}
	for start := 0; start < 2; start++ {
		InitTables()
		if count(t, "s_event_active", "event_id = 30001 AND end_at = 14") != 1 || count(t, "s_event_scheduled", "event_id = 30002") != 1 ||
			count(t, "s_scheduled_task", "time = 99 AND params = '30001'") != 1 || count(t, "s_scheduled_task", "1") != 1 {
			t.Fatal("the existing state was changed")
		}
		if count(t, "s_notice", "1") != int64(start) {
			t.Fatal("the notices were changed")
		}
		if start == 0 {
			execute(t, "INSERT INTO s_notice (title, text, created_at) VALUES ('a', 'b', 5)")
		}
	}

	// reset_server is for tasks that are in a bad state, the texts of the owner stay
	resetServer = true
	InitTables()
	if count(t, "s_event_active", "1") != 0 || count(t, "s_scheduled_task", "task_name = 'event_auto_scheduler'") != 1 {
		t.Error("the state was not reset")
	}
	if count(t, "s_notice", "title = 'a' AND text = 'b' AND created_at = 5") != 1 {
		t.Error("the notice was lost")
	}
}
