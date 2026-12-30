// Package i18n provides the WebUI's interface translations.
//
// The WebUI works in English by default and can switch to Korean ("ko") or
// Japanese ("ja"). English source strings double as the translation keys, so a
// string with no entry simply falls back to its English text – there is never a
// missing-key failure, only an untranslated string.
//
// This is for the WebUI's own chrome (buttons, labels, messages). Game data
// (cards, skills, events, …) is localised separately through the dictionary /
// locale packages and is unaffected by this package.
package i18n

import "strings"

// DefaultLanguage is used whenever no (or an unknown) language is requested.
const DefaultLanguage = "en"

// Language is a selectable UI language for building pickers.
type Language struct {
	Code string
	Name string // native display name
}

// order is the display order of the languages offered in the UI.
var order = []string{"en", "ko", "ja"}

var names = map[string]string{
	"en": "English",
	"ko": "한국어",
	"ja": "日本語",
}

// Languages returns the selectable languages in display order.
func Languages() []Language {
	out := make([]Language, 0, len(order))
	for _, code := range order {
		out = append(out, Language{Code: code, Name: names[code]})
	}
	return out
}

// Supported reports whether code is one of the offered languages.
func Supported(code string) bool {
	_, ok := names[code]
	return ok
}

// Normalize maps a raw code (e.g. "ko-KR", "ja_JP", "EN") to a supported
// language code, falling back to DefaultLanguage when it cannot be matched.
func Normalize(code string) string {
	c := strings.ToLower(strings.TrimSpace(code))
	if c == "" {
		return DefaultLanguage
	}
	c = strings.ReplaceAll(c, "-", "_")
	if i := strings.IndexAny(c, "_."); i >= 0 {
		c = c[:i]
	}
	switch c {
	case "en", "ko", "ja":
		return c
	case "kr", "kor":
		return "ko"
	case "jp", "jpn":
		return "ja"
	case "eng":
		return "en"
	}
	return DefaultLanguage
}

// T translates text into lang. English is both the key and the fallback, so any
// untranslated string is returned unchanged.
func T(lang, text string) string {
	if table, ok := tables[Normalize(lang)]; ok {
		if v, ok := table[text]; ok && v != "" {
			return v
		}
	}
	return text
}

