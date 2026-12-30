// Package gamecontact remembers when the game last reached this server and which
// of its requests failed, so the launcher app can explain a connection problem.
//
// The record is deliberately small and holds no account data: only the route (never
// the query, which carries the user id), the pack name of a game file, the HTTP
// status, the time and one of the fixed reasons below. Headers, bodies, signatures,
// addresses and error texts are not kept.
package gamecontact

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net/http"
	"os"
	"path/filepath"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"time"

	"github.com/gin-gonic/gin"
)

// Environment names the file the launcher reads. Without it nothing is recorded or
// written, so servers started any other way behave exactly as before.
const Environment = "ELICHIKA_GAME_CONTACT_FILE"

// GameTimeout is how long the 3.12.0 clients wait for one API answer before they
// report a transmission error.
const GameTimeout = 10 * time.Second

const (
	recordVersion = 1
	maxFailures   = 20
	maxRecordSize = 64 << 10
	maxName       = 80
	saveDelay     = time.Second
	reasonKey     = "game_contact_reason"
)

// Reason is a fixed word the launcher can translate. Never put free text in it.
type Reason string

const (
	WrongRegion     Reason = "wrong_region"        // a Global game on Japanese data, or the reverse
	UnknownLanguage Reason = "unknown_language"    // a game language the server has no data for
	WrongGame       Reason = "wrong_game"          // the start-up signature is not from a supported client
	AccountMissing  Reason = "account_missing"     // the account saved in the game is not on this server
	AccountRefused  Reason = "account_refused"     // the saved login no longer matches
	SessionReplaced Reason = "session_replaced"    // another login took over, or the server data changed
	OutOfOrder      Reason = "out_of_order"        // the game repeated or skipped a request
	Stopping        Reason = "stopping"            // the server was shutting down
	TooSlow         Reason = "too_slow"            // answered after the game had given up
	Busy            Reason = "busy"                // the account database was locked
	DiskFull        Reason = "disk_full"           // a write failed for lack of space
	StorageDenied   Reason = "storage_denied"      // no permission to read or write the shared folder
	DataBroken      Reason = "data_broken"         // a server database is damaged
	Unsupported     Reason = "unsupported_request" // no such route on this server
	ServerError     Reason = "server_error"        // any other failure while answering
	FileMissing     Reason = "file_missing"        // a game file is neither stored nor downloadable
	FileSource      Reason = "file_source"         // the place game files come from did not answer
	FileBroken      Reason = "file_broken"         // a stored game file is shorter than the catalog says
	FileCut         Reason = "file_cut"            // a game file stopped part way
)

// Set states why the current request is about to fail. The first reason wins: later
// checks only see the consequences of the first one.
func Set(ctx *gin.Context, reason Reason) {
	if _, exists := ctx.Get(reasonKey); !exists {
		ctx.Set(reasonKey, reason)
	}
}

// Failure is one failed request. Repeats of the newest failure only raise Count.
type Failure struct {
	At       int64  `json:"at"`
	Path     string `json:"path"`
	File     string `json:"file,omitempty"`
	Status   int    `json:"status"`
	Reason   Reason `json:"reason"`
	Region   string `json:"region,omitempty"`
	Count    int    `json:"count"`
	Resolved bool   `json:"resolved,omitempty"` // the same thing has worked since
}

// Record is the whole file. Times are Unix milliseconds; zero means never.
type Record struct {
	Version         int       `json:"version"`
	StartedAt       int64     `json:"started_at"`
	LastContactAt   int64     `json:"last_contact_at"`
	LastContactPath string    `json:"last_contact_path"`
	LastSuccessAt   int64     `json:"last_success_at"`
	Region          string    `json:"region,omitempty"`
	Failures        []Failure `json:"failures"`
}

// Memory is the record of one server process, carried over from the previous one.
type Memory struct {
	path string
	now  func() time.Time

	mutex  sync.Mutex
	record Record
	timer  *time.Timer

	writing sync.Mutex
}

// FromEnvironment returns nil when the launcher did not ask for a record.
func FromEnvironment() *Memory {
	path := os.Getenv(Environment)
	if path == "" {
		return nil
	}
	return New(path, time.Now)
}

func New(path string, now func() time.Time) *Memory {
	m := &Memory{path: path, now: now, record: load(path)}
	m.record.StartedAt = now().UnixMilli()
	m.changed()
	return m
}

