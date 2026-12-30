package user_social_test

import (
	"elichika/client/request"
	"elichika/client/response"
	"elichika/enum"
	"elichika/tests/gametest"

	"encoding/json"
	"testing"
)

func TestSearchUserId(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	server.NewPlayer(1002, "en")

	found := response.UserSearchResponse{}
	player.Call("/friend/searchUserId", request.UserSearchUserIdRequest{UserId: 1002}, &found)
	if found.UserSearchList.Size() != 1 || found.UserSearchList.Slice[0].UserId != 1002 {
		t.Errorf("wrong search result: %+v", found.UserSearchList)
	}

	for _, userId := range []int32{0, 55, -1} {
		for path, body := range map[string]any{
			"/friend/searchUserId": request.UserSearchUserIdRequest{UserId: userId},
			"/friend/apply":        request.ApplyFriendRequest{UserId: userId},
		} {
			status, responseType, contents := player.Request(path, body)
			if status != 200 || responseType != 1 {
				t.Errorf("%s for user %d returned HTTP %d, response type %d", path, userId, status, responseType)
				continue
			}
			failure := response.FriendRecoverableExceptionResponse{}
			if err := json.Unmarshal(contents, &failure); err != nil {
				t.Fatal(err)
			}
			if failure.ErrorKey != enum.FriendFailureTypeSearchNotExist {
				t.Errorf("%s for user %d returned error key %d", path, userId, failure.ErrorKey)
			}
		}
	}
}
