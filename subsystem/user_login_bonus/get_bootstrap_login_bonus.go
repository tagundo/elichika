package user_login_bonus

import (
	"elichika/client"
	"elichika/config"
	"elichika/enum"
	"elichika/userdata"
)

func GetBootstrapLoginBonus(session *userdata.Session) client.BootstrapLoginBonus {
	res := client.BootstrapLoginBonus{
		NextLoginBonsReceiveAt: nextLoginBonusTime(session.Time).Unix(),
	}

	// Leave the next reset visible to the client, but never advance reward
	// history or add presents while login bonuses are disabled.
	if disabled := config.Conf.DisableLoginBonus; disabled != nil && *disabled {
		return res
	}
	if session.UserStatus.TutorialPhase == enum.TutorialPhaseTutorialEnd {
		// users in tutorial mode shouldn't get login bonus
		for _, loginBonus := range session.Gamedata.LoginBonus {
			handler[loginBonus.LoginBonusHandler](loginBonus.LoginBonusHandlerConfig, session, loginBonus, &res)
		}
	}

	return res
}
