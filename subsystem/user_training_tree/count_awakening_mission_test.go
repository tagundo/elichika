package user_training_tree_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/config"
	"elichika/enum"
	"elichika/generic"
	"elichika/locale"
	"elichika/tests/gametest"

	"slices"
	"testing"
)

const (
	idolize5  = int32(306400001)
	idolize10 = int32(306400002)
	idolize20 = int32(306400003)
)

func TestIdolizeMissionsStartWithTheIdolizedCards(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gamedata := locale.Locales["en"].Gamedata
	expect := func(missionId, count int32, cleared bool) {
		t.Helper()
		resp := response.FetchMissionResponse{}
		player.Call("/mission/fetchMission", nil, &resp)
		mission, exist := resp.UserModel.UserMissionByMissionId.Get(missionId)
		if !exist {
			t.Fatalf("mission %d is not shown", missionId)
		}
		if mission.MissionCount != count || mission.IsCleared != cleared {
			t.Fatalf("expected %d idolized cards (cleared: %v), got %+v", count, cleared, mission)
		}
	}
	receive := func(missionId int32) {
		t.Helper()
		player.Call("/mission/receiveReward", request.MissionRewardRequest{MissionIds: generic.Array[int32]{Slice: []int32{missionId}}}, nil)
	}
	clearNewBadge := func() {
		t.Helper()
		player.Call("/mission/clearMissionNewBadge", request.ClearMissionNewBadgeRequest{MissionTerm: enum.MissionTermFree}, nil)
	}
	cards := []int32{}
	for id := range gamedata.Card {
		cards = append(cards, id)
	}
	slices.Sort(cards)
	idolize := func(cardMasterId int32) {
		t.Helper()
		for _, cell := range gamedata.TrainingTree[cardMasterId].TrainingTreeMapping.TrainingTreeCellContents {
			if cell.TrainingTreeCellType == enum.TrainingTreeCellTypeAwakening {
				player.Call("/trainingTree/activateTrainingTreeCell", request.ActivateTrainingTreeCellRequest{
					CardMasterId: cardMasterId, CellMasterIds: generic.List[int32]{Slice: []int32{cell.CellId}}, PayType: enum.TrainingTreePayTypeItem,
				}, nil)
				return
			}
		}
		t.Fatalf("card %d can not be idolized", cardMasterId)
	}

	// a new account has every card, but none of them is idolized
	expect(idolize5, 0, false)

	// an account from another tool: it has idolized cards, but no missions
	server.Exec("UPDATE u_card SET is_awakening = 1 WHERE card_master_id <= ?", cards[11])
	server.Exec("DELETE FROM u_mission")
	expect(idolize5, 12, true)
	receive(idolize5)
	expect(idolize10, 12, true)
	receive(idolize10)
	expect(idolize20, 12, false)
	clearNewBadge()

	idolize(cards[12])
	expect(idolize20, 13, false)
	// the first card that is counted can also be the one that starts the mission
	server.Exec("DELETE FROM u_mission WHERE mission_m_id = ?", idolize20)
	idolize(cards[13])
	expect(idolize20, 14, false)
	clearNewBadge()

	// a mission that was started without the idolized cards catches up, and progress is never taken away
	server.Exec("UPDATE u_mission SET mission_count = 1 WHERE mission_m_id = ?", idolize20)
	expect(idolize20, 14, false)
	server.Exec("UPDATE u_mission SET mission_count = 19 WHERE mission_m_id = ?", idolize20)
	expect(idolize20, 19, false)
}

// With a progress multiplier the count is higher than the number of cards, and the next goal has to continue it.
func TestNextIdolizeMissionKeepsTheMultipliedProgress(t *testing.T) {
	multiplier := int32(10)
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.MissionMultiplier = &multiplier })
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Call("/mission/fetchMission", nil, nil)
	for _, cell := range locale.Locales["en"].Gamedata.TrainingTree[100011001].TrainingTreeMapping.TrainingTreeCellContents {
		if cell.TrainingTreeCellType == enum.TrainingTreeCellTypeAwakening {
			player.Call("/trainingTree/activateTrainingTreeCell", request.ActivateTrainingTreeCellRequest{
				CardMasterId: 100011001, CellMasterIds: generic.List[int32]{Slice: []int32{cell.CellId}}, PayType: enum.TrainingTreePayTypeItem,
			}, nil)
		}
	}
	player.Call("/mission/receiveReward", request.MissionRewardRequest{MissionIds: generic.Array[int32]{Slice: []int32{idolize5}}}, nil)
	resp := response.FetchMissionResponse{}
	player.Call("/mission/fetchMission", nil, &resp)
	mission, exist := resp.UserModel.UserMissionByMissionId.Get(idolize10)
	if !exist || mission.MissionCount != 10 || !mission.IsCleared {
		t.Fatalf("the progress was lost: %+v", mission)
	}
}
