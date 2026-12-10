package upgrades

import (
	"database/sql"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// MV-only songs need chartless Beginner and Intermediate difficulty aliases.
//
// The stock music select keeps one entry per difficulty type and assumes that types 10, 20 and 30
// exist (only the extra types 35 and 37 may be missing). An MV-only song (a row of
// _elichika_mv_studio_song, from MV Studio or an MV song pack) has just its type-30 chart, so a player
// whose last difficulty was Beginner or Intermediate stays on "Now Loading" after the MV Play tap
// (KeyNotFoundException in LiveMusicSelectController.get_DecidedDifficultyId).
//
// Each such song therefore lists aliases of its Advanced row live*1000+301: the same row under
// live*1000+101 (type 10) and live*1000+201 (type 20), with skip_master_id and autoplay_requirement_id
// NULL and is_count_target 0. An alias has no chart file and no m_live_difficulty_const row of its own,
// so /live/start and /live/skip refuse it. mv_studio_manage.sync_difficulty_aliases applies the same rule
// when a song pack is installed; this upgrade repairs songs that were installed before it, and refreshes
// an alias whose Advanced row changed.
const mvOnlySongs = "_elichika_mv_studio_song"

var mvAliasTypes = []int64{10, 20}

// mvAliasOverrides are the alias columns that are not copied from the Advanced row.
var mvAliasOverrides = map[string]string{"skip_master_id": "NULL", "autoplay_requirement_id": "NULL", "is_count_target": "0"}

// MVOnlyDifficultyAliases writes the missing or outdated aliases of every MV-only song in one
// masterdata DB. stagesDir is the chart directory (assets/stages). It returns the alias rows written;
// a DB without MV-only songs is not opened for writing.
func MVOnlyDifficultyAliases(databasePath, stagesDir string) (int, error) {
	if _, err := os.Stat(databasePath); os.IsNotExist(err) {
		return 0, nil
	} else if err != nil {
		return 0, err
	}
	database, err := openExisting(databasePath)
	if err != nil {
		return 0, err
	}
	defer database.Close()

	// Checking before the write transaction leaves read-only DBs and DBs without songs untouched.
	if needed, err := syncMVOnlyDifficultyAliases(database, stagesDir, false); err != nil || needed == 0 {
		return 0, err
	}
	tx, err := database.Begin()
	if err != nil {
		return 0, err
	}
	defer tx.Rollback()
	written, err := syncMVOnlyDifficultyAliases(tx, stagesDir, true)
	if err != nil || written == 0 {
		return 0, err
	}
	return written, tx.Commit()
}

type mvAliasQueryer interface {
	QueryRow(query string, args ...any) *sql.Row
	Query(query string, args ...any) (*sql.Rows, error)
	Exec(query string, args ...any) (sql.Result, error)
}

func mvAliasTableExists(query mvAliasQueryer, table string) (bool, error) {
	var exists bool
	err := query.QueryRow("SELECT EXISTS(SELECT 1 FROM main.sqlite_master WHERE type = 'table' AND name = ?)", table).Scan(&exists)
	return exists, err
}

func mvAliasExists(query mvAliasQueryer, statement string, args ...any) (bool, error) {
	var exists bool
	err := query.QueryRow("SELECT EXISTS("+statement+")", args...).Scan(&exists)
	return exists, err
}

// syncMVOnlyDifficultyAliases counts (write false) or writes the aliases that differ from the rule.
func syncMVOnlyDifficultyAliases(query mvAliasQueryer, stagesDir string, write bool) (int, error) {
	for _, table := range []string{mvOnlySongs, "m_live_difficulty"} {
		if exists, err := mvAliasTableExists(query, table); err != nil || !exists {
			return 0, err
		}
	}
	columns, err := jpGlobalColumns(query, "main", "m_live_difficulty")
	if err != nil {
		return 0, err
	}
	present := map[string]bool{}
	names := make([]string, 0, len(columns))
	expressions := make([]string, 0, len(columns))
	parameters := []string{}
	for _, column := range columns {
		present[column.name] = true
		names = append(names, quoteJPGlobalIdentifier(column.name))
		if column.name == "live_difficulty_id" || column.name == "live_difficulty_type" {
			expressions = append(expressions, "?")
			parameters = append(parameters, column.name)
		} else if override, ok := mvAliasOverrides[column.name]; ok {
			expressions = append(expressions, override)
		} else {
			expressions = append(expressions, quoteJPGlobalIdentifier(column.name))
		}
	}
	for _, column := range []string{"live_difficulty_id", "live_id", "live_difficulty_type", "skip_master_id", "autoplay_requirement_id", "is_count_target"} {
		if !present[column] {
			return 0, nil // An older layout cannot hold the alias rule.
		}
	}
	constants, err := mvAliasTableExists(query, "m_live_difficulty_const")
	if err != nil {
		return 0, err
	}
	nameList, selectList := strings.Join(names, ","), strings.Join(expressions, ",")

	rows, err := query.Query("SELECT live_id FROM main." + quoteJPGlobalIdentifier(mvOnlySongs) + " ORDER BY live_id")
	if err != nil {
		return 0, err
	}
	songs := []int64{}
	for rows.Next() {
		var song sql.NullInt64
		if err = rows.Scan(&song); err != nil {
			rows.Close()
			return 0, err
		}
		if song.Valid && song.Int64 > 0 && song.Int64*1000+301 <= 1<<31-1 {
			songs = append(songs, song.Int64)
		}
	}
	if err = rows.Close(); err != nil {
		return 0, err
	}
	if err = rows.Err(); err != nil {
		return 0, err
	}

	written := 0
	for _, song := range songs {
		advanced := song*1000 + 301
		if exists, err := mvAliasExists(query, "SELECT 1 FROM main.m_live_difficulty WHERE live_difficulty_id = ? AND live_id = ? AND live_difficulty_type = 30", advanced, song); err != nil {
			return 0, err
		} else if !exists {
			continue
		}
		for _, kind := range mvAliasTypes {
			alias := song*1000 + kind*10 + 1
			// A real chart of this type keeps the song as it is.
			if exists, err := mvAliasExists(query, "SELECT 1 FROM main.m_live_difficulty WHERE live_id = ? AND live_difficulty_type = ? AND live_difficulty_id <> ?", song, kind, alias); err != nil {
				return 0, err
			} else if exists {
				continue
			}
			// A chart file or chart constant would make the alias id playable; leave that id alone.
			if _, err := os.Lstat(filepath.Join(stagesDir, fmt.Sprintf("%d.json", alias))); err == nil {
				continue
			} else if !os.IsNotExist(err) {
				return 0, err
			}
			if constants {
				if exists, err := mvAliasExists(query, "SELECT 1 FROM main.m_live_difficulty_const WHERE id = ?", alias); err != nil {
					return 0, err
				} else if exists {
					continue
				}
			}
			var owner, ownerType sql.NullInt64
			err := query.QueryRow("SELECT live_id, live_difficulty_type FROM main.m_live_difficulty WHERE live_difficulty_id = ?", alias).Scan(&owner, &ownerType)
			current := err == nil
			if err != nil && err != sql.ErrNoRows {
				return 0, err
			}
			if current && (!owner.Valid || owner.Int64 != song || !ownerType.Valid || ownerType.Int64 != kind) {
				continue
			}
			values := make([]any, 0, len(parameters)+2)
			for _, parameter := range parameters {
				if parameter == "live_difficulty_id" {
					values = append(values, alias)
				} else {
					values = append(values, kind)
				}
			}
			if current {
				changed, err := mvAliasExists(query, "SELECT "+selectList+" FROM main.m_live_difficulty WHERE live_difficulty_id = ? EXCEPT SELECT "+nameList+" FROM main.m_live_difficulty WHERE live_difficulty_id = ?", append(append([]any{}, values...), advanced, alias)...)
				if err != nil {
					return 0, err
				} else if !changed {
					continue
				}
			}
			written++
			if !write {
				continue
			}
			if current {
				if _, err := query.Exec("DELETE FROM main.m_live_difficulty WHERE live_difficulty_id = ?", alias); err != nil {
					return 0, err
				}
			}
			if _, err := query.Exec("INSERT INTO main.m_live_difficulty ("+nameList+") SELECT "+selectList+" FROM main.m_live_difficulty WHERE live_difficulty_id = ?", append(values, advanced)...); err != nil {
				return 0, err
			}
		}
	}
	return written, nil
}
