package user_live_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_live"
	"elichika/tests/gametest"
	"elichika/userdata"
	"elichika/userdata/database"

	"testing"
	"time"
)

func skipLive(player *gametest.Player, liveDifficultyId, tickets int32) client.UserLiveDifficulty {
	player.T.Helper()
	result := response.SkipLiveResponse{}
	player.Call("/live/skip", request.SkipLiveRequest{LiveDifficultyMasterId: liveDifficultyId, DeckId: deckId, TicketUseCount: tickets}, &result)
	record := storedLive(player, liveDifficultyId)
	shown := result.UserModelDiff.UserLiveDifficultyByDifficultyId.GetOnly(liveDifficultyId)
	if shown == nil || *shown != record {
		player.T.Errorf("song %d: the answer has %+v instead of %+v", liveDifficultyId, shown, record)
	}
	return record
}

func storedLive(player *gametest.Player, liveDifficultyId int32) client.UserLiveDifficulty {
	player.T.Helper()
	record := client.UserLiveDifficulty{}
	_, err := player.Engine.Table("u_live_difficulty").Where("user_id = ? AND live_difficulty_id = ?", player.UserId, liveDifficultyId).Get(&record)
	if err != nil {
		player.T.Fatal(err)
	}
	return record
}

func cardStat(player *gametest.Player, cardMasterId int32) database.UserCardPlayCountStat {
	player.T.Helper()
	stat := database.UserCardPlayCountStat{}
	_, err := player.Engine.Table("u_card_play_count_stat").Where("user_id = ? AND card_master_id = ?", player.UserId, cardMasterId).Get(&stat)
	if err != nil {
		player.T.Fatal(err)
	}
	return stat
}

// missionCounts returns the progress of the goals with this condition for the song.
func missionCounts(player *gametest.Player, conditionType, param int32) map[int32]int32 {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	missions := []client.UserMission{}
	if err := session.Db.Table("u_mission").Where("user_id = ? AND is_received_reward = 0", player.UserId).Find(&missions); err != nil {
		player.T.Fatal(err)
	}
	counts := map[int32]int32{}
	for _, mission := range missions {
		master := session.Gamedata.Mission[mission.MissionMId]
		if master.MissionClearConditionType == conditionType &&
			(master.MissionClearConditionParam1 == nil || *master.MissionClearConditionParam1 == param) {
			counts[mission.MissionMId] = mission.MissionCount
		}
	}
	return counts
}

// todaysSong returns a daily song that can be played on this day of the week.
func todaysSong(session *userdata.Session) int32 {
	for liveDifficultyId, liveDifficulty := range session.Gamedata.LiveDifficulty {
		if liveDifficulty.UnlockPattern == enum.LiveUnlockPatternDaily && liveDifficulty.IsCountTarget &&
			user_live.GetLiveDailyMasterId(session, liveDifficulty.Live.LiveId) != nil {
			return liveDifficultyId
		}
	}
	return 0
}

func gems(player *gametest.Player) int32 {
	player.T.Helper()
	session := player.Session()
	defer session.Close()
	return session.UserStatus.FreeSnsCoin + session.UserStatus.AppleSnsCoin + session.UserStatus.GoogleSnsCoin
}

