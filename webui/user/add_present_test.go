package user_test

import (
	"elichika/client/response"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/tests/gametest"
	"elichika/userdata"

	"bytes"
	"encoding/base64"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"testing"
	"time"
)

// webuiPage opens a page of the user WebUI with the client language of the player
func webuiPage(player *gametest.Player, path string) string {
	player.T.Helper()
	page, err := http.Get(player.URL() + "/webui/user/" + path + "?l=" + player.Language)
	if err != nil {
		player.T.Fatal(err)
	}
	defer page.Body.Close()
	html, err := io.ReadAll(page.Body)
	if err != nil || page.StatusCode != http.StatusOK {
		player.T.Fatalf("%s: HTTP %d, %v", path, page.StatusCode, err)
	}
	return string(html)
}

// webuiAnswer fills in a form of a page, presses its button and returns the message that is shown.
// The request goes where the button sends it: the language is only part of it if the page passes it on.
func webuiAnswer(player *gametest.Player, path, formId string, values map[string]string) string {
	player.T.Helper()
	button := regexp.MustCompile(`onclick="submit_form\('` + formId + `', '\./(\w+)'( \+ window\.location\.search)?\)"`).FindStringSubmatch(webuiPage(player, path))
	if button == nil {
		player.T.Fatalf("%s has no button for %s", path, formId)
	}
	target := player.URL() + "/webui/user/" + button[1]
	if button[2] != "" {
		target += "?l=" + player.Language
	}
	status, contents := webuiPost(player, target, values)
	result := struct{ Response *string }{}
	if err := json.Unmarshal(contents, &result); err != nil || status != http.StatusOK || result.Response == nil {
		player.T.Fatalf("%s %v: HTTP %d, %s", path, values, status, contents)
	}
	return *result.Response
}

// webuiPost sends the values of a form as the logged in player
func webuiPost(player *gametest.Player, target string, values map[string]string) (int, []byte) {
	player.T.Helper()
	body := &bytes.Buffer{}
	form := multipart.NewWriter(body)
	form.WriteField("user_id", fmt.Sprint(player.UserId))
	form.WriteField("user_session_key", base64.StdEncoding.EncodeToString(player.Authentication().SessionKey))
	for name, value := range values {
		form.WriteField(name, value)
	}
	form.Close()
	answer, err := http.Post(target, form.FormDataContentType(), body)
	if err != nil {
		player.T.Fatal(err)
	}
	defer answer.Body.Close()
	contents, err := io.ReadAll(answer.Body)
	if err != nil {
		player.T.Fatal(err)
	}
	return answer.StatusCode, contents
}

func receiveAllPresents(player *gametest.Player) response.ReceivePresentResponse {
	player.T.Helper()
	presents, received := response.FetchPresentResponse{}, response.ReceivePresentResponse{}
	player.Call("/present/fetch", nil, &presents)
	ids := []int32{}
	for _, present := range presents.PresentItems.Slice {
		ids = append(ids, present.Id)
	}
	player.Call("/present/receive", map[string]any{"ids": ids}, &received)
	return received
}

func TestAddPresentRefusesWhatCannotBeReceived(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	card := gamedata.GamedataByLocale["en"].CardByMemberId[enum.MemberMasterIdRina][0].Id
	server.Exec("DELETE FROM u_present_item")
	for _, item := range [][3]string{
		{fmt.Sprint(enum.ContentTypeCard), "", "1"},
		{fmt.Sprint(enum.ContentTypeCard), "0", "1"},
		{fmt.Sprint(enum.ContentTypeCard), "123", ""},
		{fmt.Sprint(enum.ContentTypeCard), fmt.Sprint(card), "0"},
		{fmt.Sprint(enum.ContentTypeCard), fmt.Sprint(card), "-1"},
		{fmt.Sprint(enum.ContentTypeCard), fmt.Sprint(card), "many"},
		{fmt.Sprint(enum.ContentTypeCard), fmt.Sprint(int64(card) + 1<<32), "1"},
		{fmt.Sprint(enum.ContentTypeAccessory), "123", "1"},
		{fmt.Sprint(enum.ContentTypeSuit), "123", "1"},
		{fmt.Sprint(enum.ContentTypeVoice), "123", "1"},
		{fmt.Sprint(enum.ContentTypeEmblem), "123", "1"},
		{fmt.Sprint(enum.ContentTypeStoryMember), "123", "1"},
		{fmt.Sprint(enum.ContentTypeCustomBackground), "123", "1"},
		{fmt.Sprint(enum.ContentTypeGachaTicket), "0", "1"},
		{fmt.Sprint(enum.ContentTypeTrainingMaterial), "123", "1"},
		{fmt.Sprint(enum.ContentTypeMemberGuildSupport), "123", "1"},
		{fmt.Sprint(enum.ContentTypeGiftBox), "1", "1"},
		{fmt.Sprint(enum.ContentTypeStorySide), "1", "1"},
		{fmt.Sprint(enum.ContentTypeEventMiningBooster), "1", "1"},
		{"99", "1", "1"},
		{"", "1", "1"},
	} {
		message := webuiAnswer(player, "add_present", "add_present", map[string]string{"content_type": item[0], "content_id": item[1], "content_amount": item[2]})
		if !strings.HasPrefix(message, "Nothing was added") {
			t.Fatalf("type %q, id %q, amount %q: %s", item[0], item[1], item[2], message)
		}
	}
	if rows := server.Count("u_present_item", "true"); rows != 0 {
		t.Fatalf("%d presents were added", rows)
	}
}

