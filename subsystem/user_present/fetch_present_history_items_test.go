package user_present_test

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/item"
	"elichika/locale"
	"elichika/subsystem/user_present"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

func TestPresentHistoryShowsTheSameTextAsThePresent(t *testing.T) {
	server := gametest.NewServer(t)
	for userId, language := range map[int32]string{1001: "en", 1002: "ko"} {
		player := server.NewPlayer(userId, language)
		player.Update(func(session *userdata.Session) {
			user_present.AddPresent(session, client.PresentItem{
				Content:          item.SkipTicket.Amount(1),
				PresentRouteType: enum.PresentRouteTypeLoginBonus,
				ParamServer:      generic.NewNullable(client.LocalizedText{DotUnderText: "daily_login_bonus"}),
			})
		})
		present := fetch(player).PresentItems.Slice[0]
		result := receive(player, present.Id)
		history := result.PresentHistoryItems.Slice[0]
		if present.ParamServer.Value.DotUnderText == "daily_login_bonus" || history.ParamServer != present.ParamServer {
			t.Errorf("%s: the present is %q, the history is %q", language, present.ParamServer.Value.DotUnderText, history.ParamServer.Value.DotUnderText)
		}
		if again := fetch(player).PresentHistoryItems.Slice[0]; again.ParamServer != present.ParamServer {
			t.Errorf("%s: the reopened history is %q", language, again.ParamServer.Value.DotUnderText)
		}
	}
}

// the rewards of a tower store the finished title instead of dictionary keys
func TestTowerTitleKeepsItsSpaces(t *testing.T) {
	server := gametest.NewServer(t)
	for userId, language := range map[int32]string{1001: "en", 1002: "ja"} {
		player := server.NewPlayer(userId, language)
		titles := map[int32]string{}
		player.Update(func(session *userdata.Session) {
			for towerId, tower := range session.Gamedata.Tower {
				titles[towerId] = tower.Title.DotUnderText
				user_present.AddPresent(session, client.PresentItem{
					Content:          item.SkipTicket.Amount(1),
					PresentRouteType: enum.PresentRouteTypeTowerClearReward,
					PresentRouteId:   generic.NewNullable(towerId),
					ParamServer:      generic.NewNullable(tower.Title),
				})
			}
		})
		if language == "en" && titles[33003] != "Dream Live Parade: Nijigasaki" {
			t.Fatalf("unexpected title %q", titles[33003])
		}
		ids := []int32{}
		for _, present := range fetch(player).PresentItems.Slice {
			ids = append(ids, present.Id)
			if title := titles[present.PresentRouteId.Value]; present.ParamServer.Value.DotUnderText != title {
				t.Errorf("the present is %q instead of %q", present.ParamServer.Value.DotUnderText, title)
			}
		}
		history := receive(player, ids...).PresentHistoryItems.Slice
		if len(titles) == 0 || len(history) != len(titles) {
			t.Fatalf("%d history items for %d towers", len(history), len(titles))
		}
		for _, received := range history {
			if title := titles[received.PresentRouteId.Value]; received.ParamServer.Value.DotUnderText != title {
				t.Errorf("the history is %q instead of %q", received.ParamServer.Value.DotUnderText, title)
			}
		}
	}
}

// The dictionary keeps the texts it has looked up in a map, and Go stops the whole server when two requests
// use a map at the same time. Requests only wait for each other while they hold the user database.
func TestReceiveLooksUpTheHistoryTextsWhileItHoldsTheDatabase(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	player.Update(func(session *userdata.Session) {
		user_present.AddPresent(session, client.PresentItem{
			Content:          item.SkipTicket.Amount(1),
			PresentRouteType: enum.PresentRouteTypeLoginBonus,
			ParamServer:      generic.NewNullable(client.LocalizedText{DotUnderText: "k.m_dic_member_name_1 birthday_login_bonus"}),
		})
	})

	// the lookup of the name has to wait for the only connection of its dictionary
	dictionary := locale.Locales["en"].Dictionary
	delete(dictionary.ClientDictionary, "k.m_dic_member_name_1")
	names := dictionary.Dictionaries["k"]
	names.SetMaxOpenConns(1)
	defer names.SetMaxOpenConns(50)
	connection := names.NewSession()
	defer connection.Close()
	if err := connection.Begin(); err != nil {
		t.Fatal(err)
	}
	waiting := names.DB().Stats().WaitCount

	history := make(chan []client.PresentHistoryItem)
	go func() {
		history <- receive(player, 1).PresentHistoryItems.Slice
	}()
	for deadline := time.Now().Add(20 * time.Second); names.DB().Stats().WaitCount == waiting; time.Sleep(time.Millisecond) {
		if time.Now().After(deadline) {
			t.Fatal("the name was not looked up")
		}
	}
	if server.Engine.DB().Stats().InUse != 1 {
		t.Error("another request can use the dictionary at the same time")
	}
	connection.Close()
	if items := <-history; len(items) != 1 || items[0].ParamServer.Value.DotUnderText != "Honoka Kosaka Birthday Login Bonus" {
		t.Error("unexpected history: ", items)
	}
}
