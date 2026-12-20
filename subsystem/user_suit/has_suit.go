package user_suit

import (
	"elichika/userdata"
)

func HasSuit(session *userdata.Session, suitMasterId int32) bool {
	if session.Gamedata == nil {
		return false
	}
	_, exists := session.Gamedata.Suit[suitMasterId]
	return exists
}
