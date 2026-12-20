package gamedata

import (
	"elichika/log"
	"elichika/utils"

	"xorm.io/xorm"
)

type ReferenceBook struct {
	Id int32 `xorm:"pk 'id'"`
}

func loadReferenceBook(gamedata *Gamedata) {
	log.Println("Loading ReferenceBook")
	gamedata.ReferenceBook = make(map[int32]*ReferenceBook)
	var err error
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		err = session.Table("m_reference_book").Find(&gamedata.ReferenceBook)
	})
	utils.CheckErr(err)
}

func init() {
	addLoadFunc(loadReferenceBook)
}
