package admin_test

import (
	"elichika/config"
	"elichika/tests/gametest"

	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"mime/multipart"
	"net"
	"net/http"
	"os"
	"reflect"
	"strings"
	"testing"
)

// adminForm sends a form of the admin WebUI and returns the message that is shown.
// The page stays open for a response, but an error logs the admin out.
func adminForm(t *testing.T, server *gametest.Server, path string, values map[string]string) string {
	t.Helper()
	body := &bytes.Buffer{}
	form := multipart.NewWriter(body)
	for name, value := range values {
		form.WriteField(name, value)
	}
	form.Close()
	response, err := http.Post(server.URL()+"/webui/admin/"+path, form.FormDataContentType(), body)
	if err != nil {
		t.Fatal(err)
	}
	defer response.Body.Close()
	contents, err := io.ReadAll(response.Body)
	if err != nil {
		t.Fatal(err)
	}
	result := struct{ Response, Error *string }{}
	if response.StatusCode != http.StatusOK {
		t.Fatalf("%s returned HTTP %d", path, response.StatusCode)
	}
	if err = json.Unmarshal(contents, &result); err != nil || result.Response == nil {
		t.Fatalf("%s answered %s", path, contents)
	}
	return *result.Response
}

// currentSettings returns the fields the config page sends when nothing is changed.
func currentSettings() map[string]string {
	values := map[string]string{}
	conf := reflect.ValueOf(*config.Conf)
	for i := 0; i < conf.NumField(); i++ {
		field := conf.Type().Field(i)
		value := conf.Field(i).Elem()
		if value.Kind() == reflect.Bool {
			if value.Bool() {
				values[field.Name] = "on"
			}
		} else if field.Tag.Get("of_type") == "time" {
			values[field.Name] = fmt.Sprintf("%02d:%02d:%02d", value.Int()/3600, value.Int()%3600/60, value.Int()%60)
		} else {
			values[field.Name] = fmt.Sprint(value.Interface())
		}
	}
	return values
}

func TestConfigThatWouldStopTheServerIsNotSaved(t *testing.T) {
	server := gametest.NewServer(t)
	before, err := os.ReadFile(config.DataPath("config.json"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.WriteFile(config.DataPath("config.json"), before, 0600) })
	trust, address, timeZone := true, "192.0.2.1:8080", "Asia/Tokyo"
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) {
		conf.LocalTrustLoopback, conf.ServerAddress, conf.TimeZone = &trust, &address, &timeZone
	})

	// a port of another program
	used, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	defer used.Close()

	for _, change := range []struct{ field, value, problem string }{
		{"TimeZone", "KST", "timezone"},
		{"TimeZone", "Asia/Soul", "timezone"},
		{"ServerAddress", "", "address"},
		{"ServerAddress", "8080", "address"},
		{"ServerAddress", "http://127.0.0.1:8080", "address"},
		{"ServerAddress", "127.0.0.1:", "address"},
		{"ServerAddress", "127.0.0.1:80800", "address"},
		{"ServerAddress", "my server:8080", "address"},
		{"ServerAddress", used.Addr().String(), "address"},
	} {
		values := currentSettings()
		values[change.field] = change.value
		message := adminForm(t, server, "edit_config", values)
		if !strings.HasPrefix(message, "Nothing was saved") || !strings.Contains(message, change.problem) {
			t.Fatalf("%s %q: unclear answer %q", change.field, change.value, message)
		}
		if *config.Conf.TimeZone != timeZone || *config.Conf.ServerAddress != address {
			t.Fatalf("%s %q is used", change.field, change.value)
		}
		if after, err := os.ReadFile(config.DataPath("config.json")); err != nil || !bytes.Equal(before, after) {
			t.Fatalf("%s %q was saved", change.field, change.value)
		}
	}

	unused, err := net.Listen("tcp", ":0")
	if err != nil {
		t.Fatal(err)
	}
	_, unusedPort, _ := net.SplitHostPort(unused.Addr().String())
	unused.Close()
	_, serverPort, _ := net.SplitHostPort(server.Address())
	// An address that is not changed can belong to a network that is off at the moment.
	for _, change := range []struct{ field, value string }{
		{"TimeZone", "Asia/Seoul"},
		{"TimeZone", ""},
		{"ServerAddress", "0.0.0.0:" + unusedPort},
		{"ServerAddress", ":" + unusedPort},
		{"ServerAddress", server.Address()}, // in use by this server
		{"ServerAddress", "0.0.0.0:" + serverPort},
	} {
		values := currentSettings()
		values[change.field] = change.value
		if message := adminForm(t, server, "edit_config", values); !strings.HasPrefix(message, "Config updated") {
			t.Fatalf("%s %q: %s", change.field, change.value, message)
		}
		saved := config.Load(config.DataPath("config.json"))
		if got := reflect.ValueOf(*saved).FieldByName(change.field).Elem().String(); got != change.value {
			t.Fatalf("saved %q as %s, want %q", got, change.field, change.value)
		}
	}
}

