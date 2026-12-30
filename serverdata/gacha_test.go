package serverdata

import (
	"elichika/config"
	"os"
	"path/filepath"
	"reflect"
	"testing"

	"xorm.io/xorm"
)

func gachaRows(t *testing.T, connection *xorm.Engine) map[string]map[string]string {
	t.Helper()
	rows, err := connection.QueryString("SELECT * FROM s_gacha")
	if err != nil {
		t.Fatal(err)
	}
	result := map[string]map[string]string{}
	for _, row := range rows {
		result[row["gacha_master_id"]] = row
	}
	return result
}

func execute(t *testing.T, connection *xorm.Engine, query string) {
	t.Helper()
	if _, err := connection.Exec(query); err != nil {
		t.Fatal(err)
	}
}

func TestTicketGachaIsAddedToAnExistingDatabase(t *testing.T) {
	file := config.ServerInitJsons + "gacha.json"
	savedEngine := engine
	defer func() { engine = savedEngine }()
	engine = isolatedBuilder(t, filepath.Join(t.TempDir(), "serverdata.db"))
	for table, structure := range map[string]interface{}{"s_gacha": ServerGacha{}, "s_gacha_group": GachaGroup{}} {
		if err := engine.Table(table).CreateTable(structure); err != nil {
			t.Fatal(err)
		}
	}
	session := engine.NewSession()
	InsertGacha(session, file)
	session.Close()
	fresh := gachaRows(t, engine)["20009"]
	if fresh == nil {
		t.Fatal("a new database has no ticket gacha")
	}

	// an older database that was edited: one gacha was changed and one was removed
	execute(t, engine, "DELETE FROM s_gacha WHERE gacha_master_id IN (20009, 2230616)")
	execute(t, engine, `UPDATE s_gacha SET client_gacha = replace(client_gacha, '"gacha_payment_amount":50,', '"gacha_payment_amount":7,'), gacha_groups = '[300]' WHERE gacha_master_id = 2230615`)
	before := gachaRows(t, engine)

	if err := addMissingTicketGacha(file); err == nil || !reflect.DeepEqual(gachaRows(t, engine), before) {
		t.Fatal("a gacha without its card groups was added: ", err)
	}
	for _, group := range []string{"100", "200", "300", "101", "201", "301", "102", "202", "302"} {
		execute(t, engine, "INSERT INTO s_gacha_group VALUES ("+group+", 1)")
	}
	if err := addMissingTicketGacha(file + ".missing"); err == nil {
		t.Fatal("a missing file is not reported")
	}
	execute(t, engine, "PRAGMA query_only = 1")
	if err := addMissingTicketGacha(file); err == nil || !reflect.DeepEqual(gachaRows(t, engine), before) {
		t.Fatal("a database that can't be changed is not reported: ", err)
	}
	execute(t, engine, "PRAGMA query_only = 0")

	before["20009"] = fresh
	for start := 0; start < 2; start++ {
		if err := addMissingTicketGacha(file); err != nil {
			t.Fatal(err)
		}
		if after := gachaRows(t, engine); !reflect.DeepEqual(after, before) {
			t.Fatalf("start %d: unexpected gachas: %v", start, after)
		}
	}

	// an edited ticket gacha is kept
	execute(t, engine, "UPDATE s_gacha SET gacha_groups = '[100]' WHERE gacha_master_id = 20009")
	before = gachaRows(t, engine)
	if err := addMissingTicketGacha(file); err != nil || !reflect.DeepEqual(gachaRows(t, engine), before) {
		t.Fatal("the edited ticket gacha was changed: ", err)
	}
}

func TestTicketGachaIsAddedWhenTheServerStarts(t *testing.T) {
	if os.Getenv("ELICHIKA_TEST_RUNTIME") == "" {
		t.Skip("requires a disposable initialized ELICHIKA_TEST_RUNTIME")
	}
	exist := false
	var err error
	Database.Do(func(session *xorm.Session) {
		exist, err = session.Table("s_gacha").Where("gacha_master_id = ?", normalTicketGachaMasterId).Exist()
	})
	if err != nil || !exist {
		t.Fatal("no ticket gacha after the start: ", err)
	}
}
