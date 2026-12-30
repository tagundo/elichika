package user_custom_background_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/generic"
	"elichika/locale"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
)

func TestObtainedBackgroundIsShownAtOnce(t *testing.T) {
	const backgroundId = int32(100100200)
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	backgrounds := locale.Locales["en"].Gamedata.CustomBackground
	if owned := server.Count("u_custom_background", "user_id = 1001"); owned != len(backgrounds) {
		t.Fatalf("a new account owns %d of %d backgrounds", owned, len(backgrounds))
	}
	if backgrounds[backgroundId] == nil {
		t.Fatal("unknown background")
	}
	server.Exec("DELETE FROM u_custom_background WHERE user_id = 1001 AND custom_background_master_id = ?", backgroundId)

	receive := func(presentIds ...int32) *client.UserModel {
		t.Helper()
		player.Update(func(session *userdata.Session) {
			for _, id := range presentIds {
				userdata.GenericDatabaseInsert(session, "u_present_item", client.PresentItem{
					Id:      id,
					Content: client.Content{ContentType: enum.ContentTypeCustomBackground, ContentId: backgroundId, ContentAmount: 1},
				})
			}
		})
		resp := response.ReceivePresentResponse{}
		player.Call("/present/receive", request.ReceivePresentRequest{Ids: generic.List[int32]{Slice: presentIds}}, &resp)
		if server.Count("u_custom_background", "user_id = 1001 AND custom_background_master_id = ?", backgroundId) != 1 {
			t.Fatal("the background must be stored once")
		}
		return resp.UserModelDiff
	}
	background, exist := receive(1, 2).UserCustomBackgroundById.Get(backgroundId)
	if !exist || background.CustomBackgroundMasterId != backgroundId || !background.IsNew {
		t.Fatal("the response does not have the new background: ", background)
	}
	if receive(3).UserCustomBackgroundById.Size() != 0 {
		t.Fatal("the response has a background that is not new")
	}
}