// A cleared field is not a crash: that would log the admin out and lose the other changes.
// A time without seconds is what some browsers send when the seconds are 0.
func TestAClearedOrShortTimeOrNumberInTheSettings(t *testing.T) {
	server := gametest.NewServer(t)
	before, err := os.ReadFile(config.DataPath("config.json"))
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.WriteFile(config.DataPath("config.json"), before, 0600) })
	trust, second := true, int32(4*3600)
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.LocalTrustLoopback, conf.LoginBonusSecond = &trust, &second })

	for _, change := range []struct{ field, value string }{
		{"LoginBonusSecond", ""},
		{"LoginBonusSecond", "05"},
		{"DefaultContentAmount", ""},
		{"TapBondGain", "99999999999"},
	} {
		for language, answer := range map[string]string{"en": "Nothing was saved", "ko": "저장하지 않았습니다", "ja": "保存していません"} {
			values := currentSettings()
			values[change.field] = change.value
			if message := adminForm(t, server, "edit_config?l="+language, values); !strings.HasPrefix(message, answer) {
				t.Errorf("%s %q: unclear answer %q", change.field, change.value, message)
			}
		}
		if after, err := os.ReadFile(config.DataPath("config.json")); err != nil || !bytes.Equal(before, after) {
			t.Fatalf("%s %q was saved", change.field, change.value)
		}
	}

	for value, seconds := range map[string]int32{"05:30": 5*3600 + 30*60, "05:30:15": 5*3600 + 30*60 + 15} {
		values := currentSettings()
		values["LoginBonusSecond"] = value
		if message := adminForm(t, server, "edit_config", values); !strings.HasPrefix(message, "Config updated") {
			t.Fatal(message)
		}
		if saved := config.Load(config.DataPath("config.json")); *saved.LoginBonusSecond != seconds {
			t.Errorf("%s was saved as %d", value, *saved.LoginBonusSecond)
		}
	}
}

func TestDisableLoginBonusSetting(t *testing.T) {
	server := gametest.NewServer(t)
	path := config.DataPath("config.json")
	before, err := os.ReadFile(path)
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.WriteFile(path, before, 0600) })
	trust := true
	gametest.UseConfig(t, func(c *config.RuntimeConfig) { c.LocalTrustLoopback = &trust })
	for _, off := range []bool{true, false} {
		fields := currentSettings()
		if off {
			fields["DisableLoginBonus"] = "on"
		} else {
			delete(fields, "DisableLoginBonus")
		}
		if msg := adminForm(t, server, "edit_config", fields); !strings.HasPrefix(msg, "Config updated") {
			t.Fatal(msg)
		}
		if *config.Conf.DisableLoginBonus != off || *config.Load(path).DisableLoginBonus != off {
			t.Fatal("login bonus checkbox did not round trip")
		}
	}
}
