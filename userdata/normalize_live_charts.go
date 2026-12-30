package userdata

import (
	"elichika/client"
	"elichika/generic"
)

// DefaultLastLiveDifficultyId is the chart music select opens with for a new account.
const DefaultLastLiveDifficultyId int32 = 10001101

// NormalizeLiveCharts takes charts this region does not have out of what the client opens by itself: the
// last chart, the best ones and the profile showcase. The account is the same for GL and JP, but an added
// song can be in one region only, or be removed again. Call only after Login: it saves the status, while
// the showcase changes in the response alone. Scores and formations stay as records.
func (session *Session) NormalizeLiveCharts() {
	if session == nil || session.UserStatus == nil || session.Gamedata == nil ||
		session.SessionType != SessionTypeLogin || session.Finalized || session.IsBasic {
		return
	}
	missing := func(id int32) bool { return session.Gamedata.LiveDifficulty[id] == nil }
	status := session.UserStatus
	if missing(status.LastLiveDifficultyId) {
		status.LastLiveDifficultyId = DefaultLastLiveDifficultyId
	}
	for _, best := range []*generic.Nullable[int32]{
		&status.MaxScoreLiveDifficultyMasterId, &status.MaxComboLiveDifficultyMasterId} {
		if best.HasValue && missing(best.Value) {
			*best = generic.Nullable[int32]{}
		}
	}
	for _, id := range session.UserModel.UserSetProfileById.OrderedKey {
		if profile, exists := session.UserModel.UserSetProfileById.Get(id); exists && profile != nil {
			*profile = session.ProfileCharts(*profile)
		}
	}
}

// ProfileCharts is a profile showcase without the charts this region does not have.
func (session *Session) ProfileCharts(profile client.UserSetProfile) client.UserSetProfile {
	for _, id := range []*int32{&profile.VoltageLiveDifficultyId, &profile.CommboLiveDifficultyId} {
		if session.Gamedata.LiveDifficulty[*id] == nil {
			*id = 0
		}
	}
	return profile
}
