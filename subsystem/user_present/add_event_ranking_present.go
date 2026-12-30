package user_present

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/userdata"

	"time"
)

// Add a reward of an event ranking, it can be received for 30 days.
// The rewards are sent with the first request after the result time, which is also the time of the session.
// The server can have been off for weeks by then, so the 30 days start now.
// A title belongs to one event and can't be earned in another way, so it never expires.
func AddEventRankingPresent(session *userdata.Session, present client.PresentItem) {
	if present.Content.ContentType != enum.ContentTypeEmblem {
		present.ExpiredAt = generic.NewNullable(time.Now().Unix() + Duration30Days)
	}
	AddPresent(session, present)
}
