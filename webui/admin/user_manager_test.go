package admin_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"io"
	"net/http"
	"path/filepath"
	"regexp"
	"strings"
	"testing"
	"time"
)

func adminPage(t *testing.T, server *gametest.Server, path string) string {
	t.Helper()
	response, err := http.Get(server.URL() + "/webui/admin/" + path)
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

func TestUnusedAccountsAreDeletedFromThePage(t *testing.T) {
	root := t.TempDir()
	t.Setenv("SUKUSTA_BACKUP_ROOT", root)
	trusted := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback = &trusted })
	server := gametest.NewServer(t)
	for _, userId := range []int32{1001, 1002, 1003, 1004} {
		server.NewPlayer(userId, "en")
	}
	if page := adminPage(t, server, "user_manager"); !strings.Contains(page, "There are no unused accounts.") || strings.Contains(page, "delete_unused_users") {
		t.Fatal("new accounts can be deleted as unused")
	}
	server.Exec("UPDATE u_status SET last_login_at = ? WHERE user_id != 1001", time.Now().AddDate(0, 0, -40).Unix())
	server.Exec("UPDATE u_status SET login_days = 5 WHERE user_id = 1004")

	page := adminPage(t, server, "user_manager?l=ko")
	match := regexp.MustCompile(`name="user_ids" value="([^"]*)"`).FindStringSubmatch(page)
	if match == nil || match[1] != "1002,1003" || !strings.Contains(page, "사용하지 않는 계정: 2개") {
		t.Fatalf("unexpected list %q", match)
	}
	if server.Count("u_status", "true") != 4 {
		t.Fatal("showing the page deleted an account")
	}
	// one of them is used before the button is pressed
	server.Exec("UPDATE u_status SET name = 'Honoka' WHERE user_id = 1003")
	answer := adminForm(t, server, "delete_unused_users", map[string]string{"user_ids": match[1]})
	backups, _ := filepath.Glob(filepath.Join(root, "deleted_users", "*.db"))
	if len(backups) != 1 || !strings.Contains(answer, "Deleted accounts: 1.") || !strings.Contains(answer, "already gone: 1.") || !strings.Contains(answer, backups[0]) {
		t.Fatalf("unexpected answer %q with the copies %v", answer, backups)
	}
	if server.Count("u_status", "user_id = 1002") != 0 || server.Count("u_status", "true") != 3 || server.Count("u_authentication", "true") != 3 {
		t.Fatal("the wrong accounts were deleted")
	}
	if answer = adminForm(t, server, "delete_unused_users", map[string]string{"user_ids": match[1]}); !strings.Contains(answer, "Nothing was deleted") {
		t.Fatalf("unexpected second answer %q", answer)
	}
	if answer = adminForm(t, server, "delete_unused_users", nil); !strings.Contains(answer, "Choose an account") {
		t.Fatalf("unexpected answer without accounts %q", answer)
	}
	if server.Count("u_status", "true") != 3 {
		t.Fatal("another account was deleted")
	}
}
