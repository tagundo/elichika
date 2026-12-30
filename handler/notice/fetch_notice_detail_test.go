package notice_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/locale"
	"elichika/serverdata"
	"elichika/subsystem/user_gacha"
	"elichika/tests/gametest"

	"math"
	"regexp"
	"strconv"
	"strings"
	"testing"
)

const (
	museGacha  = int32(2230615)
	museNotice = int32(4246231)
)

var languages = []string{"en", "ja", "ko", "zh"}

func fetchDetail(player *gametest.Player, noticeId int32) client.NoticeDetail {
	player.T.Helper()
	result := response.FetchNoticeDetailResponse{}
	player.Call("/notice/fetchNoticeDetail", map[string]any{"notice_id": noticeId}, &result)
	if result.Notice.NoticeId != noticeId {
		player.T.Fatalf("got notice %d instead of %d", result.Notice.NoticeId, noticeId)
	}
	return result.Notice
}

var rateLine = regexp.MustCompile(`(?m)^(UR|SR|R)[:：]\s?([0-9.]+)%`)

func shownRates(t *testing.T, text string) map[string]float64 {
	t.Helper()
	rates := map[string]float64{}
	for _, match := range rateLine.FindAllStringSubmatch(text, -1) {
		rate, err := strconv.ParseFloat(match[2], 64)
		if err != nil {
			t.Fatal(err)
		}
		rates[match[1]] = rate
	}
	return rates
}

func TestScoutingDetailsShowTheRatesOfTheDraw(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gamedata := locale.Locales["en"].Gamedata

	// the weights can be changed in the database, so the text must follow them
	original := gamedata.GachaGroup[300]
	changed := *original
	changed.GroupWeight = 25
	gamedata.GachaGroup[300] = &changed
	t.Cleanup(func() { gamedata.GachaGroup[300] = original })
	cardPool := []serverdata.GachaCard{}
	for _, groupId := range gamedata.Gacha[museGacha].GachaGroups {
		cardPool = append(cardPool, gamedata.GachaGroup[groupId].Cards...)
	}
	const drawCount = 20000
	names := map[int32]string{enum.CardRarityTypeURare: "UR", enum.CardRarityTypeSRare: "SR", enum.CardRarityTypeRare: "R"}
	drawn := map[string]float64{}
	for i := 0; i < drawCount; i++ {
		cardMasterId := user_gacha.ChooseRandomCard(gamedata, cardPool)
		drawn[names[gamedata.Card[cardMasterId].CardRarityType]] += 100.0 / drawCount
	}

	shown := shownRates(t, fetchDetail(player, museNotice).DetailText.DotUnderText)
	if len(shown) != 3 || shown["UR"] != 20.833 {
		t.Fatal("unexpected rates: ", shown)
	}
	for name, rate := range drawn {
		if math.Abs(rate-shown[name]) > 2 {
			t.Errorf("%s: %.1f%% of the drawn cards, but %.1f%% is shown", name, rate, shown[name])
		}
	}
}

func TestScoutingDetailsInEveryLanguage(t *testing.T) {
	server := gametest.NewServer(t)
	guarantees := map[string][3]string{
		"en": {"Guaranteed new cards: 10\n", "No guaranteed cards", "Guaranteed cards: 1 (UR 100%)"},
		"ja": {"未所持カード確定：10枚\n", "確定枠なし", "確定枠：1枚（UR 100%）"},
		"ko": {"새 카드 확정: 10장\n", "확정 카드 없음", "확정 카드: 1장 (UR 100%)"},
		"zh": {"保證新卡片：10張\n", "無保證卡片", "保證卡片：1張（UR 100%）"},
	}
	titles := map[string]bool{}
	for i, language := range languages {
		player := server.NewPlayer(int32(1001+i), language)
		for _, gacha := range locale.Locales[language].Gamedata.GachaList {
			notice := fetchDetail(player, gacha.ClientGacha.NoticeId)
			text := notice.DetailText.DotUnderText
			titles[notice.Title.DotUnderText] = true
			if rates := shownRates(t, text); rates["UR"] != 5 || rates["SR"] != 10 || rates["R"] != 85 {
				t.Errorf("%s: gacha %d shows %v", language, gacha.GachaMasterId, rates)
			}
			if notice.Category != enum.NoticeTagCategoryGacha || strings.ContainsAny(text, "<>&") {
				t.Errorf("%s: unexpected notice: %+v", language, notice)
			}
			if buttons := strings.Count(text, "\n\n"); buttons != gacha.ClientGacha.GachaDraws.Size() {
				t.Errorf("%s: %d buttons are explained: %s", language, buttons, text)
			}
			if gacha.GachaMasterId == museGacha {
				buttons := strings.Split(text, "\n\n")[1:]
				for j, guarantee := range guarantees[language] {
					if !strings.Contains(buttons[j], guarantee) {
						t.Errorf("%s: button %d has the wrong guarantee: %s", language, j, buttons[j])
					}
				}
			}
		}
	}
	if len(titles) != len(languages) {
		t.Error("the titles are not translated: ", titles)
	}
}

func TestUnknownNoticeHasNeutralText(t *testing.T) {
	server := gametest.NewServer(t)
	texts := map[string]bool{}
	for i, language := range languages {
		notice := fetchDetail(server.NewPlayer(int32(1001+i), language), 1)
		text := notice.DetailText.DotUnderText
		texts[text] = true
		if text == "" || len(text) > 100 || notice.Title.DotUnderText == "" {
			t.Errorf("%s: unexpected notice: %+v", language, notice)
		}
	}
	if len(texts) != len(languages) {
		t.Error("the texts are not translated: ", texts)
	}
}
