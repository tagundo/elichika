package user_login_bonus_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/client/response"
	"elichika/config"
	"elichika/enum"
	"elichika/generic"
	"elichika/subsystem/user_login_bonus"
	"elichika/tests/gametest"
	"elichika/userdata"

	"testing"
	"time"
)

func useDeviceTimeZone(t *testing.T) {
	timeZone := ""
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.TimeZone = &timeZone })
}

func TestLoginBonusIsGivenWithoutATimeZone(t *testing.T) {
	useDeviceTimeZone(t)
	for _, language := range []string{"en", "ko", "zh", "ja"} {
		t.Run(language, func(t *testing.T) {
			player := gametest.NewServer(t).NewPlayer(1001, language)
			open := func() client.BootstrapLoginBonus {
				t.Helper()
				req := request.FetchBootstrapRequest{}
				req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeLoginBonus)
				resp := response.FetchBootstrapResponse{}
				player.Call("/bootstrap/fetchBootstrap", req, &resp)
				return resp.FetchBootstrapLoginBonusResponse.Value
			}
			presents := func() int {
				return player.Count("u_present_item", "user_id = ? AND present_route_type = ?", player.UserId, enum.PresentRouteTypeLoginBonus)
			}
			bonus := open()
			// the one for new players and the daily one
			if bonus.LoginBonuses.Size() != 2 || presents() < 2 {
				t.Fatalf("%d login bonuses with %d presents", bonus.LoginBonuses.Size(), presents())
			}
			now := time.Now().Unix()
			if bonus.NextLoginBonsReceiveAt <= now || bonus.NextLoginBonsReceiveAt > now+25*60*60 {
				t.Errorf("the next login bonus is at %d, now is %d", bonus.NextLoginBonsReceiveAt, now)
			}
			received := presents()
			if bonus = open(); bonus.LoginBonuses.Size() != 0 || presents() != received {
				t.Errorf("the login bonus was given twice: %d presents, then %d", received, presents())
			}
		})
	}
}

// An update moves the start of the day once, from midnight in UTC to midnight on the device.
func TestLoginBonusWhenTheDayStartsAtAnotherTime(t *testing.T) {
	useDeviceTimeZone(t)
	for _, name := range []string{"Asia/Seoul", "America/Los_Angeles", "Pacific/Kiritimati", "UTC"} {
		t.Run(name, func(t *testing.T) {
			zone, err := time.LoadLocation(name)
			if err != nil {
				t.Fatal(err)
			}
			for update := 24; update < 48; update += 5 {
				player := gametest.NewServer(t).NewPlayer(1001, "en")
				given := []int{}
				player.Update(func(session *userdata.Session) {
					session.UserStatus.MemberGuildMemberMasterId = generic.Nullable[int32]{}
					for hour := 0; hour < 96; hour++ {
						session.Time = time.Date(2026, 12, 20, hour, 30, 0, 0, time.UTC)
						if hour >= update {
							session.Time = session.Time.In(zone)
						}
						bonus := user_login_bonus.GetBootstrapLoginBonus(session)
						if bonus.LoginBonuses.Size() > 0 {
							given = append(given, hour)
						}
					}
				})
				for i := 1; i < len(given); i++ {
					if given[i]-given[i-1] > 24 {
						t.Errorf("update after %d hours: no login bonus between the hours %d and %d", update, given[i-1], given[i])
					}
				}
				if len(given) < 4 || len(given) > 6 || given[len(given)-1] < 72 {
					t.Errorf("update after %d hours: login bonuses at %v", update, given)
				}
			}
		})
	}
}

func TestDisableLoginBonusAndResume(t *testing.T) {
	off := true
	gametest.UseConfig(t, func(c *config.RuntimeConfig) { c.DisableLoginBonus = &off })
	player := gametest.NewServer(t).NewPlayer(1001, "ko")
	open := func() client.BootstrapLoginBonus {
		req := request.FetchBootstrapRequest{}
		req.BootstrapFetchTypes.Append(enum.BootstrapFetchTypeLoginBonus)
		resp := response.FetchBootstrapResponse{}
		player.Call("/bootstrap/fetchBootstrap", req, &resp)
		return resp.FetchBootstrapLoginBonusResponse.Value
	}
	counts := func() [2]int64 {
		return [2]int64{int64(player.Count("u_login_bonus", "user_id = ?", player.UserId)),
			int64(player.Count("u_present_item", "user_id = ? AND present_route_type = ?", player.UserId, enum.PresentRouteTypeLoginBonus))}
	}
	before := counts()
	for i := 0; i < 2; i++ {
		if b := open(); b.LoginBonuses.Size() != 0 || b.NextLoginBonsReceiveAt <= time.Now().Unix() || counts() != before {
			t.Fatal("disabled bonuses must not return animations, grant items or advance history")
		}
	}
	off = false
	if b := open(); b.LoginBonuses.Size() != 2 || counts()[1] <= before[1] {
		t.Fatal("normal login rewards did not resume")
	}
	received := counts()
	for _, off = range []bool{true, false} {
		if b := open(); b.LoginBonuses.Size() != 0 || counts() != received {
			t.Fatal("toggle lost or duplicated an existing grant")
		}
	}
}
