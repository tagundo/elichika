package user_story_linkage

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_present"
	"elichika/userdata"
)

// Mark an episode as read. The rewards are only given together with the new mark, so an episode that was
// read before they existed gives nothing.
func FinishStoryLinkage(session *userdata.Session, storyLinkageCellMasterId int32) {
	cell, exist := session.Gamedata.StoryLinkageCell[storyLinkageCellMasterId]
	if !exist {
		return
	}
	userStoryLinkage := client.UserStoryLinkage{
		StoryLinkageCellMasterId: storyLinkageCellMasterId,
	}
	// the new row is only stored when the session is finalized
	_, isRead := session.UserModel.UserStoryLinkageById.Get(storyLinkageCellMasterId)
	if isRead || userdata.GenericDatabaseExist(session, "u_story_linkage", userStoryLinkage) {
		return
	}
	session.UserModel.UserStoryLinkageById.Set(storyLinkageCellMasterId, userStoryLinkage)
	for _, content := range cell.FirstClearRewards {
		user_present.AddPresent(session, client.PresentItem{
			Content:          content,
			PresentRouteType: enum.PresentRouteTypeStoryLinkage,
			PresentRouteId:   generic.NewNullable(storyLinkageCellMasterId),
		})
	}
}
