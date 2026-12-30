package user_gacha

import (
	"elichika/client"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/serverdata"

	"fmt"
	"strings"
	"time"
)

// the texts of the page that the Details button of a banner opens, using the words of the client
type gachaNoticeTexts struct {
	title       string
	rates       string
	rarity      string // rarity, rate, amount of cards
	draw        string // amount of cards
	price       string // amount of gems
	ticketPrice string // name of the ticket, amount
	noGuarantee string
	newCards    string // amount of cards
	cardSet     string // amount of cards, rates
}

var gachaNoticeTextsByLanguage = map[string]gachaNoticeTexts{
	"en": {
		title:       "Scouting rates",
		rates:       "Rates for each card without a guarantee",
		rarity:      "%s: %s%% (%d cards)",
		draw:        "Scout %d",
		price:       " (%d Star Gems)",
		ticketPrice: " (%s x%d)",
		noGuarantee: "No guaranteed cards",
		newCards:    "Guaranteed new cards: %d\nIf you already have every card, you get cards that can still limit break.",
		cardSet:     "Guaranteed cards: %d (%s)",
	},
	"ja": {
		title:       "ガチャ確率",
		rates:       "確定枠以外のカード1枚ごとの確率",
		rarity:      "%s：%s%%（%d種）",
		draw:        "%d回ガチャ",
		price:       "（ラブカスター%d個）",
		ticketPrice: "（%s%d枚）",
		noGuarantee: "確定枠なし",
		newCards:    "未所持カード確定：%d枚\nすべて所持している場合は、まだ限界突破できるカードになります。",
		cardSet:     "確定枠：%d枚（%s）",
	},
	"ko": {
		title:       "스카우트 확률",
		rates:       "확정되지 않은 카드 1장당 확률",
		rarity:      "%s: %s%% (%d종류)",
		draw:        "%d회 스카우트",
		price:       " (러브카스타 %d개)",
		ticketPrice: " (%s %d장)",
		noGuarantee: "확정 카드 없음",
		newCards:    "새 카드 확정: %d장\n모든 카드를 가지고 있으면 아직 한계 돌파할 수 있는 카드가 나옵니다.",
		cardSet:     "확정 카드: %d장 (%s)",
	},
	"zh": {
		title:       "新星挖掘機率",
		rates:       "無保證時每張卡片的機率",
		rarity:      "%s：%s%%（%d種）",
		draw:        "挖掘%d次",
		price:       "（虹彩星石%d個）",
		ticketPrice: "（%s%d張）",
		noGuarantee: "無保證卡片",
		newCards:    "保證新卡片：%d張\n若已擁有所有卡片，則為仍可突破極限的卡片。",
		cardSet:     "保證卡片：%d張（%s）",
	},
}

var rarityNames = []struct {
	rarity int32
	name   string
}{
	{enum.CardRarityTypeURare, "UR"},
	{enum.CardRarityTypeSRare, "SR"},
	{enum.CardRarityTypeRare, "R"},
}

// the chance of each rarity when ChooseRandomCard picks from these cards
func getRarityRates(gamedata *gamedata.Gamedata, cards []serverdata.GachaCard) map[int32]float64 {
	groupSizes := map[int32]int{}
	totalWeight := int64(0)
	for _, card := range cards {
		if groupSizes[card.GroupMasterId] == 0 {
			totalWeight += gamedata.GachaGroup[card.GroupMasterId].GroupWeight
		}
		groupSizes[card.GroupMasterId]++
	}
	rates := map[int32]float64{}
	for _, card := range cards {
		groupRate := float64(gamedata.GachaGroup[card.GroupMasterId].GroupWeight) / float64(totalWeight)
		rates[gamedata.Card[card.CardMasterId].CardRarityType] += groupRate / float64(groupSizes[card.GroupMasterId])
	}
	return rates
}

func formatRate(rate float64) string {
	return strings.TrimRight(strings.TrimRight(fmt.Sprintf("%.3f", rate*100), "0"), ".")
}