// load keeps what the previous process remembered. A damaged file is only a lost
// hint, never a reason not to start.
func load(path string) Record {
	empty := Record{Version: recordVersion, Failures: []Failure{}}
	file, err := os.Open(path)
	if err != nil {
		return empty
	}
	defer file.Close()
	data, err := io.ReadAll(io.LimitReader(file, maxRecordSize+1))
	if err != nil || len(data) > maxRecordSize {
		return empty
	}
	saved := Record{}
	if json.Unmarshal(data, &saved) != nil || saved.Version != recordVersion {
		return empty
	}
	if saved.Failures == nil {
		saved.Failures = []Failure{}
	}
	if extra := len(saved.Failures) - maxFailures; extra > 0 {
		saved.Failures = saved.Failures[extra:]
	}
	return saved
}

// Snapshot returns a copy that later requests cannot change.
func (m *Memory) Snapshot() Record {
	m.mutex.Lock()
	defer m.mutex.Unlock()
	copied := m.record
	copied.Failures = append([]Failure{}, m.record.Failures...)
	return copied
}

// changed schedules one save for a burst of requests. Callers other than New hold
// the mutex.
func (m *Memory) changed() {
	if m.timer == nil {
		m.timer = time.AfterFunc(saveDelay, m.Save)
	}
}

// Save writes the record now. A failed write is ignored: the usual cause is a full
// disk, which the launcher measures itself.
func (m *Memory) Save() {
	m.writing.Lock()
	defer m.writing.Unlock()
	m.mutex.Lock()
	m.timer = nil
	data, err := json.Marshal(m.record)
	m.mutex.Unlock()
	if err != nil {
		return
	}
	temporary, err := os.CreateTemp(filepath.Dir(m.path), ".game_contact-*")
	if err != nil {
		return
	}
	_, err = temporary.Write(data)
	if closeErr := temporary.Close(); err == nil {
		err = closeErr
	}
	if err == nil {
		err = os.Rename(temporary.Name(), m.path)
	}
	if err != nil {
		os.Remove(temporary.Name())
	}
}

// Middleware watches game requests only. It never changes an answer, and a panic
// continues to the server's own recovery after it was noted.
func (m *Memory) Middleware() gin.HandlerFunc {
	return func(ctx *gin.Context) {
		api, file := gameRequest(ctx)
		if !api && !file {
			ctx.Next()
			return
		}
		started := m.now()
		defer func() {
			fault := recover()
			m.finish(ctx, file, m.now().Sub(started), fault)
			if fault != nil {
				panic(fault)
			}
		}()
		ctx.Next()
	}
}

// gameRequest tells the game's API calls and file downloads from the management
// pages, the readiness check and stray browser requests.
func gameRequest(ctx *gin.Context) (api, file bool) {
	path := ctx.Request.URL.Path
	switch ctx.Request.Method {
	case http.MethodPost:
		return path != "/webui" && !strings.HasPrefix(path, "/webui/"), false
	case http.MethodGet:
		return false, strings.HasPrefix(ctx.FullPath(), "/static")
	}
	return false, false
}

func (m *Memory) finish(ctx *gin.Context, file bool, elapsed time.Duration, fault any) {
	path, name, region := route(ctx), "", ""
	if file {
		name = safeName(strings.TrimPrefix(ctx.Param("fileName"), "/"))
	} else if ctx.FullPath() != "" {
		region = clientRegion(ctx.Query("l"))
	}
	status := ctx.Writer.Status()
	if fault != nil {
		status = http.StatusInternalServerError
	}
	reason := outcome(ctx, file, status, elapsed, fault)

	m.mutex.Lock()
	defer m.mutex.Unlock()
	at := m.now().UnixMilli()
	m.record.LastContactAt = at
	m.record.LastContactPath = path
	if region != "" {
		m.record.Region = region
	}
	switch {
	case !file && hungUp(fault):
		// The game was closed while it was still sending: nobody's fault, and no proof
		// that anything works either.
	case reason == "":
		m.record.LastSuccessAt = at
		// Only whether the request named an account matters, never which one.
		m.resolve(path, name, region, !file, ctx.Query("u") != "")
	default:
		m.add(Failure{At: at, Path: path, File: name, Status: status, Reason: reason, Region: region, Count: 1})
	}
	m.changed()
}

func (m *Memory) add(failure Failure) {
	failures := m.record.Failures
	if last := len(failures) - 1; last >= 0 {
		same := &failures[last]
		if !same.Resolved && same.Path == failure.Path && same.File == failure.File &&
			same.Reason == failure.Reason && same.Region == failure.Region {
			same.At, same.Status = failure.At, failure.Status
			same.Count++
			return
		}
	}
	failures = append(failures, failure)
	if extra := len(failures) - maxFailures; extra > 0 {
		failures = append([]Failure{}, failures[extra:]...)
	}
	m.record.Failures = failures
}

