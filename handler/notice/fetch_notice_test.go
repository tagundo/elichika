package notice_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/locale"
	"elichika/serverstate"
	"elichika/subsystem/notice"
	"elichika/tests/gametest"

	"fmt"
	"testing"
	"time"
)

// useNotices removes the notices that a test adds, the server state is one file for the whole test run.
func useNotices(t *testing.T) {
	t.Helper()
	remove := func() {
		for _, item := range notice.GetNotices() {
			if _, err := notice.DeleteNotice(item.Id); err != nil {
				t.Error(err)
			}
		}
	}
	remove()
	t.Cleanup(remove)
}

func addNotice(t *testing.T, title, text string, createdAt int64) serverstate.Notice {
	t.Helper()
	if err := notice.AddNotice(title, text, time.Unix(createdAt, 0)); err != nil {
		t.Fatal(err)
	}
	return notice.GetNotices()[0]
}

func fetchList(player *gametest.Player) response.FetchNoticeResponse {
	player.T.Helper()
	result := response.FetchNoticeResponse{}
	player.Call("/notice/fetchNotice", nil, &result)
	if len(result.NoticeLists.Map) != 5 || result.NoticeNoCheckAt != 2019600000 {
		player.T.Fatalf("unexpected lists: %+v", result)
	}
	return result
}

func TestOwnerNoticesAreShownInTheGame(t *testing.T) {
	server := gametest.NewServer(t)
	useNotices(t)
	player := server.NewPlayer(1001, "ja")
	for category, list := range fetchList(player).NoticeLists.Map {
		if list.Category != category || list.CurrentPage != 0 || list.MaxPage != 0 || list.MaxIndex != 0 || list.Notices.Size() != 0 {
			t.Fatalf("unexpected list without notices: %+v", list)
		}
	}

	addNotice(t, "First", "one", 1700000000)
	// a line that looks like a tag of the client must stay a text
	addNotice(t, `<b>R&D</b>`, "a < b\r\n<color=#f00>\"it's\"</color> &lt;\rend", 1600000000)
	const title, text = "&lt;b&gt;R&amp;D&lt;/b&gt;", "a &lt; b\n&lt;color=#f00&gt;&quot;it&apos;s&quot;&lt;/color&gt; &amp;lt;\nend"
	for i, language := range languages {
		player := server.NewPlayer(int32(1002+i), language)
		for category, list := range fetchList(player).NoticeLists.Map {
			if category != enum.NoticeSubCategoryNews && category != enum.NoticeSubCategoryInformation {
				if list.Notices.Size() != 0 {
					t.Errorf("%s: unexpected notices in tab %d", language, category)
				}
				continue
			}
			if list.CurrentPage != 1 || list.MaxPage != 1 || list.MaxIndex != 2 || list.Notices.Size() != 2 || list.NewArrivalIds.Size() != 0 {
				t.Fatalf("%s: unexpected list: %+v", language, list)
			}
			// the clock can have been changed, the order is the one in which they were written
			newest, oldest := list.Notices.Slice[0], list.Notices.Slice[1]
			if newest.Title.DotUnderText != title || newest.Date != 1600000000 || oldest.Title.DotUnderText != "First" ||
				newest.IsNew || newest.BannerThumbnail.V.HasValue || newest.Category != enum.NoticeTagCategoryInformation {
				t.Errorf("%s: unexpected notices: %+v", language, list.Notices)
			}
			detail := fetchDetail(player, newest.NoticeId)
			if detail.Title.DotUnderText != title || detail.DetailText.DotUnderText != text ||
				detail.Date != newest.Date || detail.Category != newest.Category {
				t.Errorf("%s: unexpected notice: %+v", language, detail)
			}
			if detail = fetchDetail(player, oldest.NoticeId); detail.DetailText.DotUnderText != "one" {
				t.Errorf("%s: unexpected notice: %+v", language, detail)
			}
		}
	}
}

func TestNoticeIdsAreNeverUsedTwice(t *testing.T) {
	server := gametest.NewServer(t)
	useNotices(t)
	player := server.NewPlayer(1001, "en")
	newestId := func() int32 {
		return fetchList(player).NoticeLists.Map[enum.NoticeSubCategoryNews].Notices.Slice[0].NoticeId
	}
	used := map[int32]bool{}
	for _, language := range languages {
		for _, gacha := range locale.Locales[language].Gamedata.GachaList {
			used[gacha.ClientGacha.NoticeId] = true
		}
	}
	for i := 0; i < 3; i++ {
		title := fmt.Sprint("Notice ", i)
		added := addNotice(t, title, "text", 1700000000)
		id := newestId()
		if used[id] {
			t.Fatalf("id %d was used before", id)
		}
		used[id] = true
		if exist, err := notice.DeleteNotice(added.Id); err != nil || !exist {
			t.Fatal("not deleted: ", err)
		}
		// the table is empty now, like before the first notice
		if detail := fetchDetail(player, id); detail.Title.DotUnderText != "Notice" {
			t.Errorf("a deleted notice is still shown: %+v", detail)
		}
		if exist, err := notice.DeleteNotice(added.Id); err != nil || exist {
			t.Fatal("deleted twice: ", err)
		}
	}
	// the scouting details and the neutral text stay as they were
	addNotice(t, "Own", "own", 1700000000)
	if detail := fetchDetail(player, museNotice); detail.Category != enum.NoticeTagCategoryGacha {
		t.Errorf("unexpected scouting details: %+v", detail)
	}
	for _, id := range []int32{0, -1, 1, 1000000000, 2147483647, -2147483648} {
		if detail := fetchDetail(player, id); detail.Title.DotUnderText != "Notice" {
			t.Errorf("unexpected notice %d: %+v", id, detail)
		}
	}
}

func TestOnlyTheNewestNoticesAreListed(t *testing.T) {
	server := gametest.NewServer(t)
	useNotices(t)
	player := server.NewPlayer(1001, "ko")
	for i := 1; i <= notice.MaxListedNotices+1; i++ {
		addNotice(t, fmt.Sprint(i), "text", 1700000000)
	}
	list := fetchList(player).NoticeLists.Map[enum.NoticeSubCategoryInformation]
	if list.Notices.Size() != 30 || list.MaxIndex != 30 || list.MaxPage != 1 ||
		list.Notices.Slice[0].Title.DotUnderText != "31" || list.Notices.Slice[29].Title.DotUnderText != "2" {
		t.Errorf("unexpected list: %+v", list)
	}
}