func TestSkipTicketsCountAsClears(t *testing.T) {
	for _, song := range []struct {
		name             string
		liveDifficultyId int32
		inProfile        bool
	}{
		{"normal song", 10001101, true},
		{"song that is not counted in the profile", 12088101, false},
		{"daily song", 0, true},
	} {
		t.Run(song.name, func(t *testing.T) {
			gametest.UseResourceConfig(t, "original")
			player := gametest.NewServer(t).NewPlayer(1001, "en")
			session := player.Session()
			if song.liveDifficultyId == 0 {
				song.liveDifficultyId = todaysSong(session)
			}
			master := session.Gamedata.LiveDifficulty[song.liveDifficultyId]
			liveId, difficultyType, sScore := master.Live.LiveId, master.LiveDifficultyType, master.EvaluationSScore
			session.Close()
			cards := deckCards(player)
			before := storedLive(player, song.liveDifficultyId)

			// a song that was never played: it only gets the counts
			expected := before
			expected.LiveDifficultyId, expected.EnableAutoplay, expected.IsNew = song.liveDifficultyId, true, true
			expected.PlayCount, expected.ClearCount = 2, 2
			if record := skipLive(player, song.liveDifficultyId, 2); record != expected {
				t.Errorf("after the first skip: %+v instead of %+v", record, expected)
			}
			if records := player.Count("u_voltage_ranking", "user_id = 1001"); records != 0 {
				t.Error("a skipped song is in the song ranking")
			}

			// the goals of the song and their gems are still there for the first real clear
			gemsBefore := gems(player)
			stats := generic.Dictionary[int32, client.LiveCardStat]{}
			for _, cardMasterId := range cards {
				stats.Set(cardMasterId, client.LiveCardStat{CardMasterId: cardMasterId, AppealCount: 1, SkillTriggeredCount: 2})
			}
			finish := finishRequest(startLive(player, request.StartLiveRequest{LiveDifficultyId: song.liveDifficultyId}), sScore, 0, stats)
			finish.LiveScore.HighestComboCount = 77
			finish.LiveScore.StartInfo.CreatedAt = time.Now().Unix()
			finished := response.FinishLiveResponse{}
			player.Call("/live/finish", finish, &finished)
			for position, achievement := range finished.LiveResult.LiveResultAchievements.Map {
				if achievement.IsAlreadyAchieved || !achievement.IsCurrentlyAchieved {
					t.Errorf("goal %d after skips: %+v", position, *achievement)
				}
			}
			if gems(player) <= gemsBefore {
				t.Error("the gems for the goals are missing")
			}
			if count := finished.LiveResult.LiveResultAchievementStatus.ClearCount; count != 3 {
				t.Errorf("the result shows %d clears instead of 3", count)
			}

			// everything except the counts stays
			played := storedLive(player, song.liveDifficultyId)
			gemsBefore = gems(player)
			missions := []int32{enum.MissionClearConditionTypeCountClearedLive, enum.MissionClearConditionTypeCountPlayLive}
			missionsBefore := []map[int32]int32{missionCounts(player, missions[0], liveId), missionCounts(player, missions[1], liveId)}
			sRanksBefore := missionCounts(player, enum.MissionClearConditionTypeClearedSRank, song.liveDifficultyId)
			expected = played
			expected.PlayCount, expected.ClearCount = 5, 5
			record := skipLive(player, song.liveDifficultyId, 2)
			if record != expected {
				t.Errorf("after skips of a played song: %+v instead of %+v", record, expected)
			}
			if record.MaxScore != sScore || record.MaxCombo != 77 || !record.ClearedDifficultyAchievement3.HasValue {
				t.Errorf("the record of the played live is gone: %+v", record)
			}
			if gems(player) != gemsBefore {
				t.Error("the skips gave or took gems")
			}
			checked := 0
			for i, condition := range missions {
				for id, count := range missionCounts(player, condition, liveId) {
					checked++
					if count != missionsBefore[i][id]+2 {
						t.Errorf("goal %d went from %d to %d with 2 tickets", id, missionsBefore[i][id], count)
					}
				}
			}
			if checked == 0 {
				t.Error("no goal counts clears")
			}
			for id, count := range missionCounts(player, enum.MissionClearConditionTypeClearedSRank, song.liveDifficultyId) {
				if count != sRanksBefore[id] {
					t.Errorf("the S rank goal %d went from %d to %d", id, sRanksBefore[id], count)
				}
			}

			for _, cardMasterId := range cards {
				if stat := cardStat(player, cardMasterId); stat.LiveJoinCount != 5 || stat.ActiveSkillPlayCount != 2 {
					t.Errorf("card %d: %+v instead of 5 lives and 2 skills", cardMasterId, stat)
				}
			}
			profile := response.UserProfileResponse{}
			player.Call("/userProfile/fetchProfile", request.UserProfileRequest{UserId: 1001}, &profile)
			playCount, clearCount := int32(0), int32(0)
			if song.inProfile {
				playCount, clearCount = 5, 1
			}
			if got := *profile.PlayInfo.LivePlayCount.GetOnly(difficultyType); got != playCount {
				t.Errorf("the profile shows %d clears instead of %d", got, playCount)
			}
			if got := *profile.PlayInfo.LiveClearCount.GetOnly(difficultyType); got != clearCount {
				t.Errorf("the profile shows %d cleared songs instead of %d", got, clearCount)
			}
			if favorites := profile.PlayInfo.JoinedLiveCardRanking.Slice; len(favorites) != 3 || favorites[0].LiveJoinCount != 5 {
				t.Errorf("the profile shows the cards %+v", favorites)
			}
		})
	}
}
