package admin_test

import (
	"elichika/config"
	"elichika/subsystem/notice"
	"elichika/tests/gametest"

	"net/http"
	"strings"
	"testing"
)

func TestNoticesAreWrittenOnTheAdminPage(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	remove := func() {
		for _, item := range notice.GetNotices() {
			notice.DeleteNotice(item.Id)
		}
	}
	remove()
	t.Cleanup(remove)

	if !strings.Contains(adminPage(t, server, "?l=ko"), "공지 관리") {
		t.Error("the index has no link to the page")
	}
	if !strings.Contains(adminPage(t, server, "notice_manager?l=ja"), "お知らせはありません。") {
		t.Error("the page is not translated")
	}

	for _, refused := range []struct{ title, text, problem string }{
		{"", "text", "write a title and a text"},
		{" \r\n\t", "text", "write a title and a text"},
		{"title", "", "write a title and a text"},
		{"title", " \r\n　\u0000", "write a title and a text"},
		{strings.Repeat("가", 101), "text", "at most 100 characters"},
		{"title", strings.Repeat("가", 10001), "at most 10000 characters"},
	} {
		message := adminForm(t, server, "add_notice", map[string]string{"title": refused.title, "text": refused.text})
		if !strings.HasPrefix(message, "Nothing was added") || !strings.Contains(message, refused.problem) {
			t.Errorf("%.20q %.20q: unclear answer %q", refused.title, refused.text, message)
		}
	}
	if len(notice.GetNotices()) != 0 {
		t.Fatal("a refused notice was stored")
	}

	// the browser sends \r\n, that must not count as two characters
	longText := strings.Repeat("가\r\n", 4999) + "나다"
	for _, values := range []map[string]string{
		{"title": strings.Repeat("가", 100), "text": longText},
		{"title": " <script>alert(1)</script>\n\"x\" ", "text": "\r\n  a\r\n\r\nb</div><script>\a  \r\n"},
	} {
		if message := adminForm(t, server, "add_notice", values); message != "Notice added." {
			t.Fatal("not added: ", message)
		}
	}
	notices := notice.GetNotices()
	if len(notices) != 2 || notices[1].Text != strings.ReplaceAll(longText, "\r\n", "\n") ||
		notices[0].Title != `<script>alert(1)</script> "x"` || notices[0].Text != "  a\n\nb</div><script>" {
		t.Fatalf("unexpected notices: %+v", notices[0])
	}
	page := adminPage(t, server, "notice_manager")
	if strings.Contains(page, "<script>alert") || strings.Contains(page, "b</div><script>") ||
		!strings.Contains(page, "&lt;script&gt;alert(1)&lt;/script&gt; &#34;x&#34;") {
		t.Error("the page does not escape the notices")
	}

	if message := adminForm(t, server, "delete_notice", map[string]string{"notice_id": "x"}); strings.HasPrefix(message, "Notice deleted") {
		t.Error("a wrong id was accepted: ", message)
	}
	id := strings.Split(strings.Split(page, `name="notice_id" value="`)[1], `"`)[0]
	if message := adminForm(t, server, "delete_notice", map[string]string{"notice_id": id}); message != "Notice deleted." {
		t.Error("not deleted: ", message)
	}
	if message := adminForm(t, server, "delete_notice", map[string]string{"notice_id": id}); message != "That notice no longer exists." {
		t.Error("unexpected answer: ", message)
	}
	if left := notice.GetNotices(); len(left) != 1 || left[0].Id != notices[1].Id {
		t.Errorf("the wrong notice was deleted: %d are left", len(left))
	}
}

func TestOnlyTheAdminCanChangeNotices(t *testing.T) {
	server := gametest.NewServer(t)
	trust := false
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	before := len(notice.GetNotices())
	for _, path := range []string{"add_notice", "delete_notice"} {
		response, err := http.PostForm(server.URL()+"/webui/admin/"+path, map[string][]string{"title": {"a"}, "text": {"b"}, "notice_id": {"1"}})
		if err != nil {
			t.Fatal(err)
		}
		response.Body.Close()
		if response.StatusCode == http.StatusOK {
			t.Errorf("%s works without a login", path)
		}
	}
	if len(notice.GetNotices()) != before {
		t.Error("the notices were changed")
	}
}
