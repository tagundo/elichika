package admin_test

import (
	"elichika/config"
	"elichika/gamedata"
	"elichika/nativeaccess"
	"elichika/tests/gametest"

	"io"
	"net/http"
	"strings"
	"testing"
)

// appPage opens a page the way the WebView of an app does, with its local access header
func appPage(t *testing.T, server *gametest.Server, path, token string) string {
	t.Helper()
	request, err := http.NewRequest("GET", server.URL()+"/webui/admin/"+path, nil)
	if err != nil {
		t.Fatal(err)
	}
	request.Header.Set(nativeaccess.Header, token)
	page, err := http.DefaultClient.Do(request)
	if err != nil {
		t.Fatal(err)
	}
	defer page.Body.Close()
	contents, err := io.ReadAll(page.Body)
	if err != nil || page.StatusCode != http.StatusOK {
		t.Fatalf("%s: HTTP %d %v", path, page.StatusCode, err)
	}
	return string(contents)
}

// Stopping the server and ending an event can't be taken back, so the buttons ask before they send anything.
func TestButtonsThatCannotBeUndoneAskFirst(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	for _, page := range []struct{ path, action string }{
		{"maintenance_mode", "submit_form(null, './run_alisa')"},
		{"event_selector", "submit_form('config_form', './change_event')"},
	} {
		for language, question := range map[string][]string{
			"en": {"Stop the server now and switch to maintenance mode?", "End the current event now, give out its rewards"},
			"ko": {"지금 서버를 끄고 점검 모드로 바꿀까요?", "지금 진행 중인 이벤트를 끝내고 보상을 지급한 뒤"},
			"ja": {"今すぐサーバーを止めてメンテナンスモードに切り替えますか？", "開催中のイベントを今すぐ終了して報酬を配り"},
		} {
			text := adminPage(t, server, page.path+"?l="+language)
			if !strings.Contains(text, `onclick="if (confirm(this.dataset.confirm)) `+page.action+`"`) {
				t.Errorf("%s %s: the button sends without asking", page.path, language)
			}
			if strings.Count(text, `onclick="`+page.action) != 0 {
				t.Errorf("%s %s: a button still sends directly", page.path, language)
			}
			if !strings.Contains(text, `data-confirm="`+question[0]) && !strings.Contains(text, `data-confirm="`+question[1]) {
				t.Errorf("%s %s: the question is missing", page.path, language)
			}
		}
	}
}

// The maintenance server is built with the Go toolchain, which the apps don't have:
// opened from inside an app, the menu doesn't offer the switch.
func TestTheAppsAreNotOfferedMaintenanceMode(t *testing.T) {
	token := strings.Repeat("a7", 16)
	t.Setenv(nativeaccess.Environment, token)
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	if !strings.Contains(adminPage(t, server, ""), "location.href='maintenance_mode'") {
		t.Fatal("a browser is not offered maintenance mode anymore")
	}
	inApp := appPage(t, server, "", token)
	if !strings.Contains(inApp, "location.href='config_editor'") || strings.Contains(inApp, "location.href='maintenance_mode'") {
		t.Fatal("the app is offered maintenance mode")
	}
}

// Enter sends nothing in the generated forms; the hint about it is in the language of the page,
// and the scheduler doesn't promise to show the scheduled event anymore.
func TestTheHintsOfTheFormsAreTranslated(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	for language, texts := range map[string][]string{
		"en": {`data-enter="Enter does nothing here. Use the button below."`, "The event you choose below becomes the next event."},
		"ko": {`data-enter="Enter 키로는 실행되지 않습니다. 아래 버튼을 눌러 주세요."`, "아래에서 고른 이벤트가 다음 이벤트가 됩니다."},
		"ja": {`data-enter="Enterキーでは実行されません。下のボタンを押してください。"`, "下で選んだイベントが次のイベントになります。"},
	} {
		for _, path := range []string{"config_editor", "event_selector", "event_scheduler"} {
			page := adminPage(t, server, path+"?l="+language)
			if !strings.Contains(page, texts[0]) || !strings.Contains(page, "alert(this.dataset.enter)") {
				t.Errorf("%s %s: the hint for Enter is missing", path, language)
			}
			if path == "event_scheduler" && (!strings.Contains(page, texts[1]) || strings.Contains(page, "None will be displayed")) {
				t.Errorf("%s %s: the page doesn't say what choosing does", path, language)
			}
		}
	}
}

// A request that got no result (server stopped, HTTP 500) is explained in the language of the page.
func TestAFailedRequestIsExplainedInTheLanguageOfThePage(t *testing.T) {
	server := gametest.NewServer(t)
	trust := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trust })
	for language, text := range map[string]string{
		"en": `data-request-failed="The request failed (code %d). Check that the server is running and try again."`,
		"ko": `data-request-failed="요청이 실패했습니다 (코드 %d). 서버가 켜져 있는지 확인하고 다시 해 보세요."`,
		"ja": `data-request-failed="リクエストに失敗しました（コード %d）。サーバーが起動しているか確認して、もう一度お試しください。"`,
	} {
		for _, address := range []string{"/webui/admin/?l=", "/webui/user/?l="} {
			response, err := http.Get(server.URL() + address + language)
			if err != nil {
				t.Fatal(err)
			}
			contents, err := io.ReadAll(response.Body)
			response.Body.Close()
			if err != nil || !strings.Contains(string(contents), text) || strings.Contains(string(contents), "unexpected error, status") {
				t.Errorf("%s%s: the text for a failed request is missing: %v", address, language, err)
			}
		}
	}
}

// Without an event frequency (the default) nothing starts a scheduled event, so the page has to say that.
func TestTheSchedulerSaysThatEventsAreDisabled(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	gametest.UseEventState(t, nil, nil)
	for _, period := range []string{"disabled", "7_days"} {
		trust := true
		gametest.UseConfig(t, func(conf *config.RuntimeConfig) {
			conf.LocalTrustLoopback, conf.EventAutoSchedulerPeriod = &trust, &period
		})
		for language, text := range map[string]string{"en": "does not start", "ko": "시작되지 않고", "ja": "始まらず"} {
			if shown := strings.Contains(adminPage(t, server, "event_scheduler?l="+language), text); shown != (period == "disabled") {
				t.Errorf("%s %s: the hint is shown: %v", period, language, shown)
			}
		}
		adminForm(t, server, "schedule_event", map[string]string{"Event": "30001"})
		player.Call("/live/fetchLiveMusicSelect", nil, nil)
		active := gamedata.Instance.EventActive.GetEventValue()
		if started := active != nil && active.EventId == 30001; started != (period != "disabled") {
			t.Errorf("%s: the scheduled event started: %v", period, started)
		}
	}
}