// resolve marks failures that this success disproves, so an old problem is not
// reported after it was fixed.
func (m *Memory) resolve(path, file, region string, api, account bool) {
	for index := range m.record.Failures {
		failure := &m.record.Failures[index]
		if failure.Resolved {
			continue
		}
		fixed := failure.Path == path && failure.File == file
		if api {
			switch failure.Reason {
			case WrongRegion, UnknownLanguage, WrongGame, Stopping:
				fixed = failure.Region == region
			case AccountMissing, AccountRefused, SessionReplaced, OutOfOrder:
				fixed = account
			}
		}
		failure.Resolved = fixed
	}
}

// outcome returns "" for a request the game could use.
func outcome(ctx *gin.Context, file bool, status int, elapsed time.Duration, fault any) Reason {
	if value, exists := ctx.Get(reasonKey); exists {
		return value.(Reason)
	}
	if fault != nil {
		return faultReason(fault, file)
	}
	if file {
		switch {
		case status == http.StatusOK || status == http.StatusPartialContent:
			if cutShort(ctx) {
				return FileCut
			}
			return ""
		case status == http.StatusNotModified:
			return ""
		case status == http.StatusNotFound || status == http.StatusBadRequest:
			return FileMissing
		}
		return FileSource
	}
	switch {
	case status == http.StatusOK && (elapsed >= GameTimeout || ctx.Request.Context().Err() != nil):
		// The second case is a phone that had paused this process: the answer itself
		// was quick, but the game had already hung up.
		return TooSlow
	case status == http.StatusOK:
		return ""
	case status == http.StatusNotFound && ctx.FullPath() == "":
		return Unsupported
	case status == http.StatusBadRequest && ctx.FullPath() == "/asset/getPackUrl":
		return FileSource // the source CDN setting was refused
	}
	return ServerError
}

// cutShort reports an answer that ended before its announced length. A game that
// closed the connection itself (it was closed, or the download was cancelled) is not
// a server problem.
func cutShort(ctx *gin.Context) bool {
	announced, err := strconv.ParseInt(ctx.Writer.Header().Get("Content-Length"), 10, 64)
	return err == nil && int64(max(ctx.Writer.Size(), 0)) < announced && ctx.Request.Context().Err() == nil
}

func hungUp(fault any) bool {
	err, _ := fault.(error)
	return errors.Is(err, io.ErrUnexpectedEOF) || errors.Is(err, syscall.ECONNRESET) || errors.Is(err, syscall.EPIPE)
}

// faultReason reads the error only to choose a fixed word; its text is not kept.
func faultReason(fault any, file bool) Reason {
	text := strings.ToLower(fmt.Sprint(fault))
	contains := func(parts ...string) bool {
		for _, part := range parts {
			if strings.Contains(text, part) {
				return true
			}
		}
		return false
	}
	err, _ := fault.(error)
	switch {
	case contains("disk is full", "no space left"):
		return DiskFull
	case contains("database is locked", "sqlite_busy"):
		return Busy
	case contains("disk image is malformed", "file is not a database"):
		return DataBroken
	case errors.Is(err, fs.ErrPermission):
		return StorageDenied
	case file && (errors.Is(err, fs.ErrNotExist) || contains("is not serving")):
		return FileMissing
	case file && contains("wrong requested range"):
		return FileBroken
	}
	return ServerError
}

// route is the matched route, or a plain-character copy of an unknown path.
func route(ctx *gin.Context) string {
	path := ctx.FullPath()
	if path == "" {
		path = ctx.Request.URL.Path
	}
	if cut := strings.IndexAny(path, "*:"); cut > 0 {
		path = strings.TrimSuffix(path[:cut], "/")
	}
	if name := safeName(path); name != "" {
		return name
	}
	return "?"
}

func safeName(value string) string {
	if len(value) > maxName {
		return ""
	}
	for _, letter := range value {
		if !(letter >= 'a' && letter <= 'z' || letter >= 'A' && letter <= 'Z' ||
			letter >= '0' && letter <= '9' || strings.ContainsRune("._-/", letter)) {
			return ""
		}
	}
	return value
}

// clientRegion follows the API handler, which treats a missing language as Japanese.
func clientRegion(language string) string {
	if language == "" || language == "ja" {
		return "jp"
	}
	return "gl"
}