// Everything the page offers can be added, and received in the game.
func TestAddPresentAndReceiveIt(t *testing.T) {
	server := gametest.NewServer(t)
	for i, language := range []string{"en", "ja"} {
		player := server.NewPlayer(int32(1001+i), language)
		server.Exec("DELETE FROM u_present_item")
		data := gamedata.GamedataByLocale[language]
		ids := map[int32]int32{
			enum.ContentTypeSnsCoin: 0, enum.ContentTypeCardExp: 1100, enum.ContentTypeGameMoney: 1200, enum.ContentTypeSubscriptionCoin: 25001,
			enum.ContentTypeMemberGuildSupport: 27002,
		}
		for id := range data.Card {
			ids[enum.ContentTypeCard] = id
		}
		for id := range data.Suit {
			ids[enum.ContentTypeSuit] = id
		}
		for id := range data.NaviVoice {
			ids[enum.ContentTypeVoice] = id
		}
		for id := range data.Emblem {
			ids[enum.ContentTypeEmblem] = id
		}
		for id := range data.StoryMember {
			ids[enum.ContentTypeStoryMember] = id
		}
		for id := range data.Accessory {
			ids[enum.ContentTypeAccessory] = id
		}
		for id := range data.CustomBackground {
			ids[enum.ContentTypeCustomBackground] = id
		}
		boxed := 0
		options := regexp.MustCompile(`<option value="(\d+)"`).FindAllStringSubmatch(webuiPage(player, "add_present"), -1)
		if len(options) == 0 {
			t.Fatal("the page offers nothing")
		}
		for _, option := range options {
			value, _ := strconv.Atoi(option[1])
			contentType := int32(value)
			id, exist := ids[contentType]
			if !exist {
				if len(data.ContentsByContentType[contentType]) == 0 {
					t.Fatalf("type %d is offered, but the game has no item of it", contentType)
				}
				id = data.ContentsByContentType[contentType][0].ContentId
			}
			message := webuiAnswer(player, "add_present", "add_present", map[string]string{"content_type": fmt.Sprint(contentType), "content_id": fmt.Sprint(id), "content_amount": ""})
			expected := fmt.Sprintf("Added item (%d %d) 1 times to present box. It will expire in 1 hour, so be sure to collect it.", contentType, id)
			if language == "ja" {
				expected = fmt.Sprintf("アイテム（%d %d）を1個プレゼントボックスに送りました。1時間以内にお受け取りください。", contentType, id)
			}
			if message != expected {
				t.Fatalf("type %d, id %d: %s", contentType, id, message)
			}
			if !data.ContentType[contentType].IsUnique || contentType == enum.ContentTypeEmblem {
				boxed++
			}
		}
		received := receiveAllPresents(player)
		if got := len(received.ReceivedPresentItems.Slice) + len(received.LimitExceededItems.Slice); got != boxed {
			t.Fatalf("%s: %d of %d presents were received", language, got, boxed)
		}
	}
}

// Installed content can exist for the Japanese client only.
func TestAddPresentUsesTheGameDataOfTheClient(t *testing.T) {
	server := gametest.NewServer(t)
	const cardId = 123456789
	data := gamedata.GamedataByLocale["ja"]
	card := *data.CardByMemberId[enum.MemberMasterIdRina][0]
	card.Id = cardId
	data.Card[cardId] = &card
	t.Cleanup(func() { delete(data.Card, cardId) })

	japanese, english := server.NewPlayer(1001, "ja"), server.NewPlayer(1002, "en")
	server.Exec("DELETE FROM u_present_item")
	values := map[string]string{"content_type": fmt.Sprint(enum.ContentTypeCard), "content_id": fmt.Sprint(cardId), "content_amount": "1"}
	if message := webuiAnswer(japanese, "add_present", "add_present", values); !strings.Contains(message, fmt.Sprintf("アイテム（%d %d）を1個", enum.ContentTypeCard, cardId)) {
		t.Fatal(message)
	}
	receiveAllPresents(japanese)
	if server.Count("u_card", "user_id = 1001 AND card_master_id = ?", cardId) != 1 {
		t.Fatal("the card was not received")
	}
	if message := webuiAnswer(english, "add_present", "add_present", values); !strings.HasPrefix(message, "Nothing was added") {
		t.Fatal(message)
	}
}

func TestAddPresentBeforeTheFirstLoginOfTheDay(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	yesterday := time.Now().Unix() - 24*3600
	player.Update(func(session *userdata.Session) {
		session.UserStatus.LoginDays = 5
		session.UserStatus.LastLoginAt = yesterday
	})
	webuiAnswer(player, "add_present", "add_present", map[string]string{"content_type": fmt.Sprint(enum.ContentTypeSnsCoin), "content_id": "0", "content_amount": "10"})
	player.Update(func(session *userdata.Session) { session.Login() })
	if server.Count("u_status", "user_id = 1001 AND login_days = 6") != 1 {
		t.Fatal("the login of this day was not counted")
	}
}
