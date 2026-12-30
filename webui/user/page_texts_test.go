package user_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"io"
	"net/http"
	"strings"
	"testing"
)

func userPage(t *testing.T, server *gametest.Server, path string) string {
	t.Helper()
	response, err := http.Get(server.URL() + "/webui/user/" + path)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	contents, err := io.ReadAll(response.Body)
	if err != nil || response.StatusCode != http.StatusOK {
		t.Fatalf("%s: HTTP %d, %v", path, response.StatusCode, err)
	}
	return string(contents)
}

// The account reset page sends the user to the reset of the whole server by the name the apps show.
func TestTheResetPageNamesTheServerResetAsTheAppsDo(t *testing.T) {
	server := gametest.NewServer(t)
	for language, name := range map[string]string{
		"en": "Reset server and accounts",
		"ko": "서버·계정 초기화",
		"ja": "サーバーとアカウントを初期化",
	} {
		page := userPage(t, server, "reset?l="+language)
		if strings.Count(page, name) != 2 {
			t.Errorf("%s: the note and the question should both name %q", language, name)
		}
		if language != "en" && strings.Contains(page, "Reset server") {
			t.Errorf("%s: the page still has the English name", language)
		}
	}
}

// The account menu is in the language of the page and in a fixed order:
// the backup first, the two tools that can't be undone last.
func TestTheAccountMenuIsTranslatedAndKeepsItsOrder(t *testing.T) {
	server := gametest.NewServer(t)
	korean := "ko"
	for path, texts := range map[string][]string{
		"?l=en": {`<html lang="en">`, "Logout", "Import / Export account", "Resource helper", "Account builder", "Reset Progress", "(Advanced) Add item using id"},
		"?l=ko": {`<html lang="ko">`, "로그아웃", "계정 내보내기 / 가져오기 (백업·복원)", "아이템 받기", "계정 빠르게 키우기", "진행 상황 초기화", "(고급) 번호로 아이템 추가"},
		"?l=ja": {`<html lang="ja">`, "ログアウト", "アカウントのエクスポート / インポート（バックアップ・復元）", "アイテムを受け取る", "アカウント育成ツール", "進行状況をリセット", "（上級者向け）IDでアイテムを追加"},
		// no language asked for: the one of the server, which the apps set to their own
		"": {`<html lang="ko">`, "로그아웃", "계정 내보내기 / 가져오기 (백업·복원)", "아이템 받기", "계정 빠르게 키우기", "진행 상황 초기화", "(고급) 번호로 아이템 추가"},
	} {
		gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.WebUILanguage = &korean })
		page := userPage(t, server, path)
		last := -1
		for _, text := range texts {
			place := strings.Index(page, text)
			if place < 0 {
				t.Errorf("%q: %q is missing", path, text)
			} else if place < last {
				t.Errorf("%q: %q is out of order", path, text)
			}
			last = place
		}
		if path != "?l=en" && (strings.Contains(page, "Logout") || strings.Contains(page, "Client language")) {
			t.Errorf("%q: the frame of the page is still English", path)
		}
	}
	// the same on a page below the menu, with the question of its button
	page := userPage(t, server, "reset?l=ko")
	for _, text := range []string{`<html lang="ko">`, "초기화할 항목을 고르세요", "메인 스토리", `data-confirm="선택한 항목의 진행 상황을 초기화할까요? 되돌릴 수 없습니다."`, `value="진행 상황 초기화"`} {
		if !strings.Contains(page, text) {
			t.Errorf("reset page: %q is missing", text)
		}
	}
	if strings.Contains(page, "confirm('") {
		t.Error("reset page: a question is still English inside the script")
	}
}

// The backup page explains itself in the language of the page, and its buttons are named in it.
func TestTheBackupPageIsTranslated(t *testing.T) {
	server := gametest.NewServer(t)
	for language, texts := range map[string][]string{
		"en": {"Import or export account.", `value="Export to .db"`, `value="Export to .json"`, `value="Import account"`, `data-confirm="This will overwrite existing data, import account?"`, "learn about it <a href="},
		"ko": {"먼저 내보내기로 백업을 만들어 두세요", `value=".db로 내보내기"`, `value=".json으로 내보내기"`, `value="계정 가져오기"`, `data-confirm="지금 계정의 데이터를 이 파일의 내용으로 덮어씁니다. 가져올까요?"`, `data-nofile="먼저 .db 또는 .json 파일을 고르세요.`},
		"ja": {"先にエクスポートでバックアップを作っておいてください", `value=".db にエクスポート"`, `value=".json にエクスポート"`, `value="アカウントをインポート"`, `data-confirm="今のアカウントのデータをこのファイルの内容で上書きします。インポートしますか？"`, `data-nofile="先に .db か .json のファイルを選んでください。`},
	} {
		page := userPage(t, server, "transfer?l="+language)
		for _, text := range texts {
			if !strings.Contains(page, text) {
				t.Errorf("%s: %q is missing", language, text)
			}
		}
		if language != "en" && (strings.Contains(page, "Import account") || strings.Contains(page, "Exporting to")) {
			t.Errorf("%s: the page still has English text", language)
		}
		if !strings.Contains(page, "submit_form(null, 'export_db', true)") || !strings.Contains(page, "submit_form('transfer_form', 'transfer')") {
			t.Errorf("%s: a button lost its action", language)
		}
	}
}

// The answer of the progress reset is in the language of the page.
func TestTheResultOfAResetIsInTheLanguageOfThePage(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	for language, text := range map[string]string{
		"?l=en": "There was nothing to reset!",
		"?l=ko": "초기화할 항목을 고르지 않았습니다",
		"?l=ja": "リセットする項目が選ばれていません",
	} {
		status, contents := webui(player, "reset"+language, "", nil)
		if response, failure := importResult(t, status, contents); failure != "" || !strings.Contains(response, text) {
			t.Errorf("%s: answer %q, error %q", language, response, failure)
		}
	}
}
