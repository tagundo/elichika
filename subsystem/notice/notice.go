// package notice handles the notices that the server owner writes on the admin page
package notice

import (
	"elichika/client"
	"elichika/enum"
	"elichika/generic"
	"elichika/serverstate"
	"elichika/utils"

	"errors"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"

	"xorm.io/xorm"
)

const (
	MaxTitleLength = 100
	MaxTextLength  = 10000
	// The game gets this many, on one page. The array type of the client holds 32 entries.
	MaxListedNotices = 30

	// The client uses one range of ids for every notice. The scouting banners have
	// ids of 7 digits in s_gacha, the notices of the owner come after this one.
	clientIdBase = int32(1000000000)
)

var (
	ErrEmpty        = errors.New("the title or the text is empty")
	ErrTitleTooLong = errors.New("the title is too long")
	ErrTextTooLong  = errors.New("the text is too long")
)

func update(change func(*xorm.Session) error) error {
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		err = change(session)
		if err == nil {
			err = session.Commit()
		}
		if err != nil {
			session.Rollback()
		}
		if beginErr := session.Begin(); err == nil {
			err = beginErr
		}
	})
	return err
}

var lineBreaks = strings.NewReplacer("\r\n", "\n", "\r", "\n", "\u2028", "\n", "\u2029", "\n", "\t", " ")

func cleanText(text string) string {
	text = lineBreaks.Replace(strings.ToValidUTF8(text, ""))
	return strings.Map(func(r rune) rune {
		if r != '\n' && unicode.IsControl(r) {
			return -1
		}
		return r
	}, text)
}

// AddNotice stores a notice, or returns one of the errors above for a text that can't be used.
func AddNotice(title, text string, now time.Time) error {
	title = strings.TrimSpace(strings.ReplaceAll(cleanText(title), "\n", " "))
	// spaces at the start of the first line can be wanted
	text = strings.TrimRightFunc(strings.TrimLeft(cleanText(text), "\n"), unicode.IsSpace)
	switch {
	case title == "" || text == "":
		return ErrEmpty
	case utf8.RuneCountInString(title) > MaxTitleLength:
		return ErrTitleTooLong
	case utf8.RuneCountInString(text) > MaxTextLength:
		return ErrTextTooLong
	}
	return update(func(session *xorm.Session) error {
		_, err := session.Table("s_notice").Insert(&serverstate.Notice{
			Title:     title,
			Text:      text,
			CreatedAt: now.Unix(),
		})
		return err
	})
}

// DeleteNotice returns whether the notice existed.
func DeleteNotice(id int32) (bool, error) {
	count := int64(0)
	err := update(func(session *xorm.Session) error {
		var err error
		count, err = session.Table("s_notice").Where("id = ?", id).Delete(&serverstate.Notice{})
		return err
	})
	return count > 0, err
}

// GetNotices returns every notice, the newest one first.
func GetNotices() []serverstate.Notice {
	notices := []serverstate.Notice{}
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		err = session.Table("s_notice").OrderBy("id DESC").Find(&notices)
	})
	utils.CheckErr(err)
	return notices
}

// The texts of the client can have tags like <color>, so these characters are written like in its dictionary.
var clientEscaper = strings.NewReplacer("&", "&amp;", "<", "&lt;", ">", "&gt;", `"`, "&quot;", "'", "&apos;")

func clientText(text string) client.LocalizedText {
	return client.LocalizedText{DotUnderText: clientEscaper.Replace(text)}
}

// GetNoticeSummaries returns the list entries that the game shows, the newest one first.
func GetNoticeSummaries() generic.Array[client.NoticeSummary] {
	summaries := generic.Array[client.NoticeSummary]{}
	for i, notice := range GetNotices() {
		if i == MaxListedNotices {
			break
		}
		summaries.Append(client.NoticeSummary{
			NoticeId: clientIdBase + notice.Id,
			Category: enum.NoticeTagCategoryInformation,
			Title:    clientText(notice.Title),
			Date:     notice.CreatedAt,
		})
	}
	return summaries
}

// GetNoticeDetail returns the notice with this client id, or nil if there is none.
func GetNoticeDetail(noticeId int32) *client.NoticeDetail {
	if noticeId <= clientIdBase {
		return nil
	}
	notice := serverstate.Notice{}
	exist := false
	var err error
	serverstate.Database.Do(func(session *xorm.Session) {
		exist, err = session.Table("s_notice").Where("id = ?", noticeId-clientIdBase).Get(&notice)
	})
	utils.CheckErr(err)
	if !exist {
		return nil
	}
	return &client.NoticeDetail{
		NoticeId:   noticeId,
		Category:   enum.NoticeTagCategoryInformation,
		Title:      clientText(notice.Title),
		DetailText: clientText(notice.Text),
		Date:       notice.CreatedAt,
	}
}
