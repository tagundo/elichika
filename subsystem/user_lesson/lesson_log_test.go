package user_lesson

import (
	"elichika/client/request"
	"elichika/log"
	"elichika/userdata"

	"bytes"
	"io"
	"strings"
	"testing"
)

// Players share the log when something goes wrong, so it says nothing about whose lesson it was.
func TestLessonLogHasNoAccountNumber(t *testing.T) {
	output := &bytes.Buffer{}
	log.SetOutput(output)
	defer log.SetOutput(io.Discard)

	var session *userdata.Session
	executeLessonFixture(t, 0, 0, 1, 5, nil, false, firstSkillPool,
		func(s *userdata.Session, _ *request.ExecuteLessonRequest) { session = s })
	if _, err := session.Db.Exec(`UPDATE u_lesson SET drop_skill_list='[]' WHERE user_id=1`); err != nil {
		t.Fatal(err)
	}
	session.Gamedata.Lesson.FirstSkillLegacyDrop = singleLessonDrop(101)
	ResultLesson(session)

	if text := output.String(); strings.Count(text, "first lesson skill guide compatibility") != 2 || strings.Contains(text, "user=") {
		t.Fatalf("unexpected log:\n%s", text)
	}
}
