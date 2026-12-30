package database

import (
	"elichika/client"
)

// We have to save the whole deck because we should return the details when the record was created, not as it is currently.
// The details are only kept for the players in the shown part of the ranking, it is NULL for the others.
type UserVoltageRanking struct {
	UserId           int32 `xorm:"pk"`
	LiveDifficultyId int32 `xorm:"pk"`
	VoltagePoint     int32
	DeckDetail       client.OtherUserDeckDetail `xorm:"json"`
}

func init() {
	AddTable("u_voltage_ranking", UserVoltageRanking{})
}
