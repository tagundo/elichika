package user_present

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/subsystem/user_content"
	"elichika/userdata"
	"elichika/utils"

	"slices"
)

func Receive(session *userdata.Session, presentId int32, resp *response.ReceivePresentResponse) {
	present := client.PresentItem{}
	exist, err := session.Db.Table("u_present_item").Where("user_id = ? AND id = ?", session.UserId, presentId).
		Get(&present)
	// LimitExceededItems is for
	utils.CheckErrMustExist(err, exist)

	// has expired item, panic so the user has to reload and trigger present delete
	// for now we will give the present to the user anyway if they managed to load it before it expire
	// if (present.ExpiredAt.HasValue && (present.ExpiredAt.Value <= session.Time.Unix())) {
	// 	log.Panic("has expired item")
	// }
	unreceivedCount := len(session.UnreceivedContent)
	result := user_content.AddContent(session, present.Content)
	remainingAmount := int32(0)
	for i, content := range session.UnreceivedContent[unreceivedCount:] {
		// A card can turn into another item that is full: the card itself is received, and that item
		// stays in the list, so it's sent as a new present.
		if content.ContentType == present.Content.ContentType && content.ContentId == present.Content.ContentId {
			remainingAmount = content.ContentAmount
			session.UnreceivedContent = slices.Delete(session.UnreceivedContent, unreceivedCount+i, unreceivedCount+i+1)
			break
		}
	}
	if remainingAmount == 0 {
		// completely received, we just need to delete this thing
		_, err := session.Db.Table("u_present_item").Where("user_id = ? AND id = ?", session.UserId, presentId).
			Delete(&client.PresentItem{})
		utils.CheckErr(err)

		userdata.GenericDatabaseInsert(session, "u_present_history_item", client.PresentHistoryItem{
			Content:          present.Content,
			PresentRouteType: present.PresentRouteType,
			PresentRouteId:   present.PresentRouteId,
			ParamServer:      present.ParamServer,
			ParamClient:      present.ParamClient,
			HistoryCreatedAt: session.Time.Unix(),
		})
		resp.ReceivedPresentItems.Append(present.Content)
		// if it's a card then we need to set this
		if present.Content.ContentType == enum.ContentTypeCard {
			for _, resultCard := range result.([]client.AddedCardResult) {
				resp.CardGradeUpResult.Append(resultCard)
			}
		}
	} else {
		// partially received
		present.Content.ContentAmount -= remainingAmount
		if present.Content.ContentAmount > 0 { // did receive something
			// we need to update the history database
			userdata.GenericDatabaseInsert(session, "u_present_history_item", client.PresentHistoryItem{
				Content:          present.Content,
				PresentRouteType: present.PresentRouteType,
				PresentRouteId:   present.PresentRouteId,
				ParamServer:      present.ParamServer,
				ParamClient:      present.ParamClient,
				HistoryCreatedAt: session.Time.Unix(),
			})
			resp.ReceivedPresentItems.Append(present.Content)

			// and the existing database
			present.Content.ContentAmount = remainingAmount
			_, err := session.Db.Table("u_present_item").Where("user_id = ? AND id = ?", session.UserId, presentId).
				Update(&present)
			utils.CheckErr(err)
		}
		present.Content.ContentAmount = remainingAmount
		resp.LimitExceededItems.Append(present)
	}
}
