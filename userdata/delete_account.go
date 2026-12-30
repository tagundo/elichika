package userdata

import (
	"elichika/config"
	"elichika/log"
	"elichika/userdata/database"

	"errors"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"sort"
	"strings"
	"sync"
	"time"

	"xorm.io/xorm"
)

// DeleteAccount removes one account completely: its rows in every user table
// (login included) and the other users' friend rows that point at it. A full
// snapshot of userdata.db is taken first, so a mistaken delete is undone by
// putting that file back. Only the newest snapshots are kept. ListAccounts feeds the admin user manager.

type Account struct {
	UserId      int32  `xorm:"'user_id'"`
	Name        string `xorm:"'name'"`
	LastLoginAt int64  `xorm:"'last_login_at'"`
}

var ErrAccountNotFound = errors.New("account not found")

func ListAccounts(engine *xorm.Engine) ([]Account, error) {
	users := []Account{}
	err := engine.SQL(`SELECT ids.user_id AS user_id, COALESCE(s.name, '') AS name, COALESCE(s.last_login_at, 0) AS last_login_at
		FROM (SELECT user_id FROM u_authentication UNION SELECT user_id FROM u_status) ids
		LEFT JOIN u_status s ON s.user_id = ids.user_id ORDER BY ids.user_id`).Find(&users)
	return users, err
}

// DeletedAccountBackupDir follows the database backup tool: SUKUSTA_BACKUP_ROOT when
// set (the Android app's shared Download folder), otherwise backup_db.
func DeletedAccountBackupDir() string {
	root := os.Getenv("SUKUSTA_BACKUP_ROOT")
	if root == "" {
		root = config.RootPath + "backup_db"
	}
	return filepath.Join(root, "deleted_users")
}

// two requests for the same account in the same second would use the same file
var deleteAccountMutex sync.Mutex

func DeleteAccount(engine *xorm.Engine, userId int32, backupDir string, now time.Time) (string, error) {
	_, backup, err := deleteAccounts(engine, fmt.Sprint(userId), backupDir, now, func(session *xorm.Session) ([]int32, error) {
		for _, table := range []string{"u_authentication", "u_status"} {
			exist, err := session.Table(table).Where("user_id = ?", userId).Exist()
			if err != nil {
				return nil, err
			}
			if exist {
				return []int32{userId}, nil
			}
		}
		return nil, nil
	})
	return backup, err
}

// deleteAccounts makes one snapshot and deletes the accounts that choose returns, all of them or none.
// choose is called once more after the snapshot is made, in the transaction that deletes the accounts:
// the players can go on until then. ErrAccountNotFound means that there was nothing to delete.
func deleteAccounts(engine *xorm.Engine, name, backupDir string, now time.Time,
	choose func(*xorm.Session) ([]int32, error)) ([]int32, string, error) {
	deleteAccountMutex.Lock()
	defer deleteAccountMutex.Unlock()
	session := engine.NewSession()
	userIds, err := choose(session)
	// there is only one connection, and the snapshot needs it
	session.Close()
	if err != nil {
		return nil, "", err
	}
	if len(userIds) == 0 {
		return nil, "", ErrAccountNotFound
	}
	if err := os.MkdirAll(backupDir, 0o755); err != nil {
		return nil, "", err
	}
	backup := filepath.Join(backupDir, fmt.Sprintf("userdata_before_deleting_%s_%s.db", name, now.Format("20060102_150405")))
	if _, err := os.Lstat(backup); !os.IsNotExist(err) {
		return nil, "", fmt.Errorf("backup failed: %s already exists", backup)
	}
	// No snapshot, no delete.
	if _, err := engine.Exec("VACUUM INTO ?", backup); err != nil {
		os.Remove(backup)
		return nil, "", fmt.Errorf("backup failed: %w", err)
	}
	session = engine.NewSession()
	defer session.Close()
	err = session.Begin()
	if err == nil {
		userIds, err = choose(session)
	}
	if err == nil && len(userIds) == 0 {
		err = ErrAccountNotFound
	}
	for _, userId := range userIds {
		if err == nil {
			err = deleteAccountRows(session, userId)
		}
	}
	if err != nil {
		session.Rollback()
		// the accounts are still there, and their snapshot must not take the place of another one
		os.Remove(backup)
		return nil, "", err
	}
	ResetRankings()
	if err := session.Commit(); err != nil {
		return nil, backup, err
	}
	deleteOldAccountBackups(backup)
	return userIds, backup, nil
}

// These tables are not keyed by user.
var tablesWithoutUser = map[string]bool{"u_member_guild_daily_coop_point": true}

func deleteAccountRows(session *xorm.Session, userId int32) error {
	tables := make([]string, 0, len(database.UserDataTableNameToInterface))
	for table := range database.UserDataTableNameToInterface {
		tables = append(tables, table)
	}
	sort.Strings(tables)
	for _, table := range tables {
		// A few tables (e.g. u_member_guild_daily_coop_point) are not keyed by user.
		if _, err := session.Exec("DELETE FROM "+table+" WHERE user_id = ?", userId); err != nil &&
			!strings.Contains(err.Error(), "no such column") {
			return err
		}
	}
	_, err := session.Exec("DELETE FROM u_friend_status WHERE other_user_id = ?", userId)
	return err
}

// DeletedAccountBackupCount is how many of the snapshots are kept, each one is a copy of the whole database.
const DeletedAccountBackupCount = 5

var deletedAccountBackupName = regexp.MustCompile(`^userdata_before_deleting_(?:-?\d+|unused_accounts)_(\d{8}_\d{6})\.db$`)

// Keep the snapshot that was just made and the newest of the others. Only files with the name of a
// snapshot are touched. The account is already deleted, so a file that can't be removed is only logged.
func deleteOldAccountBackups(newest string) {
	directory := filepath.Dir(newest)
	entries, err := os.ReadDir(directory)
	if err != nil {
		log.Println("Warning: old account backups were not checked: ", err)
		return
	}
	type snapshot struct{ name, time string }
	others := []snapshot{}
	for _, entry := range entries {
		match := deletedAccountBackupName.FindStringSubmatch(entry.Name())
		if match != nil && entry.Type().IsRegular() && entry.Name() != filepath.Base(newest) {
			others = append(others, snapshot{name: entry.Name(), time: match[1]})
		}
	}
	// A snapshot with a later time than the one that was just made is from a time when the clock was wrong.
	// It is older than that time says, and must not take the place of the ones that were made after it.
	now := deletedAccountBackupName.FindStringSubmatch(filepath.Base(newest))[1]
	sort.Slice(others, func(i, j int) bool {
		if (others[i].time > now) != (others[j].time > now) {
			return others[j].time > now
		}
		return others[i].time > others[j].time
	})
	for i := DeletedAccountBackupCount - 1; i < len(others); i++ {
		if err := os.Remove(filepath.Join(directory, others[i].name)); err != nil {
			log.Println("Warning: old account backup was not removed: ", err)
		}
	}
}
