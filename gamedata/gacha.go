package gamedata

import (
	"elichika/serverdata"
	"elichika/utils"

	"strings"

	"xorm.io/xorm"
)

type Gacha = serverdata.ServerGacha

func populateGacha(gacha *Gacha, gamedata *Gamedata) {
	// the title can be a key of the client dictionary, the client only shows it as text
	if strings.HasPrefix(gacha.ClientGacha.Title.DotUnderText, "k.") {
		gacha.ClientGacha.Title.DotUnderText = gamedata.Dictionary.Resolve(gacha.ClientGacha.Title.DotUnderText)
	}
}

func loadGacha(gamedata *Gamedata) {
	gamedata.Gacha = make(map[int32]*Gacha)
	var err error
	gamedata.ServerdataDb.Do(func(session *xorm.Session) {
		err = session.Table("s_gacha").OrderBy("gacha_master_id").Find(&gamedata.GachaList)
	})
	utils.CheckErr(err)
	for _, gacha := range gamedata.GachaList {
		gamedata.Gacha[gacha.GachaMasterId] = gacha
		populateGacha(gacha, gamedata)
	}
}

func init() {
	addLoadFunc(loadGacha)
}
