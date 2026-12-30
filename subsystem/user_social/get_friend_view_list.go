package user_social

import (
	"elichika/client"
	"elichika/enum"
	"elichika/userdata"
	"elichika/userdata/database"
	"elichika/utils"
)

// fetch the friend list, but also mark everyone as not new
func GetFriendViewList(session *userdata.Session) client.FriendViewList {
	view := client.FriendViewList{}
	friends := []database.UserFriendStatus{}
	err := session.Db.Table("u_friend_status").Where("user_id = ?", session.UserId).Find(&friends)
	utils.CheckErr(err)
	// a player with an open request is already on this screen
	listedUserIds := []int32{session.UserId}
	for _, friendStatus := range friends {
		listedUserIds = append(listedUserIds, friendStatus.OtherUserId)
		if friendStatus.RequestStatus == enum.FriendRequestStatusFriend {
			view.FriendList.Append(GetOtherUser(session, friendStatus.OtherUserId))
		} else if friendStatus.IsRequestPending {
			view.FriendApprovalPendingList.Append(GetOtherUser(session, friendStatus.OtherUserId))
		} else {
			view.FriendApplicationList.Append(GetOtherUser(session, friendStatus.OtherUserId))
		}
		if friendStatus.IsNew {
			friendStatus.IsNew = false
			UpdateUserFriendStatus(session, friendStatus)
		}
	}
	recommend := GetRecommendedUserIds(session, listedUserIds)
	for _, otherUserId := range recommend {
		view.RecomendPlayerList.Append(GetOtherUser(session, otherUserId))
	}
	return view
}