func getGuaranteeText(gamedata *gamedata.Gamedata, texts gachaNoticeTexts, cardPool []serverdata.GachaCard, drawId int32) string {
	counts := map[int32]int{}
	for _, guaranteeId := range gamedata.GachaDrawGuarantee[drawId].GuaranteeIds {
		counts[guaranteeId]++
	}
	lines := []string{}
	for _, guaranteeId := range gamedata.GachaDrawGuarantee[drawId].GuaranteeIds {
		count := counts[guaranteeId]
		if count == 0 { // already listed
			continue
		}
		counts[guaranteeId] = 0
		guarantee := gamedata.GachaGuarantee[guaranteeId]
		switch guarantee.GuaranteeHandler {
		case "guaranteed_new_card":
			lines = append(lines, fmt.Sprintf(texts.newCards, count))
		case "guaranteed_card_set":
			rates := getRarityRates(gamedata, getCardsInSet(cardPool, guarantee))
			rateTexts := []string{}
			for _, rarity := range rarityNames {
				if rates[rarity.rarity] > 0 {
					rateTexts = append(rateTexts, rarity.name+" "+formatRate(rates[rarity.rarity])+"%")
				}
			}
			if len(rateTexts) > 0 {
				lines = append(lines, fmt.Sprintf(texts.cardSet, count, strings.Join(rateTexts, ", ")))
			}
		}
	}
	if len(lines) == 0 {
		return texts.noGuarantee
	}
	return strings.Join(lines, "\n")
}

// GetGachaNotice returns the rates and guarantees of the gacha that uses this notice, or nil if there is none.
func GetGachaNotice(gamedata *gamedata.Gamedata, language string, noticeId int32) *client.NoticeDetail {
	for _, gacha := range gamedata.GachaList {
		if gacha.ClientGacha.NoticeId != noticeId {
			continue
		}
		texts, exist := gachaNoticeTextsByLanguage[language]
		if !exist {
			texts = gachaNoticeTextsByLanguage["en"]
		}
		cardPool := getCardPool(gamedata, gacha)
		cardIds := map[int32]map[int32]bool{}
		for _, card := range cardPool {
			rarity := gamedata.Card[card.CardMasterId].CardRarityType
			if cardIds[rarity] == nil {
				cardIds[rarity] = map[int32]bool{}
			}
			cardIds[rarity][card.CardMasterId] = true
		}

		rates := getRarityRates(gamedata, cardPool)
		text := texts.rates
		for _, rarity := range rarityNames {
			if rates[rarity.rarity] > 0 {
				text += "\n" + fmt.Sprintf(texts.rarity, rarity.name, formatRate(rates[rarity.rarity]), len(cardIds[rarity.rarity]))
			}
		}
		for _, draw := range gacha.ClientGacha.GachaDraws.Slice {
			text += "\n\n" + fmt.Sprintf(texts.draw, draw.DrawCount)
			if draw.GachaPaymentType == enum.GachaPaymentTypeSnsCoin && draw.GachaPaymentAmount > 0 {
				text += fmt.Sprintf(texts.price, draw.GachaPaymentAmount)
			} else if isTicketPayment(draw.GachaPaymentType) {
				ticket := gamedata.Dictionary.Resolve(fmt.Sprintf("k.item_name_%d", draw.GachaPaymentMasterId))
				text += fmt.Sprintf(texts.ticketPrice, ticket, draw.GachaPaymentAmount)
			}
			text += "\n" + getGuaranteeText(gamedata, texts, cardPool, draw.GachaDrawMasterId)
		}
		return &client.NoticeDetail{
			NoticeId:   noticeId,
			Category:   enum.NoticeTagCategoryGacha,
			Title:      client.LocalizedText{DotUnderText: texts.title},
			DetailText: client.LocalizedText{DotUnderText: text},
			Date:       time.Now().Unix(),
		}
	}
	return nil
}
