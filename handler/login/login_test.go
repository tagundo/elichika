package login_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/config"
	"elichika/generic"
	"elichika/tests/gametest"

	"crypto/rand"
	"crypto/rsa"
	"crypto/sha1"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"os"
	"testing"
)

const liveDifficultyId = int32(10001101)

func loginMask(t *testing.T) string {
	t.Helper()
	contents, err := os.ReadFile(config.LoginPrivateKeyPath())
	if err != nil {
		t.Fatal(err)
	}
	block, _ := pem.Decode(contents)
	key, err := x509.ParsePKCS8PrivateKey(block.Bytes)
	if err != nil {
		t.Fatal(err)
	}
	mask, err := rsa.EncryptOAEP(sha1.New(), rand.Reader, &key.(*rsa.PrivateKey).PublicKey, make([]byte, 32), nil)
	if err != nil {
		t.Fatal(err)
	}
	return base64.StdEncoding.EncodeToString(mask)
}

// login returns the unfinished live that the client offers to continue.
func login(t *testing.T, player *gametest.Player) generic.Nullable[client.LiveResume] {
	t.Helper()
	// a login is signed with the other key of the account, and it makes a new session key
	player.Exec("UPDATE u_authentication SET session_key = authorization_key WHERE user_id = ?", player.UserId)
	result := struct {
		LiveResume generic.Nullable[client.LiveResume] `json:"live_resume"`
	}{}
	player.Call("/login/login", request.LoginRequest{
		UserId: player.UserId, AuthCount: player.Authentication().AuthorizationCount + 1, Mask: loginMask(t),
	}, &result)
	return result.LiveResume
}

func TestLoginAfterTheSongOfAnUnfinishedLiveWasRemoved(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	start := func() {
		player.Call("/live/start", request.StartLiveRequest{LiveDifficultyId: liveDifficultyId, DeckId: 1, LpMagnification: 1}, nil)
	}
	start()
	if resume := login(t, player); resume.Value.LiveDifficultyId != liveDifficultyId {
		t.Fatal("the unfinished live must be offered: ", resume)
	}

	const removed = 99999901
	player.Exec("UPDATE u_start_live_request SET live_difficulty_id = ? WHERE user_id = ?", removed, player.UserId)
	player.Exec("UPDATE u_status SET last_live_difficulty_id = ? WHERE user_id = ?", removed, player.UserId)
	if resume := login(t, player); resume.HasValue {
		t.Fatal("a live without a song was offered: ", resume)
	}
	// the other region can still have the song, so the live stays until the next one replaces it
	if player.Count("u_live", "user_id = ?", player.UserId) != 1 || player.Count("u_start_live_request", "user_id = ?", player.UserId) != 1 {
		t.Fatal("the live of the other region was dropped")
	}

	start()
	if resume := login(t, player); resume.Value.LiveDifficultyId != liveDifficultyId {
		t.Fatal("the next live must work normally: ", resume)
	}
}
