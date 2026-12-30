package user_live_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/generic"
	"elichika/tests/gametest"

	"maps"
	"testing"
)

type bondResult struct {
	Result struct {
		MemberLoveStatuses generic.Dictionary[int32, client.LiveResultMemberLoveStatus] `json:"member_love_statuses"`
	} `json:"live_result"`
	SkipResult struct {
		MemberLoveStatuses generic.Dictionary[int32, client.LiveResultMemberLoveStatus] `json:"member_love_statuses"`
	} `json:"skip_live_result"`
}

// lovePoints returns the stored bond of every member.
func lovePoints(player *gametest.Player) map[int32]int32 {
	player.T.Helper()
	members := []client.UserMember{}
	if err := player.Engine.Table("u_member").Where("user_id = ?", player.UserId).Find(&members); err != nil {
		player.T.Fatal(err)
	}
	points := map[int32]int32{}
	for _, member := range members {
		points[member.MemberMasterId] = member.LovePoint
	}
	return points
}

func gainedLove(player *gametest.Player, play func()) map[int32]int32 {
	player.T.Helper()
	before := lovePoints(player)
	play()
	gained := map[int32]int32{}
	for memberId, points := range lovePoints(player) {
		if points != before[memberId] {
			gained[memberId] = points - before[memberId]
		}
	}
	return gained
}

func shownLove(t *testing.T, statuses generic.Dictionary[int32, client.LiveResultMemberLoveStatus]) map[int32]int32 {
	t.Helper()
	shown := map[int32]int32{}
	for cardMasterId, status := range statuses.Map {
		shown[cardMasterId] = status.RewardLovePoint
	}
	return shown
}

func TestPlayedAndSkippedLivesGiveTheSameBond(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	cards := deckCards(player)
	statsByPosition := generic.Dictionary[int32, client.LiveCardStat]{}
	for i, cardMasterId := range cards {
		statsByPosition.Set(int32(i), client.LiveCardStat{CardMasterId: cardMasterId, AppealCount: 1})
	}
	for _, live := range []struct {
		name             string
		liveDifficultyId int32
		centers          map[int32]bool // by position
		centerBonus      int32
	}{
		{"one center", 10001101, map[int32]bool{0: true}, 4},
		{"two centers", 10014101, map[int32]bool{1: true, 2: true}, 2},
		{"no center", 13001101, nil, 0},
	} {
		expected := map[int32]int32{}
		for i, cardMasterId := range cards {
			expected[cardMasterId] = 12
			if live.centers[int32(i)] {
				expected[cardMasterId] += live.centerBonus
			}
		}
		result := bondResult{}
		skipped := gainedLove(player, func() {
			player.Call("/live/skip", request.SkipLiveRequest{LiveDifficultyMasterId: live.liveDifficultyId, DeckId: deckId, TicketUseCount: 1}, &result)
		})
		if shown := shownLove(t, result.SkipResult.MemberLoveStatuses); !maps.Equal(shown, expected) {
			t.Fatalf("%s: a skipped live shows %v instead of %v", live.name, shown, expected)
		}
		for name, stats := range map[string]generic.Dictionary[int32, client.LiveCardStat]{
			"card ids": cardStats(player), "positions": statsByPosition,
		} {
			result = bondResult{}
			played := gainedLove(player, func() {
				started := startLive(player, request.StartLiveRequest{LiveDifficultyId: live.liveDifficultyId})
				player.Call("/live/finish", finishRequest(started, 100000, 0, stats), &result)
			})
			if shown := shownLove(t, result.Result.MemberLoveStatuses); !maps.Equal(shown, expected) {
				t.Fatalf("%s, results by %s: a played live shows %v instead of %v", live.name, name, shown, expected)
			}
			if !maps.Equal(played, skipped) {
				t.Fatalf("%s, results by %s: a played live gives %v, a skipped one %v", live.name, name, played, skipped)
			}
		}
	}
}
