package marathon

import (
	"elichika/client"
	"elichika/config"
	"elichika/enum"
	"elichika/subsystem/user_content"
	"elichika/userdata"
)

func RemoveBoosterItem(session *userdata.Session, count int32) {
	if !config.Conf.ResourceConfig().ConsumeMiscItems {
		return
	}
	event := session.Gamedata.EventActive.GetEventMarathon()
	user_content.RemoveContent(session, client.Content{
		ContentType:   enum.ContentTypeEventMarathonBooster,
		ContentId:     event.BoosterItemId,
		ContentAmount: count,
	})
}
