package training_tree_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/item"
	"elichika/locale"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_training_tree"
	"elichika/tests/gametest"
	"elichika/userdata"

	"slices"
	"testing"
)

// cardsOfEveryDesign returns the first card of each tree design.
func cardsOfEveryDesign(gamedata *gamedata.Gamedata) []int32 {
	first := map[int32]int32{}
	for id := range gamedata.Card {
		design := gamedata.TrainingTree[id].Design().Id
		if first[design] == 0 || first[design] > id {
			first[design] = id
		}
	}
	cards := []int32{}
	for _, id := range first {
		cards = append(cards, id)
	}
	slices.Sort(cards)
	return cards
}

func fetchTree(player *gametest.Player, cardMasterId int32) []client.UserCardTrainingTreeCell {
	player.T.Helper()
	resp := response.FetchTrainingTreeResponse{}
	player.Call("/trainingTree/fetchTrainingTree", request.FetchTrainingTreeRequest{CardMasterId: cardMasterId}, &resp)
	return resp.UserCardTrainingTreeCellList.Slice
}

// Some accounts store cells 1 to 89 for every card, whatever the size of its tree.
func TestTreeOpensWithCellsBeyondItsDesign(t *testing.T) {
	const activatedAt = int64(1671437782)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gamedata := locale.Locales["en"].Gamedata
	cards := cardsOfEveryDesign(gamedata)
	if len(cards) < 2 {
		t.Fatal("the test needs trees of different sizes")
	}
	for _, card := range cards {
		for cell := 1; cell <= 89; cell++ {
			server.Exec("INSERT INTO u_card_training_tree_cell (user_id, card_master_id, cell_id, activated_at) VALUES (1001, ?, ?, ?)", card, cell, activatedAt)
		}
	}
	expectFullTrees := func() {
		t.Helper()
		for _, card := range cards {
			cells := fetchTree(player, card)
			if len(cells) != int(gamedata.TrainingTree[card].Design().CellCount)-1 {
				t.Errorf("card %d: %d open tiles in a tree of %d cells", card, len(cells), gamedata.TrainingTree[card].Design().CellCount)
			}
			for i, cell := range cells {
				if cell.CellId != int32(i+1) || cell.ActivatedAt != activatedAt {
					t.Fatalf("card %d: unexpected tile %+v", card, cell)
				}
			}
		}
	}
	expectFullTrees()

	user_training_tree.FixUsersTrainingTrees()
	expectFullTrees()
	for _, card := range cards {
		if server.Count("u_card_training_tree_cell", "card_master_id = ? AND cell_id >= ?", card, gamedata.TrainingTree[card].Design().CellCount) != 0 {
			t.Errorf("card %d still has cells that are not in its tree", card)
		}
	}
}

func storedCard(player *gametest.Player, cardMasterId int32) client.UserCard {
	player.T.Helper()
	card := client.UserCard{}
	exist, err := player.Engine.Table("u_card").Where("user_id = ? AND card_master_id = ?", player.UserId, cardMasterId).Get(&card)
	if err != nil || !exist {
		player.T.Fatalf("card %d: %v", cardMasterId, err)
	}
	return card
}

// wallet returns everything that practice can cost, with an amount of 0 in the keys.
func wallet(player *gametest.Player) map[client.Content]int32 {
	player.T.Helper()
	contents := []client.Content{}
	if err := player.Engine.Table("u_content").Where("user_id = ?", player.UserId).Find(&contents); err != nil {
		player.T.Fatal(err)
	}
	status := client.UserStatus{}
	if _, err := player.Engine.Table("u_status").Where("user_id = ?", player.UserId).Get(&status); err != nil {
		player.T.Fatal(err)
	}
	contents = append(contents, item.StarGem.Amount(status.FreeSnsCoin), item.Gold.Amount(status.GameMoney))
	result := map[client.Content]int32{}
	for _, content := range contents {
		result[content.Amount(0)] = content.ContentAmount
	}
	return result
}

func activate(player *gametest.Player, cardMasterId, payType int32, cellIds ...int32) []client.UserCardTrainingTreeCell {
	player.T.Helper()
	resp := response.ActivateTrainingTreeCellResponse{}
	player.Call("/trainingTree/activateTrainingTreeCell", request.ActivateTrainingTreeCellRequest{
		CardMasterId: cardMasterId, CellMasterIds: generic.List[int32]{Slice: cellIds}, PayType: payType,
	}, &resp)
	return resp.UserCardTrainingTreeCellList.Slice
}

func cellRange(first, last int32) []int32 {
	cells := []int32{}
	for cell := first; cell <= last; cell++ {
		cells = append(cells, cell)
	}
	return cells
}

