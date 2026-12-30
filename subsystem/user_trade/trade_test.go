package user_trade_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/enum"
	"elichika/item"
	"elichika/serverstate"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_trade"
	"elichika/tests/gametest"
	"elichika/userdata"

	"context"
	"math"
	"testing"
	"time"

	"xorm.io/xorm/contexts"
)

const (
	macaronProduct    = int32(1200005)  // 30 training items for 1000000 gold
	skipTicketProduct = int32(21004010) // 5 skip tickets for 1 point
	goldProduct       = int32(50001005) // 1000 gold for 3 points
	cardProduct       = int32(32500140) // 1 card for 300000 points
	costumeProduct    = int32(400101)   // a costume for 1 point

	miningEventId     = int32(31022)
	eventCardProduct  = int32(31022007) // 1 card for 70000 points, 3 in stock
	eventCardMasterId = int32(402082005)
)

var (
	macaron    = client.Content{ContentType: enum.ContentTypeTrainingMaterial, ContentId: 1950}
	skipTicket = client.Content{ContentType: enum.ContentTypeLiveSkipTicket, ContentId: 16001}
)

func trade(player *gametest.Player, productId, count int32) response.ExecuteTradeResponse {
	player.T.Helper()
	result := response.ExecuteTradeResponse{}
	player.Call("/trade/executeTrade", map[string]any{"product_id": productId, "trade_count": count}, &result)
	return result
}

func tradedCount(player *gametest.Player, trades []client.Trade, productId int32) int32 {
	player.T.Helper()
	for _, trade := range trades {
		for _, product := range trade.Products.Slice {
			if product.ProductId == productId {
				return product.TradedCount
			}
		}
	}
	player.T.Fatalf("product %d is not in the response", productId)
	return 0
}

// amount returns what the player owns after the last request
func amount(player *gametest.Player, content client.Content) int32 {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	if content.ContentType == enum.ContentTypeGameMoney {
		return session.UserStatus.GameMoney
	}
	return user_content.GetUserContentByContent(session, content).ContentAmount
}

func source(player *gametest.Player, productId int32) client.Content {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	product := session.Gamedata.TradeProduct[productId]
	trade := session.Gamedata.Trade[product.TradeId]
	if trade == nil {
		eventTrade := session.Gamedata.EventMining[product.TradeId].Trade
		return client.Content{ContentType: eventTrade.SourceContentType, ContentId: eventTrade.SourceContentId}
	}
	return client.Content{ContentType: trade.SourceContentType, ContentId: trade.SourceContentId}
}

func startMiningEvent(t *testing.T) {
	t.Helper()
	now := time.Now().Unix()
	gametest.UseEventState(t, []serverstate.EventActive{{
		EventId: miningEventId, EventType: enum.EventType1Mining,
		StartAt: now - 1000, ExpiredAt: now + 1000, ResultAt: now + 2000, EndAt: now + 3000,
	}}, nil)
}

func TestTradeGivesTheAmountOfTheProductForEveryTrade(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	for _, test := range []struct {
		productId     int32
		content       client.Content
		gained, price int32
	}{
		{macaronProduct, macaron, 60, 2000000},
		{skipTicketProduct, skipTicket, 10, 2},
		{goldProduct, item.Gold, 2000, 6},
	} {
		currency := source(player, test.productId)
		content, money := amount(player, test.content), amount(player, currency)
		result := trade(player, test.productId, 2)
		if gained := amount(player, test.content) - content; gained != test.gained {
			t.Errorf("product %d: got %d items instead of %d", test.productId, gained, test.gained)
		}
		if paid := money - amount(player, currency); paid != test.price {
			t.Errorf("product %d: paid %d instead of %d", test.productId, paid, test.price)
		}
		if count := tradedCount(player, result.Trades.Slice, test.productId); count != 2 {
			t.Errorf("product %d: the shop shows %d trades instead of 2", test.productId, count)
		}
		if result.IsSendPresentBox {
			t.Errorf("product %d: nothing was sent to the present box", test.productId)
		}
	}
}

func TestTradeSendsEveryCopyOfACard(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	startMiningEvent(t)
	player := server.NewPlayer(1001, "en")
	for _, test := range []struct{ productId, count, cardMasterId, price int32 }{
		{cardProduct, 8, 400083003, 2400000},
		{eventCardProduct, 3, eventCardMasterId, 210000},
	} {
		currency := source(player, test.productId)
		money := amount(player, currency)
		result := trade(player, test.productId, test.count)
		if presents := server.Count("u_present_item", "user_id = 1001 AND content_id = ? AND content_amount = 1", test.cardMasterId); presents != int(test.count) {
			t.Errorf("product %d: %d presents instead of %d", test.productId, presents, test.count)
		}
		if paid := money - amount(player, currency); paid != test.price {
			t.Errorf("product %d: paid %d instead of %d", test.productId, paid, test.price)
		}
		if count := tradedCount(player, result.Trades.Slice, test.productId); count != test.count {
			t.Errorf("product %d: the shop shows %d trades instead of %d", test.productId, count, test.count)
		}
		if !result.IsSendPresentBox {
			t.Errorf("product %d: the player is not told to look in the present box", test.productId)
		}
	}
}

