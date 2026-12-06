package gamedata

import (
	"elichika/utils"

	"xorm.io/xorm"
)

// Only a song's own normal lineup can grant its dedicated performer outfit.
const scopedMvSuitQuery = `
	SELECT s.id AS id
	FROM m_suit AS s
	JOIN m_live_member_mapping AS m
	  ON m.suit_master_id = s.id AND m.member_master_id = s.member_m_id
	JOIN m_live AS l
	  ON l.live_member_mapping_id = m.mapping_id AND l.live_id = m.mapping_id
	WHERE l.live_id > 0 AND m.position BETWEEN 1 AND 12 AND m.member_master_id > 0
	  AND s.id > 1000000000 AND s.id <= 2147483647
	  AND s.id = 1000000000 + l.live_id * 10 + m.position
	  AND s.suit_release_route = 2 AND s.suit_release_value = 0
	  AND s.model_asset_path = 'elichika_mv_suit_' || l.live_id || '_' || m.position
	ORDER BY s.id`

func readScopedMvSuitIDs(session *xorm.Session) ([]int32, error) {
	var rows []struct {
		ID int32 `xorm:"'id'"`
	}
	if err := session.SQL(scopedMvSuitQuery).Find(&rows); err != nil {
		return nil, err
	}
	ids := make([]int32, 0, len(rows))
	for _, row := range rows {
		ids = append(ids, row.ID)
	}
	return ids, nil
}

func loadScopedMvSuits(gamedata *Gamedata) {
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		ids, err := readScopedMvSuitIDs(session)
		utils.CheckErr(err)
		gamedata.ScopedMvSuitIDs = ids
	})
}

func init() {
	addLoadFunc(loadScopedMvSuits)
}
