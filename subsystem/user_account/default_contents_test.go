package user_account_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/config"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_event/marathon"
	"elichika/tests/gametest"
	"elichika/userdata"

	"crypto/rand"
	"crypto/rsa"
	"crypto/sha1"
	"crypto/x509"
	"encoding/base64"
	"encoding/pem"
	"os"
	"testing"

	"xorm.io/xorm"
)

func useDefaultAmount(t *testing.T, amount int32) {
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.DefaultContentAmount = &amount })
}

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

func login(t *testing.T, player *gametest.Player) client.UserModel {
	t.Helper()
	// a login is signed with the other key of the account, and it makes a new session key
	player.Exec("UPDATE u_authentication SET session_key = authorization_key WHERE user_id = ?", player.UserId)
	result := struct {
		UserModel client.UserModel `json:"user_model"`
	}{}
	player.Call("/login/login", request.LoginRequest{
		UserId: player.UserId, AuthCount: player.Authentication().AuthorizationCount + 1, Mask: loginMask(t),
	}, &result)
	return result.UserModel
}

func TestNewAccountShowsTheDefaultAmountOfEveryItem(t *testing.T) {
	useDefaultAmount(t, 12345)
	server := gametest.NewServer(t)
	for userId, language := range map[int32]string{1001: "en", 1002: "ja"} {
		player := server.NewPlayer(userId, language)
		// the bundled account has 636 items, a few gacha points of them are not in the Japanese data
		rows := server.Count("u_content", "user_id = ?", userId)
		if rows > 636 || rows < 630 || (language == "en" && rows != 636) {
			t.Errorf("%s: %d items were stored", language, rows)
		}
		if other := server.Count("u_content", "user_id = ? AND content_amount != 12345", userId); other != 0 {
			t.Errorf("%s: %d items don't have the default amount", language, other)
		}
		if err := duplicates(server.Engine, userId); err != "" {
			t.Errorf("%s: %s is stored twice", language, err)
		}
		model := login(t, player)
		for name, size := range map[string]int{
			"gacha tickets":       len(model.UserGachaTicketByTicketId.Map),
			"gacha points":        len(model.UserGachaPointByPointId.Map),
			"light bulbs":         len(model.UserLessonEnhancingItemByItemId.Map),
			"training materials":  len(model.UserTrainingMaterialByItemId.Map),
			"grade up items":      len(model.UserGradeUpItemByItemId.Map),
			"LP candies":          len(model.UserRecoveryLpById.Map),
			"training tickets":    len(model.UserRecoveryApById.Map),
			"accessory items":     len(model.UserAccessoryLevelUpItemById.Map),
			"accessory rarity up": len(model.UserAccessoryRarityUpItemById.Map),
			"exchange currencies": len(model.UserExchangeEventPointById.Map),
			"skip tickets":        len(model.UserLiveSkipTicketById.Map),
			"memory keys":         len(model.UserStoryEventUnlockItemById.Map),
			"event boosters":      len(model.UserEventMarathonBoosterById.Map),
			"DLP drinks":          len(model.UserRecoveryTowerCardUsedCountItemByRecoveryTowerCardUsedCountItemMasterId.Map),
		} {
			if size == 0 {
				t.Errorf("%s: the client shows no %s", language, name)
			}
		}
		for id, macaron := range model.UserTrainingMaterialByItemId.Map {
			if macaron.Amount != 12345 {
				t.Fatalf("%s: the client shows %d of the training material %d", language, macaron.Amount, id)
			}
		}
	}
}

func duplicates(engine *xorm.Engine, userId int32) string {
	rows, err := engine.QueryString("SELECT content_type || ' ' || content_id AS item FROM u_content WHERE user_id = ? GROUP BY content_type, content_id HAVING COUNT(*) > 1", userId)
	if err != nil {
		return err.Error()
	}
	if len(rows) > 0 {
		return rows[0]["item"]
	}
	return ""
}

func TestNewAccountStoresNothingWithoutADefaultAmount(t *testing.T) {
	useDefaultAmount(t, 0)
	server := gametest.NewServer(t)
	server.NewPlayer(1001, "en")
	if rows := server.Count("u_content", "true"); rows != 0 {
		t.Fatalf("%d items were stored", rows)
	}
}

// Another default amount is for the items that the account never had, the stored ones are kept.
func TestLaterDefaultAmountKeepsTheStoredItems(t *testing.T) {
	useDefaultAmount(t, 1000)
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	useDefaultAmount(t, 0)
	const material, removed = int32(1700), int32(1800)
	player.Exec("DELETE FROM u_content WHERE content_type = ? AND content_id = ?", enum.ContentTypeGradeUpper, removed)
	player.Update(func(session *userdata.Session) {
		user_content.AddContent(session, client.Content{ContentType: enum.ContentTypeTrainingMaterial, ContentId: material, ContentAmount: 5})
		user_content.AddContent(session, client.Content{ContentType: enum.ContentTypeGradeUpper, ContentId: removed, ContentAmount: 5})
	})
	if player.Count("u_content", "content_type = ? AND content_id = ? AND content_amount = 1005", enum.ContentTypeTrainingMaterial, material) != 1 {
		t.Error("a stored item must keep its amount")
	}
	if player.Count("u_content", "content_type = ? AND content_id = ? AND content_amount = 5", enum.ContentTypeGradeUpper, removed) != 1 {
		t.Error("an item that isn't stored must start from the current setting")
	}
}

func TestEventStartRemovesTheBoostersOfANewAccount(t *testing.T) {
	gametest.UseResourceConfig(t, "comfortable") // they are kept in the free setting
	server := gametest.NewServer(t)
	server.NewPlayer(1001, "en")
	for eventId, event := range gamedata.Instance.EventMarathon {
		boosters := func() int {
			return server.Count("u_content", "content_type = ? AND content_id = ?", enum.ContentTypeEventMarathonBooster, event.BoosterItemId)
		}
		before, all := boosters(), server.Count("u_content", "true")
		db := server.Engine.NewSession()
		if err := db.Begin(); err != nil {
			t.Fatal(err)
		}
		marathon.StartEventMarathon(db, eventId)
		if err := db.Commit(); err != nil {
			t.Fatal(err)
		}
		db.Close()
		if before != 1 || boosters() != 0 || server.Count("u_content", "true") != all-1 {
			t.Fatalf("event %d: %d boosters before and %d after its start, %d of %d items are left", eventId, before, boosters(), server.Count("u_content", "true"), all)
		}
		break
	}
}
