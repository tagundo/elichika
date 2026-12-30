package userdata

// Rankings are kept in memory and built from the database when they are first used.
// They are changed right away, so they no longer match the database when:
// - the request that changed them is rolled back
// - the data of an account is deleted or replaced
// In both cases they are dropped, and the next use builds them again.
//
// They have no lock of their own, so this must be called while holding the
// (only) connection to the user database.
var rankingResets []func()

func AddRankingReset(reset func()) {
	rankingResets = append(rankingResets, reset)
}

func ResetRankings() {
	for _, reset := range rankingResets {
		reset()
	}
}

// MarkRankingChanged has to be called by everything that changes a ranking in memory.
func (session *Session) MarkRankingChanged() {
	session.rankingChanged = true
}