func expectWallet(player *gametest.Player, expected map[client.Content]int32) {
	player.T.Helper()
	for content, amount := range wallet(player) {
		if amount != expected[content] {
			player.T.Errorf("%d left of content type %d, id %d, expected %d", amount, content.ContentType, content.ContentId, expected[content])
		}
	}
}

// The game can still show a tile as closed after the WebUI activated it.
func TestActiveTilesAreNotActivatedAgain(t *testing.T) {
	gametest.UseResourceConfig(t, "original")
	cards := cardsOfEveryDesign(locale.Locales["en"].Gamedata)
	card, miscounted := cards[0], cards[1]
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	lastCell := locale.Locales["en"].Gamedata.TrainingTree[card].Design().CellCount - 1

	activate(player, card, enum.TrainingTreePayTypeItem, cellRange(1, 50)...)
	trained, left := storedCard(player, card), wallet(player)
	if trained.TrainingActivatedCellCount != 50 || trained.TrainingLife == 0 {
		t.Fatalf("the card was not trained: %+v", trained)
	}
	if cells := activate(player, card, enum.TrainingTreePayTypeItem, cellRange(31, 50)...); len(cells) != 50 {
		t.Errorf("the response shows %d active tiles", len(cells))
	}
	if again := storedCard(player, card); again != trained {
		t.Errorf("the card changed:\n%+v\n%+v", trained, again)
	}
	expectWallet(player, left)

	// some tiles are new, and one of them is in the request twice
	activate(player, card, enum.TrainingTreePayTypeItem, append(cellRange(41, lastCell), lastCell)...)
	full := storedCard(player, card)
	if full.TrainingActivatedCellCount != lastCell || !full.IsAllTrainingActivated {
		t.Errorf("%d of %d tiles are active, fully trained: %v", full.TrainingActivatedCellCount, lastCell, full.IsAllTrainingActivated)
	}

	// The count of a card can be too high because tiles were counted twice. It is
	// fully trained once every tile is active, not before and not never.
	lastCell = locale.Locales["en"].Gamedata.TrainingTree[miscounted].Design().CellCount - 1
	player.Exec("UPDATE u_card SET training_activated_cell_count = ? WHERE card_master_id = ?", lastCell-1, miscounted)
	activate(player, miscounted, enum.TrainingTreePayTypeItem, 1)
	if storedCard(player, miscounted).IsAllTrainingActivated {
		t.Error("a card with one active tile is fully trained")
	}
	activate(player, miscounted, enum.TrainingTreePayTypeItem, cellRange(2, lastCell)...)
	if !storedCard(player, miscounted).IsAllTrainingActivated {
		t.Error("a card with every tile active is not fully trained")
	}
}

func TestTilesArePaidWithTheChosenCurrency(t *testing.T) {
	card := cardsOfEveryDesign(locale.Locales["en"].Gamedata)[0]
	cells := locale.Locales["en"].Gamedata.TrainingTree[card].TrainingTreeMapping.TrainingTreeCellContents
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) { // an item is only stored once its amount changes
		for _, cell := range cells[1:31] {
			for _, resource := range cell.TrainingTreeCellItemSet.Resources {
				user_content.AddContent(session, resource)
			}
		}
	})
	expect := func(config string, payType int32, cellIds []int32, cost map[client.Content]int32) {
		t.Helper()
		gametest.UseResourceConfig(t, config)
		expected := wallet(player)
		for content, amount := range cost {
			expected[content] -= amount
		}
		if active := activate(player, card, payType, cellIds...); len(active) != int(cellIds[len(cellIds)-1]) {
			t.Errorf("%d tiles are active after tile %d", len(active), cellIds[len(cellIds)-1])
		}
		expectWallet(player, expected)
	}
	items := map[client.Content]int32{}
	for _, cell := range cells[1:6] {
		for _, resource := range cell.TrainingTreeCellItemSet.Resources {
			if resource.ContentType == enum.ContentTypeGameMoney {
				resource = item.Gold.Amount(resource.ContentAmount)
			}
			items[resource.Amount(0)] += resource.ContentAmount
		}
	}
	gems := item.StarGem.Amount(0)
	// there is no star gem reward before tile 33
	expect("original", enum.TrainingTreePayTypeItem, cellRange(1, 5), items)
	expect("original", enum.TrainingTreePayTypeSnsCoin, cellRange(6, 15), map[client.Content]int32{gems: 10})
	expect("original", enum.TrainingTreePayTypeSnsCoin, cellRange(11, 20), map[client.Content]int32{gems: 5})
	expect("free", enum.TrainingTreePayTypeSnsCoin, cellRange(21, 25), nil)
	expect("free", enum.TrainingTreePayTypeItem, cellRange(26, 30), nil)
}
