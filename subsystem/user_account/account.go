package user_account

import (
	"elichika/client"
	"elichika/config"
	"elichika/dictionary"
	"elichika/enum"
	"elichika/gamedata"
	"elichika/generic"
	"elichika/subsystem/user_authentication"
	"elichika/subsystem/user_card"
	"elichika/subsystem/user_content"
	"elichika/subsystem/user_lesson_deck"
	"elichika/subsystem/user_live_deck"
	"elichika/subsystem/user_live_party"
	"elichika/subsystem/user_member"
	"elichika/subsystem/user_reference_book"
	"elichika/subsystem/user_suit"
	"elichika/subsystem/user_unlock_scene"
	"elichika/userdata"
	"elichika/utils"

	"fmt"
	"math/rand"
	"time"

	"github.com/gin-gonic/gin"
	"xorm.io/xorm"
)

// return the userId if it is not given
func CreateNewAccount(ctx *gin.Context, userId int32, passWord string) int32 {
	db := userdata.Engine.NewSession()
	// closing without a commit is a rollback
	defer db.Close()
	err := db.Begin()
	utils.CheckErr(err)
	userId = CreateNewAccountInTransaction(ctx, db, userId, passWord)
	err = db.Commit()
	utils.CheckErr(err)
	return userId
}

// Create the account in a transaction that belongs to the caller.
// Nothing may be committed in between: a user that has a status is an existing user for every
// later request, so an account that was cut short would never get its cards and members.
func CreateNewAccountInTransaction(ctx *gin.Context, db *xorm.Session, userId int32, passWord string) int32 {
	// TODO(now, new_account): Initialize from a table instead.
	gamedata := ctx.MustGet("gamedata").(*gamedata.Gamedata)
	dictionary := ctx.MustGet("dictionary").(*dictionary.Dictionary)
	{
		isRandomId := (userId == -1)
		if isRandomId {
			userId = int32(rand.Intn(1000000000))
		}
		tutorialPhase := enum.TutorialPhaseTutorialEnd
		tutorialEndAt := time.Now().Unix()
		if *config.Conf.Tutorial {
			tutorialPhase = enum.TutorialPhaseNameInput
			tutorialEndAt = 0
		}
		status := client.UserStatus{
			LastLoginAt:                             time.Now().Unix(),
			Rank:                                    320,
			RecommendCardMasterId:                   100011001, // Honoka
			MaxFriendNum:                            99,
			LivePointFullAt:                         time.Now().Unix(),
			LivePointBroken:                         420,
			LivePointSubscriptionRecoveryDailyCount: 1,
			LivePointSubscriptionRecoveryDailyResetAt: 1688137200,
			ActivityPointCount:                        3,
			ActivityPointResetAt:                      1688137200,
			ActivityPointPaymentRecoveryDailyCount:    10,
			ActivityPointPaymentRecoveryDailyResetAt:  1688137200,
			GameMoney:                                 1073741823,
			CardExp:                                   1073741823,
			FreeSnsCoin:                               357913941,
			AppleSnsCoin:                              357913941,
			GoogleSnsCoin:                             357913941,
			SubscriptionCoin:                          1073741823,
			LatestLiveDeckId:                          1,
			MainLessonDeckId:                          1,
			FavoriteMemberId:                          1,
			LastLiveDifficultyId:                      userdata.DefaultLastLiveDifficultyId,
			LpMagnification:                           1,
			EmblemId:                                  10500521, // new player
			TutorialPhase:                             tutorialPhase,
			TutorialEndAt:                             tutorialEndAt,
			LoginDays:                                 0,
			NaviTapRecoverAt:                          1688137200,
			LessonResumeStatus:                        1,
			// AccessoryBoxAdditional:                    400,
			TermsOfUseVersion:        2,
			BootstrapSifidCheckAt:    1692471111782,
			GdprVersion:              4,
			MemberGuildLastUpdatedAt: 1659485328,
		}
		status.Name.DotUnderText = "Newcomer"
		status.Nickname.DotUnderText = "Newcomer"
		status.Message.DotUnderText = "Hello!"
		userdata.NormalizeUserRankExp(&status, gamedata)
		// insert into the db
		wrapper := generic.UserIdWrapper[client.UserStatus]{
			UserId: userId,
			Object: &status,
		}
		_, err := db.Table("u_status").AllCols().Insert(wrapper)
		if (err != nil) && (isRandomId) { // reroll once for random userId
			userId = int32(rand.Intn(1000000000))
			wrapper.UserId = userId
			_, err = db.Table("u_status").AllCols().Insert(wrapper)
		}
		utils.CheckErr(err)
	}
	session := userdata.GetSessionWithSharedDb(ctx, userId, &userdata.Session{Db: db, Time: time.Now()})
	defer session.Close()
	{
		// an account that is created again after a reset keeps its password, unless there is a new one
		if passWord != "" || !user_authentication.HasPassWord(session) {
			user_authentication.SetPassWord(session, passWord)
		}
	}
	user_content.InsertDefaultContents(session)
	{ // members, initial cards
		members := []client.UserMember{}
		cards := []client.UserCard{}

		for _, member := range gamedata.Member {
			members = append(members, client.UserMember{
				MemberMasterId:           member.Id,
				CustomBackgroundMasterId: member.MemberInit.CustomBackgroundMId,
				SuitMasterId:             member.MemberInit.SuitMasterId,
				LovePoint:                member.MemberInit.LovePoint,
				LoveLevel:                member.MemberInit.LoveLevel,
				LovePointLimit:           member.MemberInit.LovePointLimit,
				ViewStatus:               1,
				IsNew:                    false,
			})
		}

		for _, card := range gamedata.Card {
			cards = append(cards, client.UserCard{
				CardMasterId:               card.Id,
				Level:                      1,
				Exp:                        0,
				LovePoint:                  0,
				IsFavorite:                 false,
				IsAwakening:                false,
				IsAwakeningImage:           false,
				IsAllTrainingActivated:     false,
				TrainingActivatedCellCount: 0,
				MaxFreePassiveSkill:        card.PassiveSkillSlot, // all R
				Grade:                      5,
				TrainingLife:               0,
				TrainingAttack:             0,
				TrainingDexterity:          0,
				ActiveSkillLevel:           1,
				PassiveSkillALevel:         1,
				PassiveSkillBLevel:         1,
				PassiveSkillCLevel:         1,
				AdditionalPassiveSkill1Id:  0,
				AdditionalPassiveSkill2Id:  0,
				AdditionalPassiveSkill3Id:  0,
				AdditionalPassiveSkill4Id:  0,
				AcquiredAt:                 int32(time.Now().Unix()),
				IsNew:                      false,
			})
		}
		user_member.InsertMembers(session, members)
		user_card.InsertCards(session, cards)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeAccessory, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeEvent, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeFreeLive, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeLesson, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeMemberGuild, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeReferenceBookSelect, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeShopEventExchange, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeShopItemExchange, enum.UnlockSceneStatusOpened)
		user_unlock_scene.UnlockScene(session, enum.UnlockSceneTypeStoryMember, enum.UnlockSceneStatusOpened)
		for i := 1001; i <= 1024; i++ {
			user_reference_book.InsertUserReferenceBook(session, int32(i))
		}
	}
	{ // all the costumes that can't be obtained from maxing cards
		suits := []client.UserSuit{}

		for _, suit := range gamedata.Suit {
			suits = append(suits, client.UserSuit{
				SuitMasterId: suit.Id,
				IsNew:        false,
			})
		}
		user_suit.InsertUserSuits(session, suits)
		for _, bg := range gamedata.CustomBackground {
			user_content.AddContent(session, client.Content{
				ContentType:   enum.ContentTypeCustomBackground,
				ContentId:     bg.Id,
				ContentAmount: 1,
			})
		}
		for _, emblm := range gamedata.Emblem {
			user_content.AddContent(session, client.Content{
				ContentType:   enum.ContentTypeEmblem,
				ContentId:     emblm.Id,
				ContentAmount: 1,
			})
		}
	}
	{ // show formation
		liveDecks := []client.UserLiveDeck{}
		liveParties := []client.UserLiveParty{}
		for a := 0; a <= 10000; a += 10000 { // 10000... are DLP formations
			for b := 1; b <= 20; b++ {
				i := a + b
				cid := [10]generic.Nullable[int32]{}
				// TODO(new_account): this order isn't actually correct to the official server
				// the can get the order from m_live_difficulty_override_member_mapping
				for j := 1; j <= 9; j++ {
					cid[j] = generic.NewNullable(gamedata.Member[int32(j+100*((i-1)%3))].MemberInit.SuitMasterId)
				}
				liveDeck := client.UserLiveDeck{
					UserLiveDeckId: int32(i),
					CardMasterId1:  cid[1],
					CardMasterId2:  cid[2],
					CardMasterId3:  cid[3],
					CardMasterId4:  cid[4],
					CardMasterId5:  cid[5],
					CardMasterId6:  cid[6],
					CardMasterId7:  cid[7],
					CardMasterId8:  cid[8],
					CardMasterId9:  cid[9],
					SuitMasterId1:  cid[1],
					SuitMasterId2:  cid[2],
					SuitMasterId3:  cid[3],
					SuitMasterId4:  cid[4],
					SuitMasterId5:  cid[5],
					SuitMasterId6:  cid[6],
					SuitMasterId7:  cid[7],
					SuitMasterId8:  cid[8],
					SuitMasterId9:  cid[9],
				}
				liveDeck.Name.DotUnderText = fmt.Sprintf(dictionary.Resolve("k.m_sorter_deck_live")+" %d", i)
				liveDecks = append(liveDecks, liveDeck)
				for j := 1; j <= 3; j++ {
					liveParty := client.UserLiveParty{
						PartyId:        int32(i*100 + j),
						UserLiveDeckId: int32(i),
						CardMasterId1:  cid[(j-1)*3+1],
						CardMasterId2:  cid[(j-1)*3+2],
						CardMasterId3:  cid[(j-1)*3+3],
					}
					liveParty.IconMasterId, liveParty.Name.DotUnderText = gamedata.
						GetLivePartyInfoByCardMasterIds(liveParty.CardMasterId1.Value, liveParty.CardMasterId2.Value, liveParty.CardMasterId3.Value)
					liveParties = append(liveParties, liveParty)
				}
			}
		}
		user_live_deck.InsertUserLiveDecks(session, liveDecks)
		user_live_party.InsertUserLiveParties(session, liveParties)
	}
	{ // lesson deck

		lessonDecks := []client.UserLessonDeck{}

		cid := [10]generic.Nullable[int32]{}
		// this order isn't actually correct to the official server
		for j := 1; j <= 9; j++ {
			cid[j] = generic.NewNullable(gamedata.Member[int32(j)].MemberInit.SuitMasterId)
		}

		for i := 1; i <= 20; i++ {
			if i == 1 {
				// need to insert a valid lesson deck for the first one otherwise the client will freeze once training is unlocked
				// maybe we can use the actual deck instead
				lessonDecks = append(lessonDecks, client.UserLessonDeck{
					UserLessonDeckId: int32(i),
					Name:             fmt.Sprintf(dictionary.Resolve("k.m_sorter_deck_lesson")+" %d", i),
					CardMasterId1:    cid[1],
					CardMasterId2:    cid[2],
					CardMasterId3:    cid[3],
					CardMasterId4:    cid[4],
					CardMasterId5:    cid[5],
					CardMasterId6:    cid[6],
					CardMasterId7:    cid[7],
					CardMasterId8:    cid[8],
					CardMasterId9:    cid[9],
				})
			} else {
				lessonDecks = append(lessonDecks, client.UserLessonDeck{
					UserLessonDeckId: int32(i),
					Name:             fmt.Sprintf(dictionary.Resolve("k.m_sorter_deck_lesson")+" %d", i),
				})
			}
		}
		user_lesson_deck.InsertLessonDecks(session, lessonDecks)
	}
	session.Finalize()

	return userId
}
