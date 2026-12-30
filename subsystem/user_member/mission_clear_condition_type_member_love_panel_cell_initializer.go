package user_member

import (
	"elichika/client"
	"elichika/enum"
	"elichika/subsystem/user_mission"
	"elichika/userdata"
)

func missionClearConditionTypeMemberLovePanelCellInitializer(session *userdata.Session, userMission client.UserMission) client.UserMission {
	mission := session.Gamedata.Mission[userMission.MissionMId]
	if mission.MissionClearConditionParam1 == nil {
		userMission.MissionCount = 0
		for memberId := range session.Gamedata.Member {
			lovePanel := GetMemberLovePanel(session, memberId)
			userMission.MissionCount += int32(lovePanel.MemberLovePanelCellIds.Size())
		}
	} else {
		lovePanel := GetMemberLovePanel(session, *mission.MissionClearConditionParam1)
		userMission.MissionCount = int32(lovePanel.MemberLovePanelCellIds.Size())
	}
	userMission.IsCleared = userMission.MissionCount >= mission.MissionClearConditionCount
	return userMission
}

// count the open cells again when some are unlocked, so the mission is up to date the first time the player sees it
// the cells of the beginner challenge are skipped because they are counted when they are read
func memberLovePanelCellProgressHandler(session *userdata.Session, missionList []any, _ ...any) {
	for _, mission := range missionList {
		userMission, isUserMission := mission.(client.UserMission)
		if isUserMission && !userMission.IsCleared {
			session.UserModel.UserMissionByMissionId.Set(userMission.MissionMId,
				missionClearConditionTypeMemberLovePanelCellInitializer(session, userMission))
		}
	}
}

func init() {
	user_mission.AddMissionInitializer(enum.MissionClearConditionTypeMemberLovePanelCell, missionClearConditionTypeMemberLovePanelCellInitializer)
}
