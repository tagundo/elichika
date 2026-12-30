package user_test

import (
	"elichika/client"
	"elichika/generic"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

// New accounts own every costume, so owning one doesn't mean that the training tree reached it.
func TestPartlyTrainedCardSurvivesJsonBackup(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	const cardMasterId = int32(100013001)
	cells := generic.List[int32]{Slice: []int32{1, 2, 3}}
	player.Call("/trainingTree/activateTrainingTreeCell", map[string]any{
		"card_master_id": cardMasterId, "cell_master_ids": cells, "pay_type": 1}, nil)
	player.Update(func(session *userdata.Session) {
		if _, err := session.Db.Exec("UPDATE u_card SET is_favorite = 1 WHERE user_id = 1001 AND card_master_id = ?", cardMasterId); err != nil {
			t.Fatal(err)
		}
	})
	card := func() (result client.UserCard) {
		if exist, err := server.Engine.Table("u_card").Where("user_id = 1001 AND card_master_id = ?", cardMasterId).Get(&result); err != nil || !exist {
			t.Fatal("no card: ", err)
		}
		return
	}
	before := card()
	if before.TrainingActivatedCellCount != 3 {
		t.Fatal("the card was not trained: ", before)
	}
	_, exported := webui(player, "export_json", "", nil)
	status, answer := webui(player, "transfer", "login.json", exported)
	if _, failure := importResult(t, status, answer); failure != "" {
		t.Fatal(failure)
	}
	if after := card(); after != before {
		t.Fatalf("the card changed:\n%+v\n%+v", before, after)
	}
	var tree struct {
		Cells []struct {
			CellId int32 `json:"cell_id"`
		} `json:"user_card_training_tree_cell_list"`
	}
	player.Call("/trainingTree/fetchTrainingTree", map[string]any{"card_master_id": cardMasterId}, &tree)
	if len(tree.Cells) != 3 {
		t.Fatalf("%d of 3 cells are left", len(tree.Cells))
	}
}
