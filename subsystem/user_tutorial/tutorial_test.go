package user_tutorial_test

import (
	"elichika/client"
	"elichika/client/request"
	"elichika/config"
	"elichika/enum"
	"elichika/generic"
	"elichika/tests/gametest"

	"testing"
)

const favoriteMemberId = int32(1)

// the card that the player gets with the favorite member
const recommendCardId = 100002001 + favoriteMemberId*10000

func newTutorialPlayer(t *testing.T) *gametest.Player {
	t.Helper()
	enabled := true
	gametest.UseConfig(t, func(conf *config.RuntimeConfig) { conf.Tutorial = &enabled })
	return gametest.NewServer(t).NewPlayer(1001, "en")
}

func status(player *gametest.Player) client.UserStatus {
	player.T.Helper()
	status := client.UserStatus{}
	if _, err := player.Engine.Table("u_status").Where("user_id = ?", player.UserId).Get(&status); err != nil {
		player.T.Fatal(err)
	}
	return status
}

func expectPhase(player *gametest.Player, phase int32) {
	player.T.Helper()
	if stored := status(player).TutorialPhase; stored != phase {
		player.T.Fatalf("tutorial phase %d, expected %d", stored, phase)
	}
}

// formation is the first deck with the recommended card as center
func formation() (generic.Dictionary[int32, generic.Nullable[int32]], generic.Dictionary[int32, client.LiveSquad]) {
	cards := []int32{recommendCardId}
	for memberId := int32(2); memberId <= 9; memberId++ {
		cards = append(cards, 100001001+memberId*10000)
	}
	cardWithSuit := generic.Dictionary[int32, generic.Nullable[int32]]{}
	for _, card := range cards {
		cardWithSuit.Set(card, generic.Nullable[int32]{})
	}
	squads := generic.Dictionary[int32, client.LiveSquad]{}
	for i := int32(0); i < 3; i++ {
		squad := client.LiveSquad{}
		squad.CardMasterIds.Slice = cards[i*3 : i*3+3]
		squad.UserAccessoryIds.Slice = make([]generic.Nullable[int64], 3)
		squads.Set(101+i, squad)
	}
	return cardWithSuit, squads
}

// tutorialSteps are the requests between the favorite member and the last phase
func tutorialSteps() []func(*gametest.Player) {
	cardWithSuit, squads := formation()
	cells := generic.List[int32]{}
	for cell := int32(1); cell <= 17; cell++ {
		cells.Append(cell)
	}
	call := func(path string, body any) func(*gametest.Player) {
		return func(player *gametest.Player) {
			player.T.Helper()
			player.Call(path, body, nil)
		}
	}
	return []func(*gametest.Player){
		call("/navi/tapLovePoint", request.TapLovePointRequest{MemberMasterId: favoriteMemberId}),
		call("/trainingTree/levelUpCard", request.LevelUpCardRequest{CardMasterId: recommendCardId, AdditionalLevel: 1}),
		call("/trainingTree/activateTrainingTreeCell", request.ActivateTrainingTreeCellRequest{CardMasterId: recommendCardId, CellMasterIds: cells}),
		call("/liveDeck/saveDeckAll", request.SaveLiveDeckAllRequest{DeckId: 1, CardWithSuit: cardWithSuit, SquadDict: squads}),
		call("/liveDeck/saveSuit", request.SaveLiveDeckMemberSuitRequest{DeckId: 1, CardIndex: 1, SuitMasterId: recommendCardId, ViewStatus: enum.MemberViewStatusDefault}),
	}
}

func playToFavoriteMember(player *gametest.Player) {
	player.T.Helper()
	expectPhase(player, enum.TutorialPhaseNameInput)
	player.Call("/userProfile/setProfileBirthday", request.SetUserProfileBirthDayRequest{Month: 1, Day: 1}, nil)
	player.Call("/tutorial/corePlayableEnd", nil, nil)
	player.Call("/tutorial/timingAdjusterEnd", nil, nil)
	player.Call("/communicationMember/setFavoriteMember", request.SetFavoriteMemberRequest{MemberMasterId: favoriteMemberId}, nil)
	expectPhase(player, enum.TutorialPhaseLovePointUp)
}

func expectFinished(player *gametest.Player) {
	player.T.Helper()
	expectPhase(player, enum.TutorialPhaseTutorialEnd)
	if status(player).TutorialEndAt == 0 {
		player.T.Fatal("the end of the tutorial has no time")
	}
	for _, book := range []int32{1001, 1002, 1003, 1004} {
		if player.Count("u_reference_book", "user_id = ? AND reference_book_id = ?", player.UserId, book) != 1 {
			player.T.Fatalf("the tutorial did not leave reference book %d", book)
		}
	}
}

func TestNewAccountCanFinishTheTutorial(t *testing.T) {
	player := newTutorialPlayer(t)
	playToFavoriteMember(player)
	for _, step := range tutorialSteps() {
		step(player)
	}
	expectPhase(player, enum.TutorialPhaseGacha)
	// the tutorial scouting result does not matter here
	player.Exec("UPDATE u_status SET tutorial_phase = ? WHERE user_id = ?", enum.TutorialPhaseFinal, player.UserId)
	player.Call("/tutorial/phaseEnd", nil, nil)
	expectFinished(player)
}

func TestNewAccountCanSkipTheTutorial(t *testing.T) {
	// skipping is possible at every step after the favorite member was chosen
	for played := 0; played <= len(tutorialSteps()); played++ {
		player := newTutorialPlayer(t)
		playToFavoriteMember(player)
		for _, step := range tutorialSteps()[:played] {
			step(player)
		}
		cardWithSuit, squads := formation()
		player.Call("/tutorial/tutorialSkip", request.SkipTutorialRequest{CardWithSuitDict: cardWithSuit, SquadDict: squads}, nil)
		expectFinished(player)
	}
}

func TestReferenceBookCanBeSavedAgain(t *testing.T) {
	player := gametest.NewServer(t).NewPlayer(1001, "en")
	for _, book := range []int32{1001, 9999, 9999} {
		player.Call("/referenceBook/saveReferenceBook", request.SaveReferenceBookRequest{ReferenceBookId: book}, nil)
		if player.Count("u_reference_book", "user_id = ? AND reference_book_id = ?", player.UserId, book) != 1 {
			t.Fatalf("reference book %d is not stored once", book)
		}
	}
}