func TestMultiTradeGivesTheAmountOfEveryProduct(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	macarons := amount(player, macaron)
	result := response.ExecuteTradeResponse{}
	player.Call("/trade/executeMultiTrade", map[string]any{"trade_orders": []client.TradeOrder{
		{ProductId: macaronProduct, TradeCount: 2}, {ProductId: cardProduct, TradeCount: 2},
	}}, &result)
	if gained := amount(player, macaron) - macarons; gained != 60 {
		t.Errorf("got %d training items instead of 60", gained)
	}
	if cards := server.Count("u_present_item", "user_id = 1001 AND content_type = ?", enum.ContentTypeCard); cards != 2 {
		t.Errorf("got %d cards instead of 2", cards)
	}
	if !result.IsSendPresentBox {
		t.Error("the player is not told to look in the present box")
	}
}

// An item that can only be owned once is paid once, and the cards of one request fit on one page of the present box.
func TestTradeCountIsLimitedForCostumesAndCards(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	for _, test := range []struct{ productId, count, made int32 }{
		{costumeProduct, 3, 1},
		{cardProduct, 201, 200},
	} {
		session := player.Session()
		price := session.Gamedata.TradeProduct[test.productId].SourceAmount
		session.Close()
		currency := source(player, test.productId)
		money := amount(player, currency)
		result := trade(player, test.productId, test.count)
		if count := tradedCount(player, result.Trades.Slice, test.productId); count != test.made {
			t.Errorf("product %d: the shop shows %d trades instead of %d", test.productId, count, test.made)
		}
		if paid := money - amount(player, currency); paid != price*test.made {
			t.Errorf("product %d: paid %d instead of %d", test.productId, paid, price*test.made)
		}
	}
	if presents := server.Count("u_present_item", "user_id = 1001 AND content_type = ?", enum.ContentTypeCard); presents != 200 {
		t.Errorf("%d cards were sent instead of 200", presents)
	}
}

// Only the trades that fit into the item limits are made, and only those are paid.
func TestTradeCountIsLimitedToWhatCanBeDelivered(t *testing.T) {
	server := gametest.NewServer(t)
	gametest.UseResourceConfig(t, "original")
	player := server.NewPlayer(1001, "en")
	currency := source(player, goldProduct)
	player.Update(func(session *userdata.Session) {
		session.UserStatus.GameMoney = 0
		user_content.UpdateUserContent(session, currency.Amount(math.MaxInt32))
	})
	result := trade(player, goldProduct, 3000000)
	made := tradedCount(player, result.Trades.Slice, goldProduct)
	if gold := amount(player, item.Gold); made <= 0 || gold != made*1000 {
		t.Errorf("got %d gold for %d trades", gold, made)
	}
	if paid := math.MaxInt32 - amount(player, currency); paid != made*3 {
		t.Errorf("paid %d for %d trades", paid, made)
	}
}

type queryCounter struct{ count int }

func (counter *queryCounter) BeforeProcess(c *contexts.ContextHook) (context.Context, error) {
	counter.count++
	return c.Ctx, nil
}

func (counter *queryCounter) AfterProcess(*contexts.ContextHook) error { return nil }

func TestShopShowsOnlyTheCountsOfThePlayer(t *testing.T) {
	server := gametest.NewServer(t)
	startMiningEvent(t)
	buyer, other := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	trade(buyer, macaronProduct, 2)
	trade(buyer, eventCardProduct, 3)

	open := func(player *gametest.Player) []client.Trade {
		session := player.Session()
		defer session.Close()
		return user_trade.GetTrades(session, enum.TradeTypeTrade).Slice
	}
	// the response of the first player is still being written when the second one opens the shop
	buyerTrades, otherTrades := open(buyer), open(other)
	for _, productId := range []int32{macaronProduct, eventCardProduct} {
		if count := tradedCount(other, otherTrades, productId); count != 0 {
			t.Errorf("product %d: the other player sees %d trades", productId, count)
		}
	}
	if count := tradedCount(buyer, buyerTrades, macaronProduct); count != 2 {
		t.Errorf("the buyer sees %d trades instead of 2", count)
	}
	if count := tradedCount(buyer, buyerTrades, eventCardProduct); count != 3 {
		t.Errorf("the buyer sees %d event trades instead of 3", count)
	}

	counter := &queryCounter{}
	server.Engine.AddHook(counter)
	open(buyer)
	if counter.count > 20 {
		t.Errorf("opening the shop took %d queries", counter.count)
	}
}
