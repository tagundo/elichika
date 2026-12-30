package user_test

import (
	"elichika/tests/gametest"

	"bytes"
	"encoding/base64"
	"fmt"
	"io"
	"mime/multipart"
	"net/http"
	"net/textproto"
	"strings"
	"testing"
)

// "Import account" pressed before a file was chosen: the server answers with a hint,
// not with an error (which would log the user out) or a crash.
func TestImportWithoutAFileAsksForAFileAndChangesNothing(t *testing.T) {
	server := gametest.NewServer(t)
	player := server.NewPlayer(1001, "en")
	cards := server.Count("u_card", "user_id = 1001")
	for name, emptyFilePart := range map[string]bool{"no file field": false, "file field as a browser sends it empty": true} {
		t.Run(name, func(t *testing.T) {
			for language, hint := range map[string]string{"": "Choose a .db or .json file first", "?l=ko": "먼저 .db 또는 .json 파일을 고르세요", "?l=ja": "先に .db か .json のファイルを選んでください"} {
				body := &bytes.Buffer{}
				form := multipart.NewWriter(body)
				form.WriteField("user_id", fmt.Sprint(player.UserId))
				form.WriteField("user_session_key", base64.StdEncoding.EncodeToString(player.Authentication().SessionKey))
				if emptyFilePart {
					header := textproto.MIMEHeader{}
					header.Set("Content-Disposition", `form-data; name="file"; filename=""`)
					header.Set("Content-Type", "application/octet-stream")
					if _, err := form.CreatePart(header); err != nil {
						t.Fatal(err)
					}
				}
				form.Close()
				answer, err := http.Post(player.URL()+"/webui/user/transfer"+language, form.FormDataContentType(), body)
				if err != nil {
					t.Fatal(err)
				}
				contents, err := io.ReadAll(answer.Body)
				answer.Body.Close()
				if err != nil {
					t.Fatal(err)
				}
				response, failure := importResult(t, answer.StatusCode, contents)
				if failure != "" || !strings.Contains(response, hint) {
					t.Errorf("%q: answer %q, error %q", language, response, failure)
				}
			}
			if got := server.Count("u_card", "user_id = 1001"); got != cards {
				t.Fatalf("%d of %d cards are left", got, cards)
			}
		})
	}
	player.Call("/live/fetchLiveMusicSelect", nil, nil)
}
