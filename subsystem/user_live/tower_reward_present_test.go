package user_live_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/locale"
	"elichika/tests/gametest"

	"testing"
)

func isTowerReward(presentRouteType int32) bool {
	return presentRouteType == enum.PresentRouteTypeTowerClearReward || presentRouteType == enum.PresentRouteTypeTowerProgressReward
}

func TestTowerRewardsShowTheTowerTitle(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	setTowerFloors(player, 19, 19)
	clearFloor(player, 20, 10000000)
	titles := map[string]string{
		"en": "Dream Live Parade: Voltage Types on Stage",
		"ja": "ドリームライブパレード～ボルテージタイプオンステージ～",
	}
	rewards := map[int32]bool{}
	for language, title := range titles {
		player.Language = language
		box := response.FetchPresentResponse{}
		player.Call("/present/fetch", nil, &box)
		shown := map[int32]bool{}
		for _, present := range box.PresentItems.Slice {
			if !isTowerReward(present.PresentRouteType) {
				continue
			}
			shown[present.PresentRouteType] = true
			rewards[present.Id] = true
			if present.ParamServer.Value.DotUnderText != title || present.ParamClient.Value != "20" {
				t.Fatalf("%s: a reward shows %q and floor %q", language, present.ParamServer.Value.DotUnderText, present.ParamClient.Value)
			}
		}
		if len(shown) != 2 {
			t.Fatalf("%s: both kinds of rewards must be in the present box: %v", language, shown)
		}
	}

	// received presents move to the history, it needs the text key to show the title in every language
	receive := request.ReceivePresentRequest{}
	for id := range rewards {
		receive.Ids.Append(id)
	}
	player.Call("/present/receive", receive, nil)
	history := []client.PresentHistoryItem{}
	if err := player.Engine.Table("u_present_history_item").Where("user_id = ?", player.UserId).Find(&history); err != nil {
		t.Fatal(err)
	}
	if len(history) != len(rewards) {
		t.Fatalf("%d of %d rewards are in the history", len(history), len(rewards))
	}
	for _, item := range history {
		for language, title := range titles {
			text := locale.Locales[language].Dictionary.ResolveServerLocalizedText(item.ParamServer).Value.DotUnderText
			if !isTowerReward(item.PresentRouteType) || text != title {
				t.Fatalf("%s: the history of a reward can only show %q", language, text)
			}
		}
	}
}
