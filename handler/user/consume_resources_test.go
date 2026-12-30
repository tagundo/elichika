package user_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/item"
	"elichika/serverstate"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_event/marathon"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

const (
	marathonEventId = int32(30001)
	skippedLiveId   = int32(10001101)
	insightPinId    = int32(1500)
	insightBulbId   = int32(1400)
)

func startedMarathon(t *testing.T) {
	t.Helper()
	now := time.Now().Unix()
	gametest.UseEventState(t, []serverstate.EventActive{{
		EventId: marathonEventId, EventType: enum.EventType1Marathon,
		StartAt: now - 1000, ExpiredAt: now + 1000, ResultAt: now + 2000, EndAt: now + 3000,
	}}, nil)
}

// owned returns everything that can be counted: the gems, the other currencies and all items.
func owned(player *gametest.Player) map[client.Content]int32 {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	amounts := map[client.Content]int32{
		item.StarGem.Amount(0):                          session.UserStatus.FreeSnsCoin + session.UserStatus.AppleSnsCoin + session.UserStatus.GoogleSnsCoin,
		item.Gold.Amount(0):                             session.UserStatus.GameMoney,
		item.EXP.Amount(0):                              session.UserStatus.CardExp,
		{ContentType: enum.ContentTypeSubscriptionCoin}: session.UserStatus.SubscriptionCoin,
	}
	contents := []client.Content{}
	if err := session.Db.Table("u_content").Where("user_id = ?", player.UserId).Find(&contents); err != nil {
		player.T.Fatal(err)
	}
	for _, content := range contents {
		amounts[content.Amount(0)] = content.ContentAmount
	}
	return amounts
}

// spent returns what a request took away.
func spent(player *gametest.Player, use func()) map[client.Content]int32 {
	player.T.Helper()
	before := owned(player)
	use()
	after := owned(player)
	missing := map[client.Content]int32{}
	for content, amount := range before {
		if after[content] < amount {
			missing[content] = amount - after[content]
		}
	}
	return missing
}

func expectSpent(t *testing.T, name string, got map[client.Content]int32, expected ...client.Content) {
	t.Helper()
	same := len(got) == len(expected)
	for _, content := range expected {
		same = same && got[content.Amount(0)] == content.ContentAmount
	}
	if !same {
		t.Errorf("%s took %+v instead of %+v", name, got, expected)
	}
}

func TestOnlyTheFreeSettingKeepsWhatIsUsed(t *testing.T) {
	startedMarathon(t)
	for _, setting := range []string{"original", "comfortable", "free"} {
		t.Run(setting, func(t *testing.T) {
			gametest.UseResourceConfig(t, setting)
			player := gametest.NewServer(t).NewPlayer(1001, "en")
			booster := client.Content{ContentType: enum.ContentTypeEventMarathonBooster}
			pin := client.Content{ContentType: enum.ContentTypeLessonEnhancingItem, ContentId: insightPinId}
			bulb := client.Content{ContentType: enum.ContentTypeLessonEnhancingItem, ContentId: insightBulbId}
			player.Update(func(session *userdata.Session) {
				booster.ContentId = session.Gamedata.EventMarathon[marathonEventId].BoosterItemId
				for _, content := range []client.Content{booster.Amount(50), pin.Amount(20), bulb.Amount(2), item.SkipTicket.Amount(100)} {
					user_content.UpdateUserContent(session, content)
				}
			})
			// what is expected in the two settings that use things up
			cost := func(contents ...client.Content) []client.Content {
				if setting == "free" {
					return nil
				}
				return contents
			}

			model := response.UserModelResponse{}
			expectSpent(t, "accessory slots", spent(player, func() {
				player.Call("/user/addAccessoryBoxLimit", request.AddAccessoryBoxLimitRequest{Count: 3}, &model)
			}), cost(item.StarGem.Amount(30))...)
			if slots := model.UserModel.UserStatus.AccessoryBoxAdditional; slots != 30 {
				t.Errorf("got %d accessory slots instead of 30", slots)
			}

			lesson := response.ExecuteLessonResponse{}
			expectSpent(t, "a training", spent(player, func() {
				player.Call("/lesson/executeLesson", request.ExecuteLessonRequest{
					ExecuteLessonIds:   generic.Array[int32]{Slice: []int32{1, 2, 3}},
					ConsumedContentIds: generic.Array[int32]{Slice: []int32{insightPinId, insightBulbId}},
					SelectedDeckId:     1,
					IsThreeTimes:       true,
				}, &lesson)
			}), cost(pin.Amount(3), bulb.Amount(2))...)
			// the game shows the amounts of this answer
			stored := owned(player)
			for _, support := range []client.Content{pin, bulb} {
				shown := lesson.UserModelDiff.UserLessonEnhancingItemByItemId.GetOnly(support.ContentId)
				if shown == nil || shown.Amount != stored[support] {
					t.Errorf("the training shows %+v of item %d instead of %d", shown, support.ContentId, stored[support])
				}
			}

			expectSpent(t, "a skipped event live", spent(player, func() {
				player.Call("/live/skip", request.SkipLiveRequest{
					LiveDifficultyMasterId: skippedLiveId, DeckId: 1, TicketUseCount: 4,
					LiveEventMarathonStatus: generic.NewNullable(client.LiveEventMarathonStatus{EventId: marathonEventId, IsUseEventMarathonBooster: true}),
				}, nil)
			}), cost(item.SkipTicket.Amount(4), booster.Amount(4))...)

			// the event starts again: old boosters are only cleared where they are used up
			expectSpent(t, "the start of the event", spent(player, func() {
				session := player.Session()
				defer session.Close()
				marathon.StartEventMarathon(session.Db, marathonEventId)
				session.Finalize()
			}), cost(booster.Amount(46))...)
			if setting != "free" && player.Count("u_content", "content_type = ? AND content_id = ?", booster.ContentType, booster.ContentId) != 0 {
				t.Error("the boosters of the last event are still there")
			}
		})
	}
}
