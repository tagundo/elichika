package gamedata

import (
	"reflect"
	"testing"

	"xorm.io/xorm"
)

func TestReadScopedMvSuitIDs(t *testing.T) {
	engine, err := xorm.NewEngine("sqlite", t.TempDir()+"/masterdata.db")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { engine.Close() })
	_, err = engine.Exec(`
		CREATE TABLE m_live (live_id INTEGER PRIMARY KEY, live_member_mapping_id INTEGER);
		CREATE TABLE m_live_member_mapping (mapping_id INTEGER, position INTEGER, member_master_id INTEGER, suit_master_id INTEGER);
		CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER, suit_release_route INTEGER,
		                    suit_release_value INTEGER, model_asset_path TEXT);
		INSERT INTO m_live VALUES (93000,93000), (93001,93001), (93002,93002), (93003,93004), (93005,93005),
		  (93006,93006), (93007,93007);
		INSERT INTO m_live_member_mapping VALUES (93000,1,9,1000930001), (93001,1,8,1000930011),
		  (93002,1,9,1000930021), (93004,1,9,1000930041), (93005,1,9,1000930051),
		  (93006,0,9,1000930060), (93007,10,9,1000930080);
		INSERT INTO m_suit VALUES
		  (1000930001,9,2,0,'elichika_mv_suit_93000_1'),
		  (1000930011,9,2,0,'elichika_mv_suit_93001_1'),
		  (1000930021,9,1,0,'elichika_mv_suit_93002_1'),
		  (1000930041,9,2,0,'elichika_mv_suit_93004_1'),
		  (1000930051,9,2,0,'elichika_mv_suit_93005_2'),
		  (1000930060,9,2,0,'elichika_mv_suit_93006_0'),
		  (1000930080,9,2,0,'elichika_mv_suit_93007_10');`)
	if err != nil {
		t.Fatal(err)
	}
	session := engine.NewSession()
	defer session.Close()
	ids, err := readScopedMvSuitIDs(session)
	if err != nil {
		t.Fatal(err)
	}
	if !reflect.DeepEqual(ids, []int32{1000930001, 1000930060}) {
		t.Fatalf("scoped MV suits = %v", ids)
	}
}
