package user_status

import (
	"elichika/client"
	"elichika/enum"
	"elichika/subsystem/user_content"
	"elichika/userdata"
)

// Gems are always added to the free ones.
// Costs take the free gems first and then the paid ones, because the player sees them as one amount.
func addSnsCoin(session *userdata.Session, content *client.Content) any {
	if content.ContentAmount < 0 {
		cost := -content.ContentAmount
		for _, gems := range []*int32{
			&session.UserStatus.FreeSnsCoin, &session.UserStatus.AppleSnsCoin, &session.UserStatus.GoogleSnsCoin,
		} {
			paid := min(max(*gems, 0), cost)
			*gems -= paid
			cost -= paid
		}
		content.ContentAmount = 0
		return nil
	}
	user_content.OverflowCheckedAdd(&session.UserStatus.FreeSnsCoin, &content.ContentAmount)
	return nil
}

func init() {
	user_content.AddContentHandler(enum.ContentTypeSnsCoin, addSnsCoin)
}
