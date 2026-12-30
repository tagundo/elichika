package userdata

import (
	"elichika/enum"
	"elichika/userdata/database"

	"fmt"
	"runtime"
	"slices"
	"sort"
	"strings"
	"sync"
	"time"

	"golang.org/x/crypto/bcrypt"
	"xorm.io/xorm"
)

// Every new installation of the client creates an account, also when the player then continues with
// another one. The admin can delete the accounts that were never used, nothing deletes them on its own.
//
// An account that somebody uses must never be found here, so everything has to be as it was when the
// account was created: see the conditions in unusedAccountsQuery, which are also listed on the page.
// Only looking around and watching MVs change nothing, so such an account can be found, but it is as good as new.

const (
	// UnusedAccountDays is how long the last login of an unused account is ago.
	UnusedAccountDays = 30
	// UnusedAccountLimit is how many accounts are found at once.
	// The other players wait while accounts are deleted, about 9000 rows each.
	UnusedAccountLimit = 50
)

// These tables have rows of an account that was only created, or that also saw the first screens of the game.
// Rows in any other table mean that the account was used, also in the tables that are added later.
var tablesOfNewAccounts = map[string]bool{
	// CreateNewAccountInTransaction
	"u_authentication": true, "u_card": true, "u_content": true, "u_custom_background": true, "u_emblem": true,
	"u_lesson_deck": true, "u_live_deck": true, "u_live_party": true, "u_member": true, "u_mission": true,
	"u_pass_word": true, "u_reference_book": true, "u_status": true, "u_suit": true, "u_unlock_scenes": true,
	// the first login and the home screen
	"u_beginner_challenge_cell": true, "u_daily_mission": true, "u_login": true, "u_login_bonus": true,
	"u_member_guild_ranking_reward_received": true, "u_present_item": true, "u_present_stat": true,
	"u_scene_tips": true, "u_subscription_status": true, "u_voice": true, "u_weekly_mission": true,
}

// IsTableOfNewAccounts returns whether an account that was never used can have rows in a table.
func IsTableOfNewAccounts(table string) bool { return tablesOfNewAccounts[table] }

// The initial card of a member, which is also the initial costume, see m_member_init.
func initialCard(member string) string { return "100001001 + 10000 * (" + member + ")" }

// changedDecks finds the rows with other members or costumes than a new account has, or another deck name.
// The columns are numbers in JSON, and "null" becomes 0.
func changedDecks(table, name string, columns []string, count int, expected func(position int) string) string {
	changes := []string{}
	if name != "" {
		changes = append(changes, name)
	}
	for position := 1; position <= count; position++ {
		for _, column := range columns {
			changes = append(changes, fmt.Sprintf("CAST(COALESCE(t.%s_%d, 0) AS INTEGER) != %s", column, position, expected(position)))
		}
	}
	return "NOT EXISTS (SELECT 1 FROM " + table + " t WHERE t.user_id = s.user_id AND (" + strings.Join(changes, " OR ") + "))"
}

// valuesOfNewAccounts are the conditions for the rows that every account has: nothing in them was changed.
func valuesOfNewAccounts() []string {
	return []string{
		// see CreateNewAccountInTransaction
		"s.name = 'Newcomer'",
		"s.nickname = 'Newcomer'",
		"s.message = 'Hello!'",
		"s.rank = 320",
		"s.recommend_card_master_id = 100011001",
		"s.favorite_member_id = 1",
		"s.emblem_id = 10500521",
		"COALESCE(s.birth_date, 'null') = 'null'",
		"COALESCE(s.birth_month, 'null') = 'null'",
		"COALESCE(s.birth_day, 'null') = 'null'",
		"s.game_money = 1073741823",
		"s.card_exp = 1073741823",
		"s.subscription_coin = 1073741823",
		"s.free_sns_coin = 357913941",
		"s.apple_sns_coin = 357913941",
		"s.google_sns_coin = 357913941",
		// A new account has the same amount of all the items, about 630 rows, or no rows if it's from before
		// that or if the default amount is 0. Then the first items that are received or spent add a few rows.
		"(SELECT COUNT(*) = 0 OR (COUNT(*) >= 500 AND MIN(t.content_amount) = MAX(t.content_amount)) FROM u_content t WHERE t.user_id = s.user_id)",
		// the first mission that counts the scouted cards
		"NOT EXISTS (SELECT 1 FROM u_mission t WHERE t.user_id = s.user_id AND (t.is_received_reward OR (t.mission_m_id = 300500001 AND t.mission_count > 0)))",
		"NOT EXISTS (SELECT 1 FROM u_card t WHERE t.user_id = s.user_id AND (t.level > 1 OR t.is_favorite OR t.is_awakening OR t.training_activated_cell_count > 0))",
		// see m_member_init
		"NOT EXISTS (SELECT 1 FROM u_member t WHERE t.user_id = s.user_id AND (t.love_point > 0 OR t.love_level > 1 OR t.view_status != 1 OR t.suit_master_id != " +
			initialCard("t.member_master_id") + " OR t.custom_background_master_id != " +
			"CASE t.member_master_id / 100 WHEN 0 THEN 100100400 WHEN 1 THEN 301100100 ELSE 202100403 END))",
		changedDecks("u_live_deck", "t.name NOT LIKE '% ' || t.user_live_deck_id", []string{"card_master_id", "suit_master_id"}, 9,
			func(position int) string {
				return initialCard(fmt.Sprintf("%d + 100 * ((t.user_live_deck_id - 1) %% 3)", position))
			}),
		changedDecks("u_live_party", "", []string{"card_master_id"}, 3, func(position int) string {
			return initialCard(fmt.Sprintf("%d + 3 * (t.party_id %% 100 - 1) + 100 * ((t.user_live_deck_id - 1) %% 3)", position))
		}),
		// only the first one has members
		changedDecks("u_lesson_deck", "t.name NOT LIKE '% ' || t.user_lesson_deck_id", []string{"card_master_id"}, 9, func(position int) string {
			return "(CASE t.user_lesson_deck_id WHEN 1 THEN " + initialCard(fmt.Sprint(position)) + " ELSE 0 END)"
		}),
	}
}

