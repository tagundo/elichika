package user_story_linkage_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/subsystem/user_story_linkage"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

const firstCellId = int32(9000001)

func readStory(player *gametest.Player, cellId int32) {
	player.T.Helper()
	player.Call("/story/finishStoryLinkage", request.AddStoryLinkageRequest{CellId: cellId}, nil)
}

func rewards(player *gametest.Player) int {
	player.T.Helper()
	return player.Count("u_present_item", "user_id = ? AND present_route_type = ?", player.UserId, enum.PresentRouteTypeStoryLinkage)
}

func TestReadingALinkageStoryGivesItsRewardsOnce(t *testing.T) {
	for _, language := range []string{"en", "ko", "zh", "ja"} {
		t.Run(language, func(t *testing.T) {
			player := gametest.NewServer(t).NewPlayer(1001, language)
			readStory(player, firstCellId)
			presents := response.FetchPresentResponse{}
			player.Call("/present/fetch", nil, &presents)
			gems, count := int32(0), 0
			for _, present := range presents.PresentItems.Slice {
				if present.PresentRouteType != enum.PresentRouteTypeStoryLinkage {
					continue
				}
				count++
				if present.PresentRouteId.Value != firstCellId || present.ExpiredAt.HasValue || !present.IsNew {
					t.Errorf("wrong present: %+v", present)
				}
				if present.Content.ContentType == enum.ContentTypeSnsCoin {
					gems += present.Content.ContentAmount
				}
			}
			if count < 2 || gems != 20 {
				t.Fatalf("%d presents with %d gems", count, gems)
			}
			readStory(player, firstCellId)
			player.Update(func(session *userdata.Session) {
				user_story_linkage.FinishStoryLinkage(session, firstCellId)
			})
			if rewards(player) != count || player.Count("u_story_linkage", "user_id = ?", player.UserId) != 1 {
				t.Errorf("reading it again changed the presents to %d", rewards(player))
			}
			player.Update(func(session *userdata.Session) {
				user_story_linkage.FinishStoryLinkage(session, firstCellId+1)
				next := rewardCount(session)
				user_story_linkage.FinishStoryLinkage(session, firstCellId+1)
				if rewardCount(session) != next || next <= count {
					t.Errorf("a doubled request changed %d presents to %d", next, rewardCount(session))
				}
			})
		})
	}
}

func rewardCount(session *userdata.Session) int {
	count, err := session.Db.Table("u_present_item").
		Where("user_id = ? AND present_route_type = ?", session.UserId, enum.PresentRouteTypeStoryLinkage).Count(&client.PresentItem{})
	if err != nil {
		panic(err)
	}
	return int(count)
}

func TestLinkageStoriesReadBeforeTheUpdateGiveNothing(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	player.Exec("INSERT INTO u_story_linkage (user_id, story_linkage_cell_master_id) VALUES (?, ?)", player.UserId, firstCellId)
	readStory(player, firstCellId)
	if rewards(player) != 0 || player.Count("u_story_linkage", "user_id = ?", player.UserId) != 1 {
		t.Fatalf("%d presents for a story that was already read", rewards(player))
	}
	readStory(player, 1)
	if rewards(player) != 0 || player.Count("u_story_linkage", "user_id = ?", player.UserId) != 1 {
		t.Fatal("an unknown story was stored")
	}
}

func TestEveryLinkageStoryHasRewards(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "ja")
	player.Update(func(session *userdata.Session) {
		gems := int32(0)
		for id, cell := range session.Gamedata.StoryLinkageCell {
			if len(cell.FirstClearRewards) == 0 {
				t.Errorf("story %d has no rewards", id)
			}
			for _, content := range cell.FirstClearRewards {
				if content.ContentType == enum.ContentTypeSnsCoin {
					gems += content.ContentAmount
				}
			}
			user_story_linkage.FinishStoryLinkage(session, id)
		}
		if len(session.Gamedata.StoryLinkageCell) != 26 || gems != 460 {
			t.Errorf("%d stories with %d gems", len(session.Gamedata.StoryLinkageCell), gems)
		}
	})
	if rewards(player) != 488 {
		t.Errorf("%d presents", rewards(player))
	}
}
