package live_deck_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/subsystem/user_live_deck"
	"elichika/tests/gametest"
	"elichika/userdata"
	"testing"
)

// Exercise the request, response and a fresh read separately. The client may
// display its cached name even if a write reached the server successfully.
func TestLiveDeckNameSurvivesAnotherSession(t *testing.T) {
	server := gametest.NewServer(t)
	for _, tc := range []struct {
		id             int32
		language, name string
	}{
		{1001, "ko", "봄바람"},
		{1002, "ja", "春風"},
	} {
		t.Run(tc.language, func(t *testing.T) {
			player := server.NewPlayer(tc.id, tc.language)
			for _, deck := range []int32{1, 10001} {
				for _, name := range []string{tc.name, tc.name + "2"} {
					var answer response.UserModelResponse
					player.Call("/liveDeck/changeDeckNameLiveDeck", request.ChangeNameLiveDeckRequest{
						DeckId: deck, DeckName: name,
					}, &answer)
					if answer.UserModel == nil {
						t.Fatal("missing user model")
					}
					got, ok := answer.UserModel.UserLiveDeckById.Get(deck)
					if !ok || got == nil || got.Name.DotUnderText != name {
						t.Errorf("deck %d missing expected name in response", deck)
					}
					if server.Count("u_live_deck", "user_id = ? AND user_live_deck_id = ? AND name = ?", tc.id, deck, name) != 1 {
						t.Errorf("deck %d missing expected name in database", deck)
					}
					player.Update(func(session *userdata.Session) {
						if user_live_deck.GetUserLiveDeck(session, deck).Name.DotUnderText != name {
							t.Errorf("deck %d missing expected name in new session", deck)
						}
					})
				}
			}
		})
	}
}
