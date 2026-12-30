package clientdb

import (
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/log"
	"elichika/utils"

	"bufio"
	"fmt"
	"os"
	"strings"

	"xorm.io/xorm"
)

// a single sql file to apply to one of the client databases
type migration struct {
	name string
	path string
	// the client database to apply it to, taken from the file name
	dbName string
}

// list the migrations of a directory, in file name order
// a directory that doesn't exist simply has none: an asset repository is allowed to
// provide only the locale specific ones, or only the shared ones
func discoverMigrations(dir string) []migration {
	files, err := os.ReadDir(dir)
	if err != nil {
		return nil
	}
	migrations := []migration{}
	for _, file := range files {
		// the shared directory holds the locale specific directories too
		if file.IsDir() {
			continue
		}
		name := file.Name()
		// file name has the format <order>.filename.sql
		// order must be exactly 3 digits (technically it can be any 3 characters)
		if len(name) <= 8 || !strings.HasSuffix(name, ".sql") {
			continue
		}
		migrations = append(migrations, migration{
			name:   name,
			path:   dir + name,
			dbName: name[4 : len(name)-4],
		})
	}
	return migrations
}

// note that this is subject to change, do not depend on it too much
func initLocale(locale string) {
	dbDir := fmt.Sprint("db/", locale, "/")

	// the migrations of this locale first, then the ones shared by every locale
	migrations := discoverMigrations(fmt.Sprint(config.AssetPath, "sql/", locale, "/"))
	migrations = append(migrations, discoverMigrations(fmt.Sprint(config.AssetPath, "sql/"))...)
	if len(migrations) == 0 {
		return
	}

	// for each file, if it has not changed then apply the update
	// if an error is encountered, no change would be made to any of the file
	var err error
	needUpdate := map[string]bool{}
	engines := map[string]*xorm.Engine{}
	sessions := map[string]*xorm.Session{}

	for _, file := range migrations {
		dbName := file.dbName
		need, exists := needUpdate[dbName]
		if !exists {
			needUpdate[dbName] = isNotChanged(dbDir + dbName)
			need = needUpdate[dbName]
		}
		if !need {
			continue
		}
		session, exists := sessions[dbName]
		if !exists {
			engines[dbName], err = xorm.NewEngine("sqlite", config.AssetPath+dbDir+dbName)
			utils.CheckErr(err)
			engines[dbName].SetMaxOpenConns(50)
			engines[dbName].SetMaxIdleConns(10)
			sessions[dbName] = engines[dbName].NewSession()
			session = sessions[dbName]
			session.Begin()
		}
		log.Println("Running SQL file: ", file.name)

		f, err := os.Open(file.path)
		utils.CheckErr(err)
		scanner := bufio.NewScanner(f)
		for scanner.Scan() {
			_, err = session.Exec(scanner.Text())
			utils.CheckErr(err)

		}
		utils.CheckErr(scanner.Err())
	}
	for _, session := range sessions {
		err := session.Commit()
		utils.CheckErr(err)
		session.Close()
	}
}

// initialise the database inside of the db repository, if necessary
func databaseInit() {
	managed, err := upgrades.ManagedJapaneseContent(config.AssetPath)
	if err != nil {
		log.Panic(fmt.Sprintf("Managed payload setup is incomplete; databases were not migrated: %v", err))
	}
	if !managed {
		initLocale("gl")
		initLocale("jp")
	}
	// Restored/custom DBs skip the original migrations. Add only missing lesson
	// animation metadata, before manifests are regenerated and gamedata is loaded.
	for _, locale := range []string{"gl", "jp"} {
		changed, err := upgrades.LessonShootingStars(
			config.AssetPath+"db/"+locale+"/masterdata.db",
			config.AssetPath+"sql/upgrades/001.lesson_shooting_star.sql",
		)
		if err != nil {
			// This optional animation must not disable otherwise working training.
			// The upgrade transaction was rolled back; a later startup can retry.
			log.Println("WARNING: Shooting Star database upgrade failed for ", locale, ": ", err)
		} else if changed {
			log.Println("Installed Shooting Star animation metadata for ", locale)
		}
	}
	// Databases set up by the earlier SQL run every live and MV at 30 fps while the client's refresh
	// rate mode is off. New databases get the switches from the asset repository.
	for _, locale := range []string{"gl", "jp"} {
		changed, err := upgrades.LiveQuality60FPS(config.AssetPath+"db/"+locale+"/masterdata.db", config.RootPath+".game-quality/"+locale+".initial.json")
		if err != nil {
			// The transaction was rolled back; the old values stay and a later startup retries.
			log.Println("WARNING: 60 FPS quality upgrade failed for ", locale, ": ", err)
		} else if changed != 0 {
			log.Println("Restored the 60 FPS quality switches for ", locale, ": ", changed, " rows")
		}
	}
	// MV-only songs installed before their chartless Beginner and Intermediate aliases existed hang the
	// stock music select. Repair them before the JP-to-GL merge copies JP songs and before manifests.
	for _, locale := range []string{"gl", "jp"} {
		written, err := upgrades.MVOnlyDifficultyAliases(config.AssetPath+"db/"+locale+"/masterdata.db", config.AssetPath+"stages")
		if err != nil {
			// The transaction was rolled back; the songs stay as they were and a later startup retries.
			log.Println("WARNING: MV-only difficulty alias upgrade failed for ", locale, ": ", err)
		} else if written != 0 {
			log.Println("Added MV-only difficulty aliases for ", locale, ": ", written, " rows")
		}
	}
	// Text upgrades use known-old-value guards so restored dictionaries receive
	// translations while owner-written messages remain intact.
	for _, language := range []string{"en", "ko", "zh"} {
		changed, err := upgrades.DictionaryText(
			config.AssetPath+"db/gl/dictionary_"+language+"_k.db",
			config.AssetPath+"upgrades/gl/dictionary_"+language+"_k.json",
		)
		if err != nil {
			log.Println("WARNING: Dictionary text upgrade failed for ", language, ": ", err)
		} else if changed != 0 {
			log.Println("Updated dictionary text for ", language, ": ", changed, " messages")
		}
	}
	// Both regions must finish their original SQL and idempotent upgrades first.
	// Importing earlier dirties GL databases and makes the historical Git gate
	// skip their SQL; importing here also keeps the JP source fingerprint stable.
	content, err := upgrades.JapaneseContent(config.AssetPath)
	if err != nil {
		log.Panic(fmt.Sprintf("JP-to-GL content upgrade failed; client manifests were not regenerated: %v", err))
	}
	if content.SkippedReason != "" {
		log.Println("JP-to-GL content upgrade skipped: ", content.SkippedReason)
	} else if content.MasterRows+content.AssetRows+content.DictionaryRows+content.PackagesUpdated != 0 {
		log.Printf("JP-to-GL content: %d master rows, %d asset rows, %d dictionary messages, %d package versions updated\n",
			content.MasterRows, content.AssetRows, content.DictionaryRows, content.PackagesUpdated)
	}
}
