package user_expired_item

import (
	"elichika/client"
	"elichika/generic"
	"elichika/userdata"
)

// This is not about presents: the client shows a popup that says that these bonus passes are no longer active.
// TODO(subscription): Fill this if passes can expire
func GetBootstrapExpiredItem(session *userdata.Session) generic.Nullable[client.BootstrapExpiredItem] {
	return generic.Nullable[client.BootstrapExpiredItem]{}
}
