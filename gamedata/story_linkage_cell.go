package gamedata

import (
	"elichika/client"
	"elichika/log"
	"elichika/utils"

	"xorm.io/xorm"
)

type StoryLinkageCell struct {
	// from m_story_linkage_cell
	Id int32 `xorm:"pk 'id'"`
	// ...

	// from m_story_linkage_cell_first_clear_reward
	FirstClearRewards []client.Content `xorm:"-"`
}

type storyLinkageCellFirstClearReward struct {
	StoryLinkageCellMasterId int32          `xorm:"'story_linkage_cell_master_id'"`
	Content                  client.Content `xorm:"extends"`
}

func loadStoryLinkageCell(gamedata *Gamedata) {
	log.Println("Loading StoryLinkageCell")
	gamedata.StoryLinkageCell = make(map[int32]*StoryLinkageCell)
	rewards := []storyLinkageCellFirstClearReward{}
	var err error
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		err = session.Table("m_story_linkage_cell").Find(&gamedata.StoryLinkageCell)
	})
	utils.CheckErr(err)
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		err = session.Table("m_story_linkage_cell_first_clear_reward").
			OrderBy("story_linkage_cell_master_id, display_order").Find(&rewards)
	})
	utils.CheckErr(err)
	for _, reward := range rewards {
		cell, exist := gamedata.StoryLinkageCell[reward.StoryLinkageCellMasterId]
		if exist {
			cell.FirstClearRewards = append(cell.FirstClearRewards, reward.Content)
		}
	}
}

func init() {
	addLoadFunc(loadStoryLinkageCell)
}
