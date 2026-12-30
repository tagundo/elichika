package gamedata

import (
	"elichika/client"
	"elichika/log"
	"elichika/utils"

	"fmt"
	"slices"

	"xorm.io/xorm"
)

// the daily theater of this locale
type DailyTheater struct {
	DailyTheaterId int32                `xorm:"pk" json:"daily_theater_id"`
	Title          client.LocalizedText `xorm:"'title'"`
	DetailText     client.LocalizedText `xorm:"'detail_text'"`
	Year           int32                `xorm:"'year'"`
	Month          int32                `xorm:"'month'"`
	Day            int32                `xorm:"'day'"`
	PublishedAt    int64                `xorm:"'published_at'"`
	Members        []int32              `xorm:"-"`
	IsInClient     bool                 `xorm:"-"`
}

// Only English and Japanese have episodes. The other languages have one row, and it only says that they
// aren't supported. Existing servers keep that row in serverdata.db, so it's recognized by its title.
const dailyTheaterPlaceholderTitle = "Feature notices"

func getDailyTheaters(gamedata *Gamedata, language string) map[int32]*DailyTheater {
	dailyTheaters := map[int32]*DailyTheater{}
	members := []struct {
		DailyTheaterId int32 `xorm:"'daily_theater_id'"`
		MemberMasterId int32 `xorm:"'member_master_id'"`
	}{}
	var err error
	gamedata.ServerdataDb.Do(func(session *xorm.Session) {
		err = session.Table("s_daily_theater").Where("lang = ?", language).Find(&dailyTheaters)
	})
	utils.CheckErr(err)
	gamedata.ServerdataDb.Do(func(session *xorm.Session) {
		err = session.Table("s_daily_theater_member").Where("lang = ?", language).
			OrderBy("daily_theater_id, member_master_id").Find(&members)
	})
	utils.CheckErr(err)
	for _, member := range members {
		dailyTheater, exist := dailyTheaters[member.DailyTheaterId]
		if exist {
			dailyTheater.Members = append(dailyTheater.Members, member.MemberMasterId)
		}
	}
	return dailyTheaters
}

func loadDailyTheater(gamedata *Gamedata) {
	log.Println("Loading DailyTheater")
	gamedata.DailyTheater = getDailyTheaters(gamedata, gamedata.Language)
	if gamedata.Language == "ko" || gamedata.Language == "zh" {
		// the English episodes are used until there is a translation
		for id, english := range getDailyTheaters(gamedata, "en") {
			dailyTheater, exist := gamedata.DailyTheater[id]
			if !exist || dailyTheater.Title.DotUnderText == dailyTheaterPlaceholderTitle {
				gamedata.DailyTheater[id] = english
			}
		}
	}
	gamedata.DailyTheaterIds = make([]int32, 0, len(gamedata.DailyTheater))
	for id := range gamedata.DailyTheater {
		gamedata.DailyTheaterIds = append(gamedata.DailyTheaterIds, id)
	}
	slices.Sort(gamedata.DailyTheaterIds)

	var err error
	type DailyTheaterArchiveClient struct {
		Language       string `xorm:"'lang' pk"`
		DailyTheaterId int32  `xorm:"'daily_theater_id' pk"`
		Year           int32  `xorm:"'year'"`
		Month          int32  `xorm:"'month'"`
		Day            int32  `xorm:"'day'"`
		Title          string `xorm:"'title'"`
		PublishedAt    int64  `xorm:"'published_at'"`
	}

	clientDailyTheaterIds := []DailyTheaterArchiveClient{}
	gamedata.MasterdataDb.Do(func(session *xorm.Session) {
		err = session.Table("m_daily_theater_archive_client").Where("lang = ?", gamedata.Language).Find(&clientDailyTheaterIds)
	})
	utils.CheckErr(err)
	for _, clientDailyTheater := range clientDailyTheaterIds {
		dailyTheater, exist := gamedata.DailyTheater[clientDailyTheater.DailyTheaterId]
		if exist {
			dailyTheater.IsInClient = true
			// this could be reflect but oh well
			if dailyTheater.Year != clientDailyTheater.Year {
				log.Println(fmt.Sprint("ID: ", clientDailyTheater.DailyTheaterId, ". Different year compared to client archive.\nServer: ", dailyTheater.Year, "\nClient: ", clientDailyTheater.Year))
			}
			if dailyTheater.Month != clientDailyTheater.Month {
				log.Println(fmt.Sprint("ID: ", clientDailyTheater.DailyTheaterId, ". Different month compared to client archive.\nServer: ", dailyTheater.Month, "\nClient: ", clientDailyTheater.Month))
			}
			if dailyTheater.Day != clientDailyTheater.Day {
				log.Println(fmt.Sprint("ID: ", clientDailyTheater.DailyTheaterId, ". Different day compared to client archive.\nServer: ", dailyTheater.Day, "\nClient: ", clientDailyTheater.Day))
			}
			if dailyTheater.Title.DotUnderText != clientDailyTheater.Title {
				log.Println(fmt.Sprint("ID: ", clientDailyTheater.DailyTheaterId, ". Different title compared to client archive.\nServer: ", dailyTheater.Title.DotUnderText, "\nClient: ", clientDailyTheater.Title))
			}
			if dailyTheater.PublishedAt != clientDailyTheater.PublishedAt {
				log.Println(fmt.Sprint("ID: ", clientDailyTheater.DailyTheaterId, ". Different published time compared to client archive.\nServer: ", dailyTheater.PublishedAt, "\nClient: ", clientDailyTheater.PublishedAt))
			}
		}
	}
}

func init() {
	addLoadFunc(loadDailyTheater)
}
