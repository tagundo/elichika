package emblem_test

import (
	"elichika/client"
	"elichika/client/response"
	"elichika/tests/gametest"

	"context"
	"reflect"
	"testing"

	"xorm.io/xorm/contexts"
)

// statementCounter counts the SQL statements of a server from the moment it is added
type statementCounter int

func (counter *statementCounter) BeforeProcess(hook *contexts.ContextHook) (context.Context, error) {
	*counter++
	return hook.Ctx, nil
}

func (counter *statementCounter) AfterProcess(*contexts.ContextHook) error { return nil }

func storedEmblems(player *gametest.Player) map[int32]client.UserEmblem {
	player.T.Helper()
	result := map[int32]client.UserEmblem{}
	if err := player.Engine.Table("u_emblem").Where("user_id = ?", player.UserId).Find(&result); err != nil {
		player.T.Fatal(err)
	}
	return result
}

func TestTitleListClearsTheNewFlagsWithoutRewritingTheTitles(t *testing.T) {
	server := gametest.NewServer(t)
	player, other := server.NewPlayer(1001, "en"), server.NewPlayer(1002, "en")
	server.Exec("UPDATE u_emblem SET is_new = (emblem_m_id IN (SELECT emblem_m_id FROM u_emblem LIMIT 3))")
	server.Exec("UPDATE u_emblem SET emblem_param = '\"7\"' WHERE emblem_m_id = (SELECT MAX(emblem_m_id) FROM u_emblem)")
	before, otherBefore := storedEmblems(player), storedEmblems(other)

	seen := map[int32]client.UserEmblem{}
	for id, emblem := range before {
		emblem.IsNew = false
		seen[id] = emblem
	}
	for _, expectedNew := range []int{3, 0} {
		counter := new(statementCounter)
		server.Engine.AddHook(counter)
		resp := response.FetchEmblemResponse{}
		player.Call("/emblem/fetchEmblem", nil, &resp)
		if *counter > 50 {
			t.Errorf("opening the title list took %d statements", *counter)
		}

		shown := map[int32]client.UserEmblem{}
		for id, emblem := range resp.UserModel.UserEmblemByEmblemId.Map {
			shown[id] = *emblem
		}
		if !reflect.DeepEqual(shown, seen) {
			t.Errorf("the response has %d titles that differ from the %d stored ones", len(shown), len(seen))
		}
		newCount, listed := 0, map[int32]bool{}
		for _, flag := range resp.EmblemIsNewDataList.Slice {
			listed[flag.EmblemMasterId] = true
			if flag.IsNew {
				newCount++
				if !before[flag.EmblemMasterId].IsNew {
					t.Errorf("title %d is not new", flag.EmblemMasterId)
				}
			}
		}
		if newCount != expectedNew || len(listed) != len(seen) || resp.EmblemIsNewDataList.Size() != len(seen) {
			t.Errorf("%d new titles, expected %d, list of %d for %d titles", newCount, expectedNew, resp.EmblemIsNewDataList.Size(), len(seen))
		}
		if stored := storedEmblems(player); !reflect.DeepEqual(stored, seen) {
			t.Error("the stored titles are not the same ones without the new flag")
		}
	}
	if !reflect.DeepEqual(storedEmblems(other), otherBefore) {
		t.Error("the titles of another player changed")
	}
}