func unusedAccountsQuery() string {
	conditions := []string{
		"s.last_login_at > 0",
		"s.last_login_at < ?",
		// only days after the first one are counted
		"s.login_days = 0",
		"EXISTS (SELECT 1 FROM u_authentication t WHERE t.user_id = s.user_id)",
		fmt.Sprintf("NOT EXISTS (SELECT 1 FROM u_present_item t WHERE t.user_id = s.user_id AND t.present_route_type != %d)", enum.PresentRouteTypeLoginBonus),
		"NOT EXISTS (SELECT 1 FROM u_friend_status t WHERE t.other_user_id = s.user_id)",
	}
	conditions = append(conditions, valuesOfNewAccounts()...)
	tables := []string{}
	for table := range database.UserDataTableNameToInterface {
		if !tablesOfNewAccounts[table] && !tablesWithoutUser[table] {
			tables = append(tables, table)
		}
	}
	sort.Strings(tables)
	for _, table := range tables {
		conditions = append(conditions, "NOT EXISTS (SELECT 1 FROM "+table+" t WHERE t.user_id = s.user_id)")
	}
	return "SELECT s.user_id AS user_id, s.name AS name, s.last_login_at AS last_login_at FROM u_status s WHERE " +
		strings.Join(conditions, " AND ")
}

// ListUnusedAccounts returns the accounts that can be deleted as unused, at most UnusedAccountLimit.
func ListUnusedAccounts(engine *xorm.Engine, now time.Time) ([]Account, error) {
	session := engine.NewSession()
	defer session.Close()
	return findUnusedAccounts(session, now, func(int32) bool { return true })
}

func findUnusedAccounts(session *xorm.Session, now time.Time, isWanted func(userId int32) bool) ([]Account, error) {
	accounts := []Account{}
	err := session.SQL(unusedAccountsQuery()+" ORDER BY s.last_login_at, s.user_id",
		now.AddDate(0, 0, -UnusedAccountDays).Unix()).Find(&accounts)
	if err != nil {
		return nil, err
	}
	accounts = slices.DeleteFunc(accounts, func(account Account) bool { return !isWanted(account.UserId) })
	unused := []Account{}
	// checking a password takes long, so only do it for as many accounts as needed
	for len(accounts) > 0 && len(unused) < UnusedAccountLimit {
		count := min(UnusedAccountLimit-len(unused), len(accounts))
		withoutPassword, err := accountsWithoutPassword(session, accounts[:count])
		if err != nil {
			return nil, err
		}
		unused = append(unused, withoutPassword...)
		accounts = accounts[count:]
	}
	return unused, nil
}

// accountsWithoutPassword returns the accounts that still have the empty password they were created with.
func accountsWithoutPassword(session *xorm.Session, accounts []Account) ([]Account, error) {
	userIds := []int32{}
	for _, account := range accounts {
		userIds = append(userIds, account.UserId)
	}
	rows := []struct {
		UserId int32
		Hash   []byte
	}{}
	if err := session.Table("u_pass_word").In("user_id", userIds).Cols("user_id", "hash").Find(&rows); err != nil {
		return nil, err
	}
	hasPassword := make([]bool, len(rows))
	waiting := make(chan int)
	workers := sync.WaitGroup{}
	for i := 0; i < runtime.NumCPU(); i++ {
		workers.Add(1)
		go func() {
			defer workers.Done()
			for index := range waiting {
				hasPassword[index] = !isEmptyPassword(rows[index].Hash)
			}
		}()
	}
	for index := range rows {
		waiting <- index
	}
	close(waiting)
	workers.Wait()
	excluded := map[int32]bool{}
	for index, row := range rows {
		if hasPassword[index] {
			excluded[row.UserId] = true
		}
	}
	result := []Account{}
	for _, account := range accounts {
		if !excluded[account.UserId] {
			result = append(result, account)
		}
	}
	return result, nil
}

// The accounts are checked again before they are deleted, and checking a hash takes a noticeable time.
var knownPasswordHashes sync.Map

func isEmptyPassword(hash []byte) bool {
	if known, exist := knownPasswordHashes.Load(string(hash)); exist {
		return known.(bool)
	}
	isEmpty := bcrypt.CompareHashAndPassword(hash, nil) == nil
	knownPasswordHashes.Store(string(hash), isEmpty)
	return isEmpty
}

// DeleteUnusedAccounts deletes the accounts of the list that are still unused, with one copy of the
// database for all of them. It returns the deleted accounts and the path of the copy.
func DeleteUnusedAccounts(engine *xorm.Engine, userIds []int32, backupDir string, now time.Time) ([]int32, string, error) {
	isRequested := func(userId int32) bool { return slices.Contains(userIds, userId) }
	return deleteAccounts(engine, "unused_accounts", backupDir, now, func(session *xorm.Session) ([]int32, error) {
		accounts, err := findUnusedAccounts(session, now, isRequested)
		if err != nil {
			return nil, err
		}
		unused := []int32{}
		for _, account := range accounts {
			unused = append(unused, account.UserId)
		}
		return unused, nil
	})
}
