package user_daily_theater_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/generic"
	"elichika/locale"
	"elichika/subsystem/user_daily_theater"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

func theaterOf(t *testing.T, session *userdata.Session, timePoint time.Time) int32 {
	t.Helper()
	session.Time = timePoint
	resp, failure := user_daily_theater.FetchDailyTheater(session, generic.Nullable[int32]{})
	if failure != nil {
		t.Fatalf("no episode on %s", timePoint)
	}
	return resp.DailyTheaterDetail.DailyTheaterId
}

func TestTheDailyTheaterChangesEveryDay(t *testing.T) {
	server := gametest.NewServer(t)
	ids := map[string][]int32{}
	zone := time.FixedZone("test", 9*60*60)
	for i, language := range []string{"en", "ko", "zh", "ja"} {
		player := server.NewPlayer(int32(1001+i), language)
		player.Update(func(session *userdata.Session) {
			count := len(session.Gamedata.DailyTheater)
			seen := map[int32]bool{}
			for day := 0; day <= count; day++ {
				morning := theaterOf(t, session, time.Date(2026, 12, 22+day, 0, 0, 0, 0, zone))
				if evening := theaterOf(t, session, time.Date(2026, 12, 22+day, 23, 59, 59, 0, zone)); evening != morning {
					t.Fatalf("%s: the episode changed from %d to %d during the day", language, morning, evening)
				}
				if seen[morning] != (day == count) {
					t.Fatalf("%s: episode %d is repeated after %d days", language, morning, day)
				}
				if day > 0 && morning != ids[language][day-1]+1 && morning != 1000001 {
					t.Fatalf("%s: episode %d comes after %d", language, morning, ids[language][day-1])
				}
				seen[morning] = true
				ids[language] = append(ids[language], morning)
			}
			if ids[language][0] != ids[language][count] {
				t.Errorf("%s: the episodes do not start again", language)
			}
		})
		if len(ids[language]) != 1245 || ids[language][0] != ids["en"][0] {
			t.Errorf("%s has %d days that start with %d, English starts with %d", language, len(ids[language]), ids[language][0], ids["en"][0])
		}
	}
}

func TestKoreanAndChineseUseTheEnglishDailyTheaters(t *testing.T) {
	server := gametest.NewServer(t)
	for i, language := range []string{"ko", "zh"} {
		player := server.NewPlayer(int32(1001+i), language)
		english := locale.Locales["en"].Gamedata.DailyTheater
		for _, id := range []int32{firstTheaterId, 1001244} {
			detail := openTheater(player, generic.NewNullable(id)).DailyTheaterDetail
			if detail.Title.DotUnderText != english[id].Title.DotUnderText || detail.DetailText.DotUnderText != english[id].DetailText.DotUnderText ||
				detail.Year != english[id].Year {
				t.Errorf("%s: wrong episode %d: %+v", language, id, detail)
			}
		}
		player.Call("/dailyTheater/setLike", request.DailyTheaterSetLikeRequest{DailyTheaterId: 1001244, IsLike: true}, nil)
		if player.Count("u_daily_theater", "user_id = ? AND daily_theater_id = 1001244 AND is_liked = 1", player.UserId) != 1 {
			t.Errorf("%s: the like is not stored", language)
		}
		archive := response.FetchDailyTheaterArchiveResponse{}
		player.Call("/dailyTheaterArchive/fetchDailyTheaterArchive", nil, &archive)
		members := map[int32]int{}
		for _, row := range archive.DailyTheaterArchiveMemberMasterRows.Slice {
			members[row.DailyTheaterId]++
		}
		if archive.DailyTheaterArchiveMasterRows.Size() != len(english) {
			t.Errorf("%s: the archive has %d episodes", language, archive.DailyTheaterArchiveMasterRows.Size())
		}
		for _, row := range archive.DailyTheaterArchiveMasterRows.Slice {
			if row.Title.DotUnderText != english[row.DailyTheaterId].Title.DotUnderText || members[row.DailyTheaterId] != len(english[row.DailyTheaterId].Members) {
				t.Fatalf("%s: wrong episode in the archive: %+v", language, row)
			}
		}
	}
}