// tables[lang] maps an English source string to its translation.
var tables = map[string]map[string]string{
	"ko": {
		// -- account actions -------------------------------------------
		"User doesn't exist!": "해당 계정을 찾을 수 없습니다.",
		"Finish the tutorial (in game) first before using the WebUI!":                                                                                                                "게임에서 튜토리얼을 마친 뒤 계정 화면을 이용하세요.",
		"Perform actions in the game quickly, just like you actually did the things in the client!":                                                                                  "게임에서 진행할 작업을 이 화면에서 한 번에 처리할 수 있습니다.",
		"Note that this feature perform \"simulated client actions\" on your account, if you just want some help with the resource then you should use the Resource Helper instead.": "이 기능은 계정의 진행 상황을 바꿉니다. 아이템만 필요하면 ‘아이템 받기’를 이용하세요.",
		"To use, just click on the relevant button after setting the input, if there's any.":                                                                                         "값을 입력하거나 대상을 고른 뒤 해당 버튼을 누르세요.",
		"Some request will take a while to finish, be patience and wait for it.":                                                                                                     "시간이 걸리는 작업도 있습니다. 완료될 때까지 기다려 주세요.",
		"Also, don't be too greedy or your account might become unplayable due to overflow.":                                                                                         "너무 큰 값을 입력하면 수치가 한도를 넘어 게임을 진행할 수 없게 될 수 있습니다.",
		"Finally, if you just want to have a maxed out account then click the button on the right":                                                                                   "모든 항목을 최대로 설정하려면 아래 버튼을 누르세요.",
		"Get Maxed out Account": "모든 항목 최대로 설정",
		"Done":                  "완료했습니다.",
		"Add user EXP":          "계정 경험치 추가",
		"Add user exp":          "경험치 추가",
		"Add LP":                "LP 추가",
		"Add Star Gem":          "러브카스타 추가",
		"Add member coin":       "멤버 코인 추가",
		"Add login day":         "로그인 일수 추가",
		"Added user EXP: %d":    "계정 경험치를 %d만큼 추가했습니다.",
		"Added LP: %d":          "LP를 %d만큼 추가했습니다.",
		"Added star gem: %d":    "러브카스타 %d개를 추가했습니다.",
		"Added member coin: %d": "멤버 코인 %d개를 추가했습니다.",
		"Added login day: %d":   "로그인 일수에 %d일을 추가했습니다.",
		"Add costume":           "의상 추가",
		"All costumes":          "모든 의상",
		"Paid costumes":         "유료 의상",
		"Added costumes":        "의상을 추가했습니다.",
		"Clear ALL missions":    "모든 미션 달성",
		"I want to clear ALL missions and lose track of the current progress": "현재 진행 상황을 지우고 모든 미션을 달성 처리합니다.",
		"Clear all missions": "미션 모두 달성",
		"Check the confirm box if you really want to complete all missions":               "모든 미션을 달성하려면 확인란을 선택하세요.",
		"Cleared all mission, all reward delivered":                                       "모든 미션을 달성하고 보상을 지급했습니다.",
		"Clear ALL beginner challenge":                                                    "모든 초보자 과제 달성",
		"I want to clear ALL  beginner challenges and lose track of the current progress": "현재 진행 상황을 지우고 모든 초보자 과제를 달성 처리합니다.",
		"Clear all challenges":                                                            "과제 모두 달성",
		"Check the confirm box if you really want to complete all challenges":             "모든 과제를 달성하려면 확인란을 선택하세요.",
		"Cleared all beginner challenges":                                                 "모든 초보자 과제를 달성했습니다.",
		"Everyone":                                                                        "전체",
		"Add 1 copy of all cards of":                                                      "대상의 모든 카드를 한 장씩 추가",
		"Add card":                                                                        "카드 추가",
		"Added cards":                                                                     "카드를 추가했습니다.",
		"Increase to max limit break all owned cards of":                                  "대상의 보유 카드를 모두 최대 한계 돌파",
		"Increase Limit Break":                                                            "한계 돌파",
		"Max limit breaked cards":                                                         "보유 카드를 최대까지 한계 돌파했습니다.",
		"Increase bond point of":                                                          "인연 포인트를 추가할 대상",
		"by":                                                                              "추가량",
		"Increase Bond":                                                                   "인연 포인트 추가",
		"Increased bond points":                                                           "인연 포인트를 추가했습니다.",
		"Unlock all available bond board boards of":                                       "대상의 인연 보드를 가능한 만큼 모두 개방",
		"Unlock boards":                                                                   "보드 개방",
		"Unlocked bond board(s)":                                                          "인연 보드를 개방했습니다.",
		"Practice (tiles and level) all owned cards of":                                   "대상의 보유 카드 모두 특훈 및 레벨 올리기",
		"Practice":                      "특훈",
		"Practiced(s)":                  "특훈을 마쳤습니다.",
		"Finish owned bond episodes of": "대상의 보유 인연 에피소드 완료",
		"Finish":                        "완료",
		"Finished bond episodes":        "인연 에피소드를 완료했습니다.",
		"Finish main story":             "메인 스토리 완료",
		"I want to finish the whole main stories and lose track of the current progress": "현재 진행 상황을 지우고 메인 스토리 전체를 완료 처리합니다.",
		"Unlock": "개방",
		"Check the confirm box if you really want to finish main story": "메인 스토리를 완료하려면 확인란을 선택하세요.",
		"Finish main story!":                                          "메인 스토리를 완료했습니다.",
		"Unlock voice lines":                                          "음성 개방",
		"Unlocked all voice lines!":                                   "모든 음성을 개방했습니다.",
		"Unlock all backgrounds":                                      "모든 배경 개방",
		"Unlocked all backgrounds!":                                   "모든 배경을 개방했습니다.",
		"Unlock all event stories":                                    "모든 이벤트 스토리 개방",
		"Unlocked all event stories!":                                 "모든 이벤트 스토리를 개방했습니다.",
		"Add some resource to make your playthrough easier / faster.": "게임에 필요한 아이템을 선물함으로 보냅니다.",
		"You can (or at least will be able to) get all the (relevant) resource from the game, but some will take forever (like signed boards).": "사인 색지처럼 게임에서 모으는 데 시간이 걸리는 아이템도 받을 수 있습니다.",
		"To use, just click on the add button after setting the amount":                                                                         "수량을 입력한 뒤 추가 버튼을 누르세요.",
		"Don't be too greedy or your account might become unplayable due to overflow.":                                                          "너무 많이 받으면 수치가 한도를 넘어 게임을 진행할 수 없게 될 수 있습니다.",
		"If you want to get things done, you can try the account builder instead!":                                                              "진행 상황도 바꾸려면 ‘계정 빠르게 키우기’를 이용하세요.",
		"Add":                                  "추가",
		"Add accessories of selected rarities": "선택한 희귀도의 액세서리 추가",
		"amount of each accessory:":            "종류별 수량",
		"No accessory to add, choose at least 1 rarity":                                            "액세서리 희귀도를 하나 이상 선택하세요.",
		"Added accessories to the present box, they will expire in 1 hour so be sure to get them":  "액세서리를 선물함으로 보냈습니다. 1시간 안에 받아 주세요.",
		"Added resources to your present box, they will expire in 1 hour so be sure to claim them": "아이템을 선물함으로 보냈습니다. 1시간 안에 받아 주세요.",
		"Add training materials (including memorials and signed boards)":                           "특훈 재료 추가 (메모리와 사인 색지 포함)",
		"Add grade up items":                    "각성 아이템 추가",
		"Add training tickets":                  "합숙 티켓 추가",
		"Add LP candies":                        "LP 사탕 추가",
		"Add exchange currencies":               "교환용 재화 추가",
		"Add accessory practice items":          "액세서리 강화 아이템 추가",
		"Add accessory rarity up items":         "액세서리 희귀도 상승 아이템 추가",
		"Add skip ticket":                       "스킵 티켓 추가",
		"Add memory key (open old event story)": "메모리 키 추가 (지난 이벤트 스토리 개방)",
		"Add water bottle (recover DLP PP)":     "물병 추가 (DLP PP 회복)",

		// -- individual presents
		"This feature requires understanding of the item id system of the game, DO NOT use it if you don't know what you are doing.":    "게임의 아이템 ID 체계를 아는 경우에만 사용하세요.",
		"Even if you know what you're doing, it's still a good idea to make a backup.":                                                  "작업 전에 백업을 권장합니다.",
		"Finally, if you added the wrong item, then you can wait for it to expire and you should have no problem with the present box.": "잘못 보낸 아이템은 받지 않고 만료될 때까지 기다리세요.",
		"Content id:":     "아이템 ID",
		"Content type:":   "아이템 종류",
		"Content amount:": "수량",
		"Nothing was added: enter a content id, and an amount of at least 1.":                             "아이템 ID와 1 이상의 수량을 입력하세요. 추가된 아이템이 없습니다.",
		"Nothing was added: the game has no item (%d %d).":                                                "게임에 아이템 (%d %d)이 없어 추가하지 않았습니다.",
		"Added item (%d %d) %d times to present box. It will expire in 1 hour, so be sure to collect it.": "아이템 (%d %d) %d개를 선물함으로 보냈습니다. 1시간 안에 받아 주세요.",

		// -- language picker --------------------------------------------
		"Language": "언어",

		// -- navigation / shared ----------------------------------------
		"Return to main menu": "메인 메뉴로 돌아가기",

		// -- admin index (admin_index.go) -------------------------------
		"Config Editor":                   "설정 편집기",
		"Event Selector":                  "이벤트 선택",
		"Event Scheduler":                 "이벤트 예약",
		"Maintenance Mode (for updating)": "점검 모드 (업데이트용)",

		// -- user manager (user_manager.go) ------------------------------
		"User Manager": "사용자 관리",
		"Delete an account completely, including its login. A full copy of the user database is saved first; to undo, stop the server, delete userdata.db-journal if it exists, and put that file back as userdata.db.": "계정을 로그인 정보까지 완전히 삭제합니다. 삭제 전에 유저 DB 전체를 복사해 두며, 되돌리려면 서버를 끄고, userdata.db-journal 파일이 있으면 지운 뒤, 복사해 둔 파일을 userdata.db로 되돌려 놓으면 됩니다.",
		"Only the newest %d of these copies are kept. Older ones are removed when an account is deleted.":                                                                                                               "이 복사본은 최근 %d개만 남깁니다. 더 오래된 것은 계정을 삭제할 때 함께 지워집니다.",
		"Delete an account only while that player is not playing.":                                                                                                                                                      "해당 플레이어가 게임을 하고 있지 않을 때만 삭제하세요.",
		"No accounts.": "계정이 없습니다.",
		"User ID":      "유저 ID",
		"Name":         "이름",
		"Last login":   "마지막 접속",
		"Delete":       "삭제",
		"Delete account %d (%s) and its login? This cannot be undone in the game.": "계정 %d (%s)와 로그인 정보를 삭제할까요? 게임 안에서는 되돌릴 수 없습니다.",
		"Choose an account to delete.":                                             "삭제할 계정을 고르세요.",
		"That account no longer exists.":                                           "그 계정은 이미 없습니다.",
		"The account was not deleted: ":                                            "계정을 삭제하지 못했습니다: ",
		"Deleted. Backup: ":                                                        "삭제했습니다. 백업: ",

		// -- unused accounts (user_manager.go) ---------------------------
		"Unused accounts": "사용하지 않는 계정",
		"Every new installation of the game creates an account, even if another account is used afterwards. Nothing is deleted automatically. An account is only listed here if all of this is true:": "게임을 새로 설치할 때마다 계정이 하나씩 생깁니다. 이어서 다른 계정을 쓰더라도 마찬가지입니다. 자동으로 삭제되는 계정은 없습니다. 아래 조건에 모두 맞는 계정만 여기에 표시됩니다.",
		"The last login is more than %d days ago, and there was none after the day it was created.":                                                                                                   "마지막 접속이 %d일보다 오래되었고, 만든 날 이후로는 접속한 적이 없습니다.",
		"It never finished a live, a story or a lesson, and its cards were never trained.":                                                                                                            "라이브, 스토리, 레슨을 끝낸 적이 없고 카드를 특훈한 적도 없습니다.",
		"It never scouted, and never received or spent an item, gold or gems.":                                                                                                                        "가챠를 한 적이 없고 아이템, 골드, 젬을 받거나 쓴 적도 없습니다.",
		"It still has the name, the birthday, the profile, the partner, the outfits and the formations of a new account.":                                                                             "이름, 생일, 프로필, 파트너, 의상, 편성이 새 계정 그대로입니다.",
		"Only looking around or watching MVs changes nothing in an account, so it can be listed after that.":                                                                                          "화면을 둘러보거나 MV만 본 계정은 아무것도 바뀌지 않으므로 목록에 나올 수 있습니다.",
		"It has no password and no friends.":                                                 "비밀번호와 친구가 없습니다.",
		"There are no unused accounts.":                                                      "사용하지 않는 계정이 없습니다.",
		"Unused accounts found: %d":                                                          "사용하지 않는 계정: %d개",
		"(There can be more. They are shown after these are deleted.)":                       "(더 있을 수 있으며, 이 계정들을 삭제하면 표시됩니다.)",
		"Delete the %d listed accounts":                                                      "위 목록의 계정 %d개 삭제",
		"Delete the %d listed accounts and their logins? This cannot be undone in the game.": "위 목록의 계정 %d개와 로그인 정보를 삭제할까요? 게임 안에서는 되돌릴 수 없습니다.",
		"One copy of the user database is saved for all of them. A device that still uses one of these accounts has to start with another one.": "삭제 전에 유저 DB 복사본을 하나만 저장합니다. 이 계정들을 아직 쓰는 기기가 있다면 다른 계정으로 시작해야 합니다.",
		"Nothing was deleted: none of these accounts is unused any more.":                                                                       "삭제하지 않았습니다: 목록의 계정 중에 아직 사용하지 않는 계정이 없습니다.",
		"Nothing was deleted: ":                                "삭제하지 못했습니다: ",
		"Deleted accounts: %d.":                                "계정 %d개를 삭제했습니다.",
		"Kept, because they are used now or already gone: %d.": "사용 중이거나 이미 없어서 그대로 둔 계정: %d개.",
		"Backup: ": "백업: ",

		// -- account reset (webui/user/reset.go) -------------------------
		"Resetting DLP removes the cleared floors, the used cards and the ranking scores of this account. The ranking scores can't be restored.": "DLP를 초기화하면 이 계정의 클리어한 층, 카드 사용 횟수, 랭킹 점수가 지워집니다. 랭킹 점수는 되돌릴 수 없습니다.",
		"DLP progress, used cards and ranking scores were reset":                                                                                 "DLP 진행도, 카드 사용 횟수, 랭킹 점수를 초기화했습니다",
		"Danger zone: reset this ACCOUNT": "위험: 이 계정 전체 초기화",
		"This resets your ENTIRE account back to a brand-new-account state. ALL progress, cards, items, decks, costumes and story unlocks will be wiped and this CANNOT be undone. Your login and your take-over password are kept, so the game will keep talking to the server; it will just look like a fresh account. If you might want your data back, export a backup from \"Import / Export account\" first.":                                                                                                      "계정 전체를 새 계정 상태로 되돌립니다. 모든 진행도, 카드, 아이템, 덱, 의상, 스토리 해금이 지워지며 되돌릴 수 없습니다. 로그인 정보와 이어하기 비밀번호는 유지되므로 게임은 그대로 접속되고, 새 계정처럼 보입니다. 데이터를 다시 쓸 수도 있다면 먼저 ‘계정 내보내기 / 가져오기 (백업·복원)’에서 백업을 받아 두세요.",
		"Note: installed mod costumes are SERVER data, not account data, so they are NOT removed by this. To remove installed mods and restore the original game data, use \"Reset server and accounts\" in the app instead (that also resets every account).":                                                                                                                                                                                                                                                           "참고: 설치한 모드 의상은 계정이 아니라 서버의 데이터이므로 지워지지 않습니다. 설치한 모드를 지우고 원래 게임 데이터로 되돌리려면 앱 첫 화면(Android는 콘솔 탭) 아래쪽 고급 작업에 있는 ‘서버·계정 초기화’를 사용하세요. 그때는 계정도 모두 초기화됩니다.",
		"WARNING: This PERMANENTLY resets your ENTIRE account to a fresh new-account state.\n\nALL progress, cards, items, decks, costumes and story unlocks will be lost and this CANNOT be undone.\n\nYour login and your take-over password are kept, so the game will keep working, but everything will be back to a new account.\n\n(Installed mod costumes are server data and are NOT removed. Use \"Reset server and accounts\" in the app for that; it also resets every account.)\n\nAre you absolutely sure?": "경고: 계정 전체를 새 계정 상태로 완전히 초기화합니다.\n\n모든 진행도, 카드, 아이템, 덱, 의상, 스토리 해금이 사라지며 되돌릴 수 없습니다.\n\n로그인 정보와 이어하기 비밀번호는 유지되므로 게임은 계속 접속되지만, 내용은 모두 새 계정으로 돌아갑니다.\n\n(설치한 모드 의상은 서버 데이터라서 지워지지 않습니다. 지우려면 앱의 ‘서버·계정 초기화’를 사용하세요. 그때는 계정도 모두 초기화됩니다.)\n\n정말로 초기화할까요?",
		"Reset account to initial state (keep login)": "계정을 처음 상태로 초기화 (로그인 유지)",
		"Account was reset to its initial state. Your login and your take-over password were kept, so the game can keep talking to the server.": "계정을 처음 상태로 초기화했습니다. 로그인 정보와 이어하기 비밀번호는 그대로이므로 게임은 계속 접속할 수 있습니다.",

		// -- notice manager (notice_manager.go) --------------------------
		"Notice Manager": "공지 관리",
		"Every player can read these notices in the game, on the Notices screen. They are shown as written in every language.": "모든 플레이어가 게임의 공지사항 화면에서 읽을 수 있습니다. 어떤 언어에서든 쓴 그대로 보입니다.",
		"The game lists the newest %d.": "게임 목록에는 최근 %d개가 나옵니다.",
		"Title":                         "제목",
		"Text":                          "내용",
		"Add notice":                    "공지 올리기",
		"Notice added.":                 "공지를 올렸습니다.",
		"No notices.":                   "공지가 없습니다.",
		"Date":                          "날짜",
		"Notice":                        "공지",
		"Delete the notice \"%s\"?":     "\"%s\" 공지를 삭제할까요?",
		"Nothing was added: write a title and a text.":                 "올리지 않았습니다. 제목과 내용을 모두 쓰세요.",
		"Nothing was added: the title can have at most %d characters.": "올리지 않았습니다. 제목은 %d자까지 쓸 수 있습니다.",
		"Nothing was added: the text can have at most %d characters.":  "올리지 않았습니다. 내용은 %d자까지 쓸 수 있습니다.",
		"The notice was not added: ":                                   "공지를 올리지 못했습니다: ",
		"Notice deleted.":                                              "공지를 삭제했습니다.",
		"The notice was not deleted: ":                                 "공지를 삭제하지 못했습니다: ",
		"That notice no longer exists.":                                "그 공지는 이미 없습니다.",

		// -- config editor (config_editor.go) ---------------------------
		"Update server runtime config.": "서버 런타임 설정을 변경합니다.",
		"Note that some configurations will be applied right away, some will requires restarting the server.": "일부 설정은 즉시 적용되며, 일부는 서버를 다시 시작해야 적용됩니다.",
		"Finally, you can always delete the config.json to reset everything to default.":                      "언제든 config.json을 삭제하면 모든 설정이 기본값으로 초기화됩니다.",
		"Reset to current config": "현재 설정으로 되돌리기",
		"Timezone (from tz database, empty = the timezone of this device)": "시간대 (tz 데이터베이스 이름, 비우면 이 기기의 시간대)",
		"Update config": "설정 업데이트",
		"Config updated, some changes will require a server restart to work.":                                                                                                                              "설정이 업데이트되었습니다. 일부 변경 사항은 서버를 다시 시작해야 적용됩니다.",
		"Nothing was saved: this timezone does not exist. Use a name from the tz database, for example Asia/Seoul, or leave it empty.":                                                                     "저장하지 않았습니다. 없는 시간대입니다. Asia/Seoul 같은 tz 데이터베이스 이름을 쓰거나 비워 두세요.",
		"Nothing was saved: a number or a time is empty or not valid. Fill it in and save again.":                                                                                                          "저장하지 않았습니다. 숫자나 시간이 비어 있거나 잘못되었습니다. 채운 뒤 다시 저장하세요.",
		"Nothing was saved: the server can't use this address. Use an address of this device and a port that no other program uses, for example 0.0.0.0:8080. Ports below 1024 often need special rights.": "저장하지 않았습니다. 서버가 쓸 수 없는 주소입니다. 이 기기의 주소와 다른 프로그램이 쓰지 않는 포트를 적으세요. 예: 0.0.0.0:8080. 1024보다 작은 포트는 특별한 권한이 필요할 때가 많습니다.",

		// -- original game CDN ------------------------------------------
		"Original game files use this source CDN or your optional local cache. Added mod files are served automatically by Elichika. Installing content does not change this address.":                                                                                          "게임 원본 파일은 이 원본 CDN 또는 설정한 로컬 캐시에서 가져옵니다. 추가한 모드 파일은 Elichika가 자동으로 제공합니다. 콘텐츠를 설치해도 이 주소는 바뀌지 않습니다.",
		"The source currently points to Elichika itself. Original files must already be local in this mode. If an older installer changed the address, use the default source CDN or enter your previous source, then save. Added mod files work automatically in either mode.": "원본 주소가 현재 Elichika 자체를 가리킵니다. 이 설정을 사용하려면 게임 원본 파일이 기기에 이미 있어야 합니다. 이전 설치 도구가 주소를 바꿨다면 기본 원본 CDN을 선택하거나 기존 원본 주소를 입력한 뒤 저장하세요. 두 경우 모두 추가한 모드 파일은 자동으로 제공됩니다.",
		"Use default source CDN": "기본 원본 CDN 사용",
		"This fills the source CDN field. Save with Update config to apply; your current setting stays unchanged until then.": "원본 CDN 입력란을 채웁니다. 설정 업데이트를 눌러 저장하면 적용됩니다.",

		// -- event selector (event_selector.go) -------------------------
		"Select active event": "활성 이벤트 선택",
		"Note that once you click the change event button, the current event (if any) will be ended, the reward will be given out, and the selected event will be started instantly.": "이벤트 변경 버튼을 누르면 현재 이벤트(있는 경우)가 종료되어 보상이 지급되고, 선택한 이벤트가 즉시 시작됩니다.",
		"This happens even if you have selected the same event, so if you are here by mistake, just go back.":                                                                         "같은 이벤트를 선택해도 동일하게 동작하므로, 실수로 들어왔다면 그냥 뒤로 가세요.",
		"Select and start new event": "새 이벤트 선택 및 시작",
		"Event changed!":             "이벤트가 변경되었습니다!",
		"Schedule next event":        "다음 이벤트 예약",
		"Select and schedule event":  "이벤트 선택 및 예약",
		"Event scheduled!":           "이벤트가 예약되었습니다!",

		// -- maintenance mode (maintenance_mode.go) ---------------------
		"Switch the server to maintainence mode so you can update elichika or do other work.":                                                                   "elichika를 업데이트하거나 다른 작업을 할 수 있도록 서버를 점검 모드로 전환합니다.",
		"Note that once you click the button, elichika will shutdown and the admin webui will become temporarily unavailable.":                                  "버튼을 누르면 elichika가 종료되고 관리자 WebUI가 일시적으로 사용 불가가 됩니다.",
		"It might take a while for elichika to fully shut down and for the maintainence server to be up, howerver it shouldn't take longer than a few minutes.": "elichika가 완전히 종료되고 점검 서버가 시작되기까지 시간이 걸릴 수 있으나, 보통 몇 분을 넘지 않습니다.",
		"If it takes too long, then something went wrong and you'll have to restart elichika manually.":                                                         "너무 오래 걸리면 문제가 발생한 것이므로 elichika를 수동으로 다시 시작해야 합니다.",
		"Note that even if you have a clear error message, elichika will still stop.":                                                                           "명확한 오류 메시지가 있더라도 elichika는 그대로 중지됩니다.",
		"Switch to maintainence mode":                            "점검 모드로 전환",
		"No error detected, trying to start maintenance server.": "오류가 감지되지 않았습니다. 점검 서버를 시작합니다.",

		// -- login (login.html / login.go) ------------------------------
		"Admin Password": "관리자 비밀번호",
		"Login":          "로그인",
		"If you never set an admin password, leave it empty and press Login.": "관리자 비밀번호를 정하지 않았다면 비워 둔 채로 로그인을 누르세요.",
		"You have pressed Enter key, use submit button instead":               "Enter 키를 눌렀습니다. 대신 제출 버튼을 사용하세요.",
		"Wrong password!": "비밀번호가 틀렸습니다!",

		// -- settings and account import (config_editor.go, account_transfer.go)
		"Admin password (leave empty to keep the current one)":          "관리자 비밀번호 (비워 두면 지금 비밀번호를 그대로 둡니다)",
		"Error: the file is not valid login data, nothing was changed.": "로그인 데이터 형식이 올바르지 않습니다. 계정은 변경되지 않았습니다.",

		"Error: the file doesn't contain the login data of an account, nothing was changed.": "파일에 계정 로그인 데이터가 없습니다. 계정은 변경되지 않았습니다.",

		"Imported json data": "JSON 계정 데이터를 가져왔습니다.",

		"%d cards are not in the game data of this server.": "이 서버의 게임 데이터에 없는 카드가 %d장 있습니다.",

		"Error: the uploaded file is not a readable database, nothing was changed.": "데이터베이스를 읽을 수 없습니다. 계정은 변경되지 않았습니다.",

		"Error: the uploaded database doesn't contain an account, nothing was changed.": "데이터베이스에 계정이 없습니다. 계정은 변경되지 않았습니다.",

		"Error: uploaded database contain more than one user\nLoad it up with some other instance of elichika and extract only the user you want.": "데이터베이스에 여러 계정이 있습니다. 다른 Elichika 서버에서 원하는 계정만 내보낸 뒤 다시 시도하세요.",

		"Could not read table %s. Nothing was changed.": "%s 테이블을 읽을 수 없습니다. 계정은 변경되지 않았습니다.",

		"Imported user, old id: %d, new id: %d.\nNote that the authentication is the same with existing data (logged into webui), not imported data.": "계정 데이터를 가져왔습니다. 이전 ID는 %d, 현재 ID는 %d입니다.\n로그인 정보는 현재 계정의 것을 유지합니다.",

		"Could not save the account file. Please try again.": "계정 파일을 저장하지 못했습니다. 다시 시도하세요.",

		"The account file was saved.": "계정 파일을 저장했습니다.",

		"Choose a .db or .json file first. Nothing was changed.": "먼저 .db 또는 .json 파일을 고르세요. 아무것도 바뀌지 않았습니다.",
		"Must be .db or .json":                               ".db 또는 .json 파일만 가져올 수 있습니다.",
		"This will overwrite existing data, import account?": "지금 계정의 데이터를 이 파일의 내용으로 덮어씁니다. 가져올까요?",

		// -- questions before one-tap actions (maintenance_mode.go, event_selector.go)
		"Stop the server now and switch to maintenance mode? If the maintenance server does not start, you have to start the server again yourself.": "지금 서버를 끄고 점검 모드로 바꿀까요? 점검 서버가 켜지지 않으면 서버를 직접 다시 시작해야 합니다.",
		"End the current event now, give out its rewards and start the selected event? This cannot be undone.":                                       "지금 진행 중인 이벤트를 끝내고 보상을 지급한 뒤, 선택한 이벤트를 바로 시작할까요? 되돌릴 수 없습니다.",

		// -- names and choices of the settings (config/runtime.go, shown by config_editor.go)
		"Server's address":                     "서버 주소 (이 기기의 주소:포트)",
		"CDN server's partial file capability": "원본 파일 서버의 부분 파일 지원 방식 (모르면 그대로 두세요)",
		"Has static partial file":              "정적 부분 파일",
		"Has partial file mapping":             "부분 파일 매핑",
		"Has range API":                        "범위 API",
		"Nothing":                              "없음",
		"CDN cache directory (empty = the local static/ folder, the PC default; e.g. ~/storage/downloads/sukusta/packs on Android)": "받아 둔 게임 파일을 저장할 폴더 (비우면 기본 폴더)",
		"Concurrent Archive.org pack downloads (1-32)": "archive.org 동시 연결 수 (1-32)",
		"Partner tap bond reward":                      "파트너 터치 시 인연 보상",
		"Autoplay judge type":                          "자동 플레이 판정",
		"None":                                         "없음",
		"Enable tutorial":                              "튜토리얼 사용",
		"Disable login bonus rewards and animations":   "로그인 보너스 지급과 연출 끄기",
		"Login bonus reset time":                       "로그인 보너스 초기화 시각",
		"Default item count":                           "기본 아이템 수량",
		"Mission progress multiplier":                  "미션 진행 배율",
		"Resource config":                              "재화 규칙",
		"Original":                                     "원본",
		"Comfortable":                                  "편의 설정",
		"Free":                                         "자유",
		"Event frequency":                              "자동 이벤트 주기",
		"Disabled":                                     "사용 안 함",
		"once per day":                                 "매일",
		"once per week":                                "매주",
		"Maintenance Url":                              "점검 안내 URL",
		"Trust loopback (127.0.0.1) without login - single-user local/APK use only": "이 기기에서 열 때는 로그인 없이 사용 (혼자 쓰는 기기에서만 켜세요)",
		"WebUI language (default; override per-request with ?l=)":                   "계정·서버 페이지 기본 언어",
		"Game-data language(s) to load at startup (fewer = faster server start)":    "서버 시작 시 불러올 게임 데이터 언어 (적을수록 서버가 빨리 켜집니다)",
		"All languages (ja, en, zh, ko)":                                            "모든 언어 (ja, en, zh, ko)",
		"Japanese only":                                                             "일본어만",
		"English only":                                                              "영어만",
		"Korean only":                                                               "한국어만",
		"Chinese only":                                                              "중국어만",

		// -- account pages (webui/user: logged_in_user.html, user.go, reset.go)
		"User Id:":                                    "계정 ID:",
		"Logout":                                      "로그아웃",
		"Client language:":                            "게임 언어:",
		"Import / Export account":                     "계정 내보내기 / 가져오기 (백업·복원)",
		"Resource helper":                             "아이템 받기",
		"Account builder":                             "계정 빠르게 키우기",
		"Reset Progress":                              "진행 상황 초기화",
		"(Advanced) Add item using id":                "(고급) 번호로 아이템 추가",
		"Choose aspect(s) to reset: ":                 "초기화할 항목을 고르세요:",
		"Main story":                                  "메인 스토리",
		"Side story (card story)":                     "사이드 스토리 (카드 스토리)",
		"Member story (bond episode)":                 "멤버 스토리 (인연 에피소드)",
		"Linkage story (anime tie-in)":                "연동 스토리 (애니메이션 연계)",
		"Event story":                                 "이벤트 스토리",
		"DLP (floors, used cards and ranking scores)": "DLP (층, 카드 사용 횟수, 랭킹 점수)",
		"Clear":          "선택 해제",
		"Reset progress": "진행 상황 초기화",
		"Reset the progress of the selected items? This cannot be undone.": "선택한 항목의 진행 상황을 초기화할까요? 되돌릴 수 없습니다.",

		// -- hints and questions of the forms (generate_web_form.go, event_selector.go, account_builder.go)
		"Enter does nothing here. Use the button below.":                                                                 "Enter 키로는 실행되지 않습니다. 아래 버튼을 눌러 주세요.",
		"The event you choose below becomes the next event. Only one can be scheduled; choosing again replaces it.":      "아래에서 고른 이벤트가 다음 이벤트가 됩니다. 하나만 예약할 수 있고, 다시 고르면 바뀝니다.",
		"The list does not show what is scheduled now. If nothing is scheduled, the server picks the next event itself.": "지금 무엇이 예약되어 있는지는 이 목록에 표시되지 않습니다. 예약이 없으면 다음 이벤트는 서버가 알아서 고릅니다.",
		"The event frequency is Disabled in the settings, so an event you schedule here does not start and the server picks none. Choose a frequency in the Config Editor first, or start an event right away in the Event Selector.": "설정에서 '자동 이벤트 주기'가 '사용 안 함'이라, 여기서 예약한 이벤트는 시작되지 않고 서버가 이벤트를 고르지도 않습니다. 먼저 '설정 편집기'에서 주기를 고르거나, '이벤트 선택'에서 이벤트를 바로 시작하세요.",
		"This will DESTROY your existing progress, proceed?": "지금까지의 진행 상황이 모두 사라집니다. 계속할까요?",

		// -- failed requests (logged_in_admin.html, logged_in_user.html)
		"The request failed (code %d). Check that the server is running and try again.": "요청이 실패했습니다 (코드 %d). 서버가 켜져 있는지 확인하고 다시 해 보세요.",

		// -- backup page (account_transfer.go)
		"Import or export account. Note that importing account WILL RESET CURRENT PROGRESS, so you might want to create a backup through export first.":                                                                                                "계정을 내보내거나(백업) 가져옵니다(복원). 계정을 가져오면 지금의 진행 상황이 모두 바뀌므로, 먼저 내보내기로 백업을 만들어 두세요.",
		"Exporting to .db will export all the data stored by server, but the data will only works for (this and future versions of) elichika, and servers that support this format.":                                                                   ".db로 내보내면 서버에 저장된 이 계정의 데이터를 모두 내보냅니다. 이 파일은 elichika(지금 버전과 이후 버전)와 같은 형식을 지원하는 서버에서만 쓸 수 있습니다.",
		"Exporting to .json will only export login data as received by the game, which contain most relevant data but not everything. This data is canonical and should be supported by all server implementation, if they do support account import.": ".json으로 내보내면 게임이 로그인할 때 받는 데이터만 내보냅니다. 중요한 데이터는 대부분 들어 있지만 전부는 아닙니다. 계정 가져오기를 지원하는 다른 서버에서도 쓸 수 있는 표준 형식입니다.",
		"Using japanese server data on global client can lead to issues, but you can import GL account to JP server and it should still work.":                                                                                                         "일본판 서버의 데이터를 글로벌판 게임에서 쓰면 문제가 생길 수 있습니다. 글로벌판 계정을 일본판 서버로 가져오는 것은 대체로 문제없이 됩니다.",
		"For importing account from pcap, extract it to a json first, learn about it":                                                                                                                                                                  "pcap(통신 기록 파일)에서 계정을 가져오려면 먼저 json 파일로 바꿔야 합니다. 방법은 다음 문서에 있습니다:",
		"here.":           "설명 문서 (영어)",
		"Export to .db":   ".db로 내보내기",
		"Export to .json": ".json으로 내보내기",
		"Import account":  "계정 가져오기",

		// -- results of the progress reset (reset.go)
		"Main story progress was reset":                            "메인 스토리 진행 상황을 초기화했습니다",
		"Side story progress was reset":                            "사이드 스토리 진행 상황을 초기화했습니다",
		"Bond story progress was reset":                            "멤버 스토리(인연 에피소드) 진행 상황을 초기화했습니다",
		"Linkage story progress was reset":                         "연동 스토리 진행 상황을 초기화했습니다",
		"Event story unlock progress was reset, memory keys added": "이벤트 스토리 해금 상황을 초기화하고 메모리 키를 지급했습니다",
		"There was nothing to reset!":                              "초기화할 항목을 고르지 않았습니다. 아무것도 바뀌지 않았습니다.",
	},
	"ja": {
		// -- account actions -------------------------------------------
		"User doesn't exist!": "アカウントが見つかりません。",
		"Finish the tutorial (in game) first before using the WebUI!":                                                                                                                "ゲームでチュートリアルを終えてからアカウント画面をご利用ください。",
		"Perform actions in the game quickly, just like you actually did the things in the client!":                                                                                  "ゲーム内の操作をこの画面でまとめて実行できます。",
		"Note that this feature perform \"simulated client actions\" on your account, if you just want some help with the resource then you should use the Resource Helper instead.": "この機能はアカウントの進行状況を変更します。アイテムのみ必要な場合は「アイテムを受け取る」を使ってください。",
		"To use, just click on the relevant button after setting the input, if there's any.":                                                                                         "値を入力するか対象を選んでから、各ボタンを押してください。",
		"Some request will take a while to finish, be patience and wait for it.":                                                                                                     "時間がかかる操作もあります。完了までお待ちください。",
		"Also, don't be too greedy or your account might become unplayable due to overflow.":                                                                                         "大きすぎる値を入力すると、上限を超えてプレイできなくなる場合があります。",
		"Finally, if you just want to have a maxed out account then click the button on the right":                                                                                   "すべての項目を最大にするには、次のボタンを押してください。",
		"Get Maxed out Account": "すべての項目を最大にする",
		"Done":                  "完了しました。",
		"Add user EXP":          "プレイヤー経験値を追加",
		"Add user exp":          "経験値を追加",
		"Add LP":                "LPを追加",
		"Add Star Gem":          "ラブカスターを追加",
		"Add member coin":       "メンバーコインを追加",
		"Add login day":         "ログイン日数を追加",
		"Added user EXP: %d":    "プレイヤー経験値を%d追加しました。",
		"Added LP: %d":          "LPを%d追加しました。",
		"Added star gem: %d":    "ラブカスターを%d個追加しました。",
		"Added member coin: %d": "メンバーコインを%d枚追加しました。",
		"Added login day: %d":   "ログイン日数を%d日追加しました。",
		"Add costume":           "衣装を追加",
		"All costumes":          "すべての衣装",
		"Paid costumes":         "有料衣装",
		"Added costumes":        "衣装を追加しました。",
		"Clear ALL missions":    "すべてのミッションを達成",
		"I want to clear ALL missions and lose track of the current progress": "現在の進行状況を消去し、すべてのミッションを達成済みにします。",
		"Clear all missions": "ミッションをすべて達成",
		"Check the confirm box if you really want to complete all missions":               "すべてのミッションを達成するには確認欄にチェックを入れてください。",
		"Cleared all mission, all reward delivered":                                       "すべてのミッションを達成し、報酬を付与しました。",
		"Clear ALL beginner challenge":                                                    "初心者課題をすべて達成",
		"I want to clear ALL  beginner challenges and lose track of the current progress": "現在の進行状況を消去し、すべての初心者課題を達成済みにします。",
		"Clear all challenges":                                                            "課題をすべて達成",
		"Check the confirm box if you really want to complete all challenges":             "すべての課題を達成するには確認欄にチェックを入れてください。",
		"Cleared all beginner challenges":                                                 "初心者課題をすべて達成しました。",
		"Everyone":                                                                        "全員",
		"Add 1 copy of all cards of":                                                      "対象の全カードを1枚ずつ追加",
		"Add card":                                                                        "カードを追加",
		"Added cards":                                                                     "カードを追加しました。",
		"Increase to max limit break all owned cards of":                                  "対象の所持カードをすべて最大まで限界突破",
		"Increase Limit Break":                                                            "限界突破",
		"Max limit breaked cards":                                                         "所持カードを最大まで限界突破しました。",
		"Increase bond point of":                                                          "キズナポイントを追加する対象",
		"by":                                                                              "追加量",
		"Increase Bond":                                                                   "キズナポイントを追加",
		"Increased bond points":                                                           "キズナポイントを追加しました。",
		"Unlock all available bond board boards of":                                       "対象のキズナボードを可能な限りすべて解放",
		"Unlock boards":                                                                   "ボードを解放",
		"Unlocked bond board(s)":                                                          "キズナボードを解放しました。",
		"Practice (tiles and level) all owned cards of":                                   "対象の所持カードをすべて特訓・レベルアップ",
		"Practice":                      "特訓",
		"Practiced(s)":                  "特訓が完了しました。",
		"Finish owned bond episodes of": "対象の解放済みキズナエピソードを読了",
		"Finish":                        "完了",
		"Finished bond episodes":        "キズナエピソードを読了しました。",
		"Finish main story":             "メインストーリーを読了",
		"I want to finish the whole main stories and lose track of the current progress": "現在の進行状況を消去し、メインストーリーをすべて読了済みにします。",
		"Unlock": "解放",
		"Check the confirm box if you really want to finish main story": "メインストーリーを読了するには確認欄にチェックを入れてください。",
		"Finish main story!":                                          "メインストーリーを読了しました。",
		"Unlock voice lines":                                          "ボイスを解放",
		"Unlocked all voice lines!":                                   "すべてのボイスを解放しました。",
		"Unlock all backgrounds":                                      "すべての背景を解放",
		"Unlocked all backgrounds!":                                   "すべての背景を解放しました。",
		"Unlock all event stories":                                    "すべてのイベントストーリーを解放",
		"Unlocked all event stories!":                                 "すべてのイベントストーリーを解放しました。",
		"Add some resource to make your playthrough easier / faster.": "ゲームで使うアイテムをプレゼントボックスに送ります。",
		"You can (or at least will be able to) get all the (relevant) resource from the game, but some will take forever (like signed boards).": "サイン色紙のようにゲーム内で集めるのに時間がかかるアイテムも受け取れます。",
		"To use, just click on the add button after setting the amount":                                                                         "数量を入力して追加ボタンを押してください。",
		"Don't be too greedy or your account might become unplayable due to overflow.":                                                          "受け取りすぎると上限を超えてプレイできなくなる場合があります。",
		"If you want to get things done, you can try the account builder instead!":                                                              "進行状況も変更する場合は「アカウント育成ツール」を使ってください。",
		"Add":                                  "追加",
		"Add accessories of selected rarities": "選択したレアリティのアクセサリーを追加",
		"amount of each accessory:":            "種類ごとの数量",
		"No accessory to add, choose at least 1 rarity":                                            "アクセサリーのレアリティを1つ以上選んでください。",
		"Added accessories to the present box, they will expire in 1 hour so be sure to get them":  "アクセサリーをプレゼントボックスに送りました。1時間以内にお受け取りください。",
		"Added resources to your present box, they will expire in 1 hour so be sure to claim them": "アイテムをプレゼントボックスに送りました。1時間以内にお受け取りください。",
		"Add training materials (including memorials and signed boards)":                           "特訓素材を追加（メモリー・サイン色紙を含む）",
		"Add grade up items":                    "覚醒アイテムを追加",
		"Add training tickets":                  "合宿チケットを追加",
		"Add LP candies":                        "LPキャンディを追加",
		"Add exchange currencies":               "交換用アイテムを追加",
		"Add accessory practice items":          "アクセサリー強化アイテムを追加",
		"Add accessory rarity up items":         "アクセサリーレアリティアップアイテムを追加",
		"Add skip ticket":                       "スキップチケットを追加",
		"Add memory key (open old event story)": "メモリーキーを追加（過去のイベントストーリーを解放）",
		"Add water bottle (recover DLP PP)":     "ウォーターボトルを追加（DLPのPPを回復）",

		// -- individual presents
		"This feature requires understanding of the item id system of the game, DO NOT use it if you don't know what you are doing.":    "ゲームのアイテムIDの仕組みを理解している場合のみ使用してください。",
		"Even if you know what you're doing, it's still a good idea to make a backup.":                                                  "操作前にバックアップを取ることをおすすめします。",
		"Finally, if you added the wrong item, then you can wait for it to expire and you should have no problem with the present box.": "誤って送ったアイテムは受け取らず、期限が切れるまでお待ちください。",
		"Content id:":     "アイテムID",
		"Content type:":   "アイテムの種類",
		"Content amount:": "数量",
		"Nothing was added: enter a content id, and an amount of at least 1.":                             "アイテムIDと1以上の数量を入力してください。何も追加されていません。",
		"Nothing was added: the game has no item (%d %d).":                                                "ゲーム内にアイテム（%d %d）がないため、追加できませんでした。",
		"Added item (%d %d) %d times to present box. It will expire in 1 hour, so be sure to collect it.": "アイテム（%d %d）を%d個プレゼントボックスに送りました。1時間以内にお受け取りください。",

		// -- language picker --------------------------------------------
		"Language": "言語",

		// -- navigation / shared ----------------------------------------
		"Return to main menu": "メインメニューに戻る",

		// -- admin index ------------------------------------------------
		"Config Editor":                   "設定エディタ",
		"Event Selector":                  "イベント選択",
		"Event Scheduler":                 "イベント予約",
		"Maintenance Mode (for updating)": "メンテナンスモード（更新用）",

		// -- user manager (user_manager.go) ------------------------------
		"User Manager": "ユーザー管理",
		"Delete an account completely, including its login. A full copy of the user database is saved first; to undo, stop the server, delete userdata.db-journal if it exists, and put that file back as userdata.db.": "ログイン情報を含めてアカウントを完全に削除します。削除前にユーザーデータベース全体をコピーします。元に戻すにはサーバーを停止し、userdata.db-journal があれば削除してから、そのファイルを userdata.db として戻してください。",
		"Only the newest %d of these copies are kept. Older ones are removed when an account is deleted.":                                                                                                               "このコピーは新しいものから %d 件だけ残します。それより古いものは、アカウントを削除するときに消去されます。",
		"Delete an account only while that player is not playing.":                                                                                                                                                      "そのプレイヤーがプレイしていないときだけ削除してください。",
		"No accounts.": "アカウントがありません。",
		"User ID":      "ユーザーID",
		"Name":         "名前",
		"Last login":   "最終ログイン",
		"Delete":       "削除",
		"Delete account %d (%s) and its login? This cannot be undone in the game.": "アカウント %d（%s）とログイン情報を削除しますか？ゲーム内では元に戻せません。",
		"Choose an account to delete.":                                             "削除するアカウントを選んでください。",
		"That account no longer exists.":                                           "そのアカウントはもうありません。",
		"The account was not deleted: ":                                            "アカウントを削除できませんでした: ",
		"Deleted. Backup: ":                                                        "削除しました。バックアップ: ",

		// -- unused accounts (user_manager.go) ---------------------------
		"Unused accounts": "使われていないアカウント",
		"Every new installation of the game creates an account, even if another account is used afterwards. Nothing is deleted automatically. An account is only listed here if all of this is true:": "ゲームを新しくインストールするたびに、その後で別のアカウントを使う場合でもアカウントが 1 つ作られます。自動で削除されることはありません。次の条件をすべて満たすアカウントだけがここに表示されます。",
		"The last login is more than %d days ago, and there was none after the day it was created.":                                                                                                   "最終ログインが %d 日より前で、作成した日より後にログインしていない。",
		"It never finished a live, a story or a lesson, and its cards were never trained.":                                                                                                            "ライブ、ストーリー、レッスンを一度も終えておらず、カードの特訓もしていない。",
		"It never scouted, and never received or spent an item, gold or gems.":                                                                                                                        "スカウトをしたことがなく、アイテム、ゴールド、ジェムを受け取ったことも使ったこともない。",
		"It still has the name, the birthday, the profile, the partner, the outfits and the formations of a new account.":                                                                             "名前、誕生日、プロフィール、パートナー、衣装、編成が新規アカウントのまま。",
		"Only looking around or watching MVs changes nothing in an account, so it can be listed after that.":                                                                                          "画面を見て回ったり MV を見たりしただけのアカウントは何も変わらないため、一覧に出ることがあります。",
		"It has no password and no friends.":                                                 "パスワードもフレンドもない。",
		"There are no unused accounts.":                                                      "使われていないアカウントはありません。",
		"Unused accounts found: %d":                                                          "使われていないアカウント: %d 件",
		"(There can be more. They are shown after these are deleted.)":                       "（ほかにもある場合は、これらを削除した後に表示されます。）",
		"Delete the %d listed accounts":                                                      "上の一覧の %d 件を削除",
		"Delete the %d listed accounts and their logins? This cannot be undone in the game.": "上の一覧の %d 件のアカウントとログイン情報を削除しますか？ゲーム内では元に戻せません。",
		"One copy of the user database is saved for all of them. A device that still uses one of these accounts has to start with another one.": "削除前にユーザーデータベースのコピーを 1 つだけ保存します。これらのアカウントをまだ使っている端末は、別のアカウントで始める必要があります。",
		"Nothing was deleted: none of these accounts is unused any more.":                                                                       "削除しませんでした: 一覧のアカウントに、使われていないものはもうありません。",
		"Nothing was deleted: ":                                "削除できませんでした: ",
		"Deleted accounts: %d.":                                "%d 件のアカウントを削除しました。",
		"Kept, because they are used now or already gone: %d.": "使われるようになったか、すでにないため、そのままにしたアカウント: %d 件。",
		"Backup: ": "バックアップ: ",

		// -- account reset (webui/user/reset.go) -------------------------
		"Resetting DLP removes the cleared floors, the used cards and the ranking scores of this account. The ranking scores can't be restored.": "DLP をリセットすると、このアカウントのクリアしたフロア、カードの使用回数、ランキングのスコアが消えます。ランキングのスコアは元に戻せません。",
		"DLP progress, used cards and ranking scores were reset":                                                                                 "DLP の進行状況、カードの使用回数、ランキングのスコアをリセットしました",
		"Danger zone: reset this ACCOUNT": "危険: このアカウントを初期化",
		"This resets your ENTIRE account back to a brand-new-account state. ALL progress, cards, items, decks, costumes and story unlocks will be wiped and this CANNOT be undone. Your login and your take-over password are kept, so the game will keep talking to the server; it will just look like a fresh account. If you might want your data back, export a backup from \"Import / Export account\" first.":                                                                                                      "アカウント全体を新規アカウントの状態に戻します。進行状況、カード、アイテム、編成、衣装、ストーリーの解放はすべて消え、元に戻せません。ログイン情報と引き継ぎパスワードは残るので、ゲームはそのまま接続でき、新規アカウントのように見えます。データが後で必要になるかもしれない場合は、先に「アカウントのエクスポート / インポート（バックアップ・復元）」でバックアップを保存してください。",
		"Note: installed mod costumes are SERVER data, not account data, so they are NOT removed by this. To remove installed mods and restore the original game data, use \"Reset server and accounts\" in the app instead (that also resets every account).":                                                                                                                                                                                                                                                           "注意: インストールした MOD 衣装はアカウントではなくサーバーのデータなので、消えません。MOD を削除して元のゲームデータに戻すには、アプリの最初の画面の高度な操作（作業）にある「サーバーとアカウントを初期化」を使ってください。その場合はアカウントもすべて初期化されます。",
		"WARNING: This PERMANENTLY resets your ENTIRE account to a fresh new-account state.\n\nALL progress, cards, items, decks, costumes and story unlocks will be lost and this CANNOT be undone.\n\nYour login and your take-over password are kept, so the game will keep working, but everything will be back to a new account.\n\n(Installed mod costumes are server data and are NOT removed. Use \"Reset server and accounts\" in the app for that; it also resets every account.)\n\nAre you absolutely sure?": "警告: アカウント全体を新規アカウントの状態に完全に戻します。\n\n進行状況、カード、アイテム、編成、衣装、ストーリーの解放はすべて失われ、元に戻せません。\n\nログイン情報と引き継ぎパスワードは残るのでゲームはそのまま動きますが、内容はすべて新規アカウントに戻ります。\n\n(インストールした MOD 衣装はサーバーのデータなので消えません。消すにはアプリの「サーバーとアカウントを初期化」を使ってください。その場合はアカウントもすべて初期化されます。)\n\n本当に初期化しますか?",
		"Reset account to initial state (keep login)": "アカウントを初期状態に戻す (ログインは維持)",
		"Account was reset to its initial state. Your login and your take-over password were kept, so the game can keep talking to the server.": "アカウントを初期状態に戻しました。ログイン情報と引き継ぎパスワードはそのままなので、ゲームは引き続き接続できます。",

		// -- notice manager (notice_manager.go) --------------------------
		"Notice Manager": "お知らせ管理",
		"Every player can read these notices in the game, on the Notices screen. They are shown as written in every language.": "すべてのプレイヤーがゲームのお知らせ画面で読めます。どの言語でも書いたとおりに表示されます。",
		"The game lists the newest %d.": "ゲームの一覧には新しいものから %d 件が表示されます。",
		"Title":                         "タイトル",
		"Text":                          "本文",
		"Add notice":                    "お知らせを追加",
		"Notice added.":                 "お知らせを追加しました。",
		"No notices.":                   "お知らせはありません。",
		"Date":                          "日付",
		"Notice":                        "お知らせ",
		"Delete the notice \"%s\"?":     "お知らせ「%s」を削除しますか？",
		"Nothing was added: write a title and a text.":                 "追加していません。タイトルと本文を入力してください。",
		"Nothing was added: the title can have at most %d characters.": "追加していません。タイトルは %d 文字までです。",
		"Nothing was added: the text can have at most %d characters.":  "追加していません。本文は %d 文字までです。",
		"The notice was not added: ":                                   "お知らせを追加できませんでした: ",
		"Notice deleted.":                                              "お知らせを削除しました。",
		"The notice was not deleted: ":                                 "お知らせを削除できませんでした: ",
		"That notice no longer exists.":                                "そのお知らせはもうありません。",

		// -- config editor ----------------------------------------------
		"Update server runtime config.": "サーバーのランタイム設定を変更します。",
		"Note that some configurations will be applied right away, some will requires restarting the server.": "一部の設定はすぐに反映され、一部はサーバーの再起動が必要です。",
		"Finally, you can always delete the config.json to reset everything to default.":                      "config.json を削除すれば、いつでもすべての設定を初期値に戻せます。",
		"Reset to current config": "現在の設定に戻す",
		"Timezone (from tz database, empty = the timezone of this device)": "タイムゾーン（tz データベースの名前、空欄ならこの端末のタイムゾーン）",
		"Update config": "設定を更新",
		"Config updated, some changes will require a server restart to work.":                                                                                                                              "設定を更新しました。一部の変更はサーバーの再起動が必要です。",
		"Nothing was saved: this timezone does not exist. Use a name from the tz database, for example Asia/Seoul, or leave it empty.":                                                                     "保存していません。このタイムゾーンは存在しません。Asia/Seoul のような tz データベースの名前を使うか、空欄にしてください。",
		"Nothing was saved: a number or a time is empty or not valid. Fill it in and save again.":                                                                                                          "保存していません。数値または時刻が空欄か正しくありません。入力してから、もう一度保存してください。",
		"Nothing was saved: the server can't use this address. Use an address of this device and a port that no other program uses, for example 0.0.0.0:8080. Ports below 1024 often need special rights.": "保存していません。サーバーがこのアドレスを使えません。この端末のアドレスと、他のプログラムが使っていないポートを入力してください。例: 0.0.0.0:8080。1024 未満のポートは特別な権限が必要な場合があります。",

		// -- original game CDN ------------------------------------------
		"Original game files use this source CDN or your optional local cache. Added mod files are served automatically by Elichika. Installing content does not change this address.":                                                                                          "元のゲームファイルはこの配信元CDN、または設定済みのローカルキャッシュから取得します。追加したModファイルはElichikaが自動で配信します。コンテンツをインストールしてもこのアドレスは変わりません。",
		"The source currently points to Elichika itself. Original files must already be local in this mode. If an older installer changed the address, use the default source CDN or enter your previous source, then save. Added mod files work automatically in either mode.": "現在の配信元はElichika自身を指しています。この設定を使うには、元のゲームファイルが端末に保存されている必要があります。古いインストーラーがアドレスを変えた場合は、既定の配信元CDNを選ぶか、以前の配信元を入力して保存してください。どちらの場合も追加したModファイルは自動で配信されます。",
		"Use default source CDN": "既定の配信元CDNを使用",
		"This fills the source CDN field. Save with Update config to apply; your current setting stays unchanged until then.": "配信元CDN欄を入力します。「設定を更新」で保存すると反映されます。",

		// -- event selector ---------------------------------------------
		"Select active event": "アクティブなイベントを選択",
		"Note that once you click the change event button, the current event (if any) will be ended, the reward will be given out, and the selected event will be started instantly.": "イベント変更ボタンを押すと、現在のイベント（あれば）が終了して報酬が配布され、選択したイベントが即座に開始されます。",
		"This happens even if you have selected the same event, so if you are here by mistake, just go back.":                                                                         "同じイベントを選んでも同様に動作するので、誤って開いた場合は戻ってください。",
		"Select and start new event": "新しいイベントを選択して開始",
		"Event changed!":             "イベントを変更しました！",
		"Schedule next event":        "次のイベントを予約",
		"Select and schedule event":  "イベントを選択して予約",
		"Event scheduled!":           "イベントを予約しました！",

		// -- maintenance mode -------------------------------------------
		"Switch the server to maintainence mode so you can update elichika or do other work.":                                                                   "elichika の更新やその他の作業ができるよう、サーバーをメンテナンスモードに切り替えます。",
		"Note that once you click the button, elichika will shutdown and the admin webui will become temporarily unavailable.":                                  "ボタンを押すと elichika が停止し、管理者 WebUI は一時的に利用できなくなります。",
		"It might take a while for elichika to fully shut down and for the maintainence server to be up, howerver it shouldn't take longer than a few minutes.": "elichika が完全に停止してメンテナンスサーバーが起動するまで時間がかかることがありますが、通常は数分以内です。",
		"If it takes too long, then something went wrong and you'll have to restart elichika manually.":                                                         "時間がかかりすぎる場合は問題が発生しているので、elichika を手動で再起動してください。",
		"Note that even if you have a clear error message, elichika will still stop.":                                                                           "明確なエラーメッセージが出ても、elichika はそのまま停止します。",
		"Switch to maintainence mode":                            "メンテナンスモードに切り替え",
		"No error detected, trying to start maintenance server.": "エラーは検出されませんでした。メンテナンスサーバーを起動します。",

		// -- login ------------------------------------------------------
		"Admin Password": "管理者パスワード",
		"Login":          "ログイン",
		"If you never set an admin password, leave it empty and press Login.": "管理者パスワードを決めていない場合は、空欄のままログインを押してください。",
		"You have pressed Enter key, use submit button instead":               "Enter キーが押されました。代わりに送信ボタンを使用してください。",
		"Wrong password!": "パスワードが違います！",

		// -- settings and account import (config_editor.go, account_transfer.go)
		"Admin password (leave empty to keep the current one)":          "管理者パスワード（空欄なら今のパスワードのまま）",
		"Error: the file is not valid login data, nothing was changed.": "ログインデータの形式が正しくありません。アカウントは変更されていません。",

		"Error: the file doesn't contain the login data of an account, nothing was changed.": "ファイルにアカウントのログインデータがありません。アカウントは変更されていません。",

		"Imported json data": "JSON のアカウントデータを読み込みました。",

		"%d cards are not in the game data of this server.": "このサーバーのゲームデータにないカードが %d 枚あります。",

		"Error: the uploaded file is not a readable database, nothing was changed.": "データベースを読み込めません。アカウントは変更されていません。",

		"Error: the uploaded database doesn't contain an account, nothing was changed.": "データベースにアカウントがありません。アカウントは変更されていません。",

		"Error: uploaded database contain more than one user\nLoad it up with some other instance of elichika and extract only the user you want.": "データベースに複数のアカウントがあります。別の Elichika サーバーで必要なアカウントだけを書き出してから、もう一度お試しください。",

		"Could not read table %s. Nothing was changed.": "テーブル %s を読み込めません。アカウントは変更されていません。",

		"Imported user, old id: %d, new id: %d.\nNote that the authentication is the same with existing data (logged into webui), not imported data.": "アカウントを読み込みました。以前の ID は %d、現在の ID は %d です。\n現在のアカウントのログイン情報を引き続き使用します。",

		"Could not save the account file. Please try again.": "アカウントファイルを保存できませんでした。もう一度お試しください。",

		"The account file was saved.": "アカウントファイルを保存しました。",

		"Choose a .db or .json file first. Nothing was changed.": "先に .db か .json のファイルを選んでください。何も変更していません。",
		"Must be .db or .json":                               ".db か .json のファイルだけインポートできます。",
		"This will overwrite existing data, import account?": "今のアカウントのデータをこのファイルの内容で上書きします。インポートしますか？",

		// -- questions before one-tap actions (maintenance_mode.go, event_selector.go)
		"Stop the server now and switch to maintenance mode? If the maintenance server does not start, you have to start the server again yourself.": "今すぐサーバーを止めてメンテナンスモードに切り替えますか？メンテナンスサーバーが起動しない場合は、自分でサーバーを起動し直す必要があります。",
		"End the current event now, give out its rewards and start the selected event? This cannot be undone.":                                       "開催中のイベントを今すぐ終了して報酬を配り、選んだイベントを開始しますか？元に戻せません。",

		// -- names and choices of the settings (config/runtime.go, shown by config_editor.go)
		"Server's address":                     "サーバーアドレス（この端末のアドレス:ポート）",
		"CDN server's partial file capability": "元ファイルサーバーの部分ファイル対応（分からなければそのまま）",
		"Has static partial file":              "静的部分ファイル",
		"Has partial file mapping":             "部分ファイルマッピング",
		"Has range API":                        "範囲API",
		"Nothing":                              "なし",
		"CDN cache directory (empty = the local static/ folder, the PC default; e.g. ~/storage/downloads/sukusta/packs on Android)": "ダウンロードしたゲームファイルの保存フォルダ（空欄なら既定のフォルダ）",
		"Concurrent Archive.org pack downloads (1-32)": "archive.orgの同時接続数 (1-32)",
		"Partner tap bond reward":                      "パートナータップ時の絆報酬",
		"Autoplay judge type":                          "オートプレイ判定",
		"None":                                         "なし",
		"Enable tutorial":                              "チュートリアルを有効にする",
		"Disable login bonus rewards and animations":   "ログインボーナスの配布と演出を無効にする",
		"Login bonus reset time":                       "ログインボーナス更新時刻",
		"Default item count":                           "既定のアイテム数",
		"Mission progress multiplier":                  "ミッション進行倍率",
		"Resource config":                              "リソース設定",
		"Original":                                     "オリジナル",
		"Comfortable":                                  "快適",
		"Free":                                         "自由",
		"Event frequency":                              "自動イベントの頻度",
		"Disabled":                                     "無効",
		"once per day":                                 "毎日",
		"once per week":                                "毎週",
		"Maintenance Url":                              "メンテナンスURL",
		"Trust loopback (127.0.0.1) without login - single-user local/APK use only": "この端末から開くときはログイン不要（1人で使う端末のみ）",
		"WebUI language (default; override per-request with ?l=)":                   "アカウント・サーバーページの既定言語",
		"Game-data language(s) to load at startup (fewer = faster server start)":    "起動時に読み込むゲームデータの言語（少ないほど起動が速い）",
		"All languages (ja, en, zh, ko)":                                            "すべての言語 (ja, en, zh, ko)",
		"Japanese only":                                                             "日本語のみ",
		"English only":                                                              "英語のみ",
		"Korean only":                                                               "韓国語のみ",
		"Chinese only":                                                              "中国語のみ",

		// -- account pages (webui/user: logged_in_user.html, user.go, reset.go)
		"User Id:":                                    "アカウントID:",
		"Logout":                                      "ログアウト",
		"Client language:":                            "ゲームの言語:",
		"Import / Export account":                     "アカウントのエクスポート / インポート（バックアップ・復元）",
		"Resource helper":                             "アイテムを受け取る",
		"Account builder":                             "アカウント育成ツール",
		"Reset Progress":                              "進行状況をリセット",
		"(Advanced) Add item using id":                "（上級者向け）IDでアイテムを追加",
		"Choose aspect(s) to reset: ":                 "リセットする項目を選んでください:",
		"Main story":                                  "メインストーリー",
		"Side story (card story)":                     "サイドストーリー（カードストーリー）",
		"Member story (bond episode)":                 "メンバーストーリー（キズナエピソード）",
		"Linkage story (anime tie-in)":                "連動ストーリー（アニメ連動）",
		"Event story":                                 "イベントストーリー",
		"DLP (floors, used cards and ranking scores)": "DLP（フロア、カード使用回数、ランキングスコア）",
		"Clear":          "選択を解除",
		"Reset progress": "進行状況をリセット",
		"Reset the progress of the selected items? This cannot be undone.": "選んだ項目の進行状況をリセットしますか？元に戻せません。",

		// -- hints and questions of the forms (generate_web_form.go, event_selector.go, account_builder.go)
		"Enter does nothing here. Use the button below.":                                                                 "Enterキーでは実行されません。下のボタンを押してください。",
		"The event you choose below becomes the next event. Only one can be scheduled; choosing again replaces it.":      "下で選んだイベントが次のイベントになります。予約は1つだけで、選び直すと置き換わります。",
		"The list does not show what is scheduled now. If nothing is scheduled, the server picks the next event itself.": "現在の予約内容はこの一覧には表示されません。予約がなければ、次のイベントはサーバーが自動で選びます。",
		"The event frequency is Disabled in the settings, so an event you schedule here does not start and the server picks none. Choose a frequency in the Config Editor first, or start an event right away in the Event Selector.": "設定の「自動イベントの頻度」が「無効」なので、ここで予約したイベントは始まらず、サーバーがイベントを選ぶこともありません。先に「設定エディタ」で頻度を選ぶか、「イベント選択」でイベントをすぐに開始してください。",
		"This will DESTROY your existing progress, proceed?": "これまでの進行状況がすべて消えます。続けますか？",

		// -- failed requests (logged_in_admin.html, logged_in_user.html)
		"The request failed (code %d). Check that the server is running and try again.": "リクエストに失敗しました（コード %d）。サーバーが起動しているか確認して、もう一度お試しください。",

		// -- backup page (account_transfer.go)
		"Import or export account. Note that importing account WILL RESET CURRENT PROGRESS, so you might want to create a backup through export first.":                                                                                                "アカウントをエクスポート（バックアップ）またはインポート（復元）します。インポートすると今の進行状況はすべて置き換わるので、先にエクスポートでバックアップを作っておいてください。",
		"Exporting to .db will export all the data stored by server, but the data will only works for (this and future versions of) elichika, and servers that support this format.":                                                                   ".db にエクスポートすると、サーバーに保存されているこのアカウントのデータをすべて書き出します。このファイルは elichika（現在と今後のバージョン）と、同じ形式に対応したサーバーでのみ使えます。",
		"Exporting to .json will only export login data as received by the game, which contain most relevant data but not everything. This data is canonical and should be supported by all server implementation, if they do support account import.": ".json にエクスポートすると、ゲームがログイン時に受け取るデータだけを書き出します。主なデータはほぼ含まれますが、すべてではありません。アカウントのインポートに対応した他のサーバーでも使える標準的な形式です。",
		"Using japanese server data on global client can lead to issues, but you can import GL account to JP server and it should still work.":                                                                                                         "日本版サーバーのデータをグローバル版のゲームで使うと問題が起きることがあります。グローバル版のアカウントを日本版サーバーにインポートするのは、基本的に問題なく動きます。",
		"For importing account from pcap, extract it to a json first, learn about it":                                                                                                                                                                  "pcap（通信記録ファイル）からアカウントをインポートするには、先に json ファイルに変換してください。方法は次のページにあります:",
		"here.":           "説明ページ（英語）",
		"Export to .db":   ".db にエクスポート",
		"Export to .json": ".json にエクスポート",
		"Import account":  "アカウントをインポート",

		// -- results of the progress reset (reset.go)
		"Main story progress was reset":                            "メインストーリーの進行状況をリセットしました",
		"Side story progress was reset":                            "サイドストーリーの進行状況をリセットしました",
		"Bond story progress was reset":                            "メンバーストーリー（キズナエピソード）の進行状況をリセットしました",
		"Linkage story progress was reset":                         "連動ストーリーの進行状況をリセットしました",
		"Event story unlock progress was reset, memory keys added": "イベントストーリーの解放状況をリセットし、メモリーキーを付与しました",
		"There was nothing to reset!":                              "リセットする項目が選ばれていません。何も変更していません。",
	},
}
