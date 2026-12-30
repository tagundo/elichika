package user_gacha

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/userdata"
)

func GetGachaList(session *userdata.Session) generic.List[client.Gacha] {
	gachaList := generic.List[client.Gacha]{}
	ticketGachas := []client.Gacha{} // listed last, the menu should not start with them
	// the code is like this because gacha might also contain personal data
	// it's not handled for now though
	for _, gacha := range session.Gamedata.GachaList {
		// skip the tutorial gacha if already done with tutorial
		if gacha.GachaMasterId == 999999 && session.UserStatus.TutorialPhase != enum.TutorialPhaseGacha {
			continue
		}
		draws := gacha.ClientGacha.GachaDraws.Slice
		if len(draws) > 0 && isTicketPayment(draws[0].GachaPaymentType) {
			ticketGachas = append(ticketGachas, gacha.ClientGacha)
			continue
		}
		gachaList.Append(gacha.ClientGacha)
	}
	for _, gacha := range ticketGachas {
		gachaList.Append(gacha)
	}
	return gachaList
}
