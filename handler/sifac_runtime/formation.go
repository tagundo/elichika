package sifac_runtime

import (
	"context"
	"database/sql"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"net/http"
	"net/url"
	"path/filepath"
	"strings"
	"time"

	"elichika/config"
	"elichika/router"
	"github.com/gin-gonic/gin"
)

// Slot ids are the game's tabs. Asset suffixes are in a different order.
var slots = [...]struct{ id, suffix int }{{1000702, 2}, {1000801, 1}, {1000601, 3}}

type selection struct {
	Live     int `json:"live"`
	Slot     int `json:"slot"`
	Stage    int `json:"stage"`
	Expected int `json:"expected"`
}
type assignment struct {
	Live   int    `json:"live"`
	Stages [3]int `json:"stages"`
}

var stale = errors.New("stage changed")
var invalid = errors.New("invalid SIFAC assignment")

func (r region) master() string {
	dir := config.GlMasterdataPath
	if r == "jp" {
		dir = config.JpMasterdataPath
	}
	return filepath.Join(dir, "masterdata.db")
}

func openMaster(path, mode string) (*sql.DB, error) {
	abs, err := filepath.Abs(path)
	if err != nil {
		return nil, err
	}
	u := url.URL{Scheme: "file", Path: filepath.ToSlash(abs)}
	opts := url.Values{"mode": {mode}, "_pragma": {"busy_timeout(1500)", "temp_store(MEMORY)"}}
	if mode != "ro" {
		opts.Set("_txlock", "immediate")
	}
	u.RawQuery = opts.Encode()
	return sql.Open("sqlite", u.String())
}

func stagePath(n int, path string) bool {
	return ((n > 0 && n <= 19 && n != 10) || (n >= 101 && n <= 112)) && strings.HasPrefix(path, fmt.Sprintf("sfbody_st%03d_", n))
}

func readStages(ctx context.Context, tx *sql.Tx, live int) (assignment, error) {
	a := assignment{Live: live}
	rows, err := tx.QueryContext(ctx, `SELECT v.live_stage_master_id,b.id,b.live_stage_master_id-1900000000,s.stage_model_asset_path
 FROM m_live_mv v JOIN m_live_3d_asset b ON b.id=v.live_3d_asset_master_id
 JOIN m_live_stage s ON s.id=b.live_stage_master_id JOIN _elichika_sifac_song t ON t.live_id=v.live_id
 WHERE v.live_id=? ORDER BY v.position`, live)
	if err != nil {
		return a, err
	}
	defer rows.Close()
	i := 0
	for rows.Next() {
		var slot, asset, n int
		var path string
		if err = rows.Scan(&slot, &asset, &n, &path); err != nil {
			return a, err
		}
		if i >= 3 || slot != slots[i].id || asset != live*100+slots[i].suffix || !stagePath(n, path) || (n >= 100) != (live >= 94000) {
			return a, invalid
		}
		a.Stages[i] = n
		i++
	}
	if err = rows.Err(); err != nil {
		return a, err
	}
	if i != 3 {
		return a, invalid
	}
	return a, nil
}

// Update the same master rows and recovery record as the management app.
// Never split a legacy shared asset while a client is using its catalog.
func change(ctx context.Context, path string, s selection) (assignment, error) {
	var empty assignment
	if s.Live < 93001 || s.Live >= 95000 {
		return empty, invalid
	}
	idx := -1
	for i, v := range slots {
		if s.Slot == v.id {
			idx = i
		}
	}
	readOnly := s.Slot == 0 && s.Stage == 0 && s.Expected == 0
	if !readOnly && (idx < 0 || s.Stage < 1 || s.Expected < 1 || (s.Stage >= 100) != (s.Live >= 94000)) {
		return empty, invalid
	}
	mode := "rw"
	if readOnly {
		mode = "ro"
	}
	db, err := openMaster(path, mode)
	if err != nil {
		return empty, err
	}
	defer db.Close()
	tx, err := db.BeginTx(ctx, nil)
	if err != nil {
		return empty, err
	}
	defer tx.Rollback()
	a, err := readStages(ctx, tx, s.Live)
	if err != nil {
		return empty, err
	}
	if readOnly || a.Stages[idx] == s.Stage {
		return a, nil
	}
	if a.Stages[idx] != s.Expected {
		return a, stale
	}
	var model, revision string
	if err = tx.QueryRowContext(ctx, "SELECT stage_model_asset_path FROM m_live_stage WHERE id=?", 1900000000+s.Stage).Scan(&model); err != nil || !stagePath(s.Stage, model) {
		return empty, invalid
	}
	if err = tx.QueryRowContext(ctx, "SELECT id FROM _elichika_sifac_bank").Scan(&revision); err != nil || len(revision) != 64 {
		return empty, invalid
	}
	res, err := tx.ExecContext(ctx, "UPDATE m_live_3d_asset SET live_stage_master_id=? WHERE id=? AND live_stage_master_id=?", 1900000000+s.Stage, s.Live*100+slots[idx].suffix, 1900000000+s.Expected)
	if err != nil {
		return empty, err
	}
	if n, err := res.RowsAffected(); err != nil || n != 1 {
		return empty, stale
	}
	a.Stages[idx] = s.Stage
	if _, err = tx.ExecContext(ctx, `CREATE TABLE IF NOT EXISTS _elichika_sifac_stage_choices_v1(live_id INTEGER PRIMARY KEY,revision TEXT NOT NULL,hall INTEGER NOT NULL,outdoor INTEGER NOT NULL,special INTEGER NOT NULL)`); err != nil {
		return empty, err
	}
	if _, err = tx.ExecContext(ctx, `INSERT INTO _elichika_sifac_stage_choices_v1(live_id,revision,hall,outdoor,special) VALUES(?,?,?,?,?) ON CONFLICT(live_id) DO UPDATE SET revision=excluded.revision,hall=excluded.hall,outdoor=excluded.outdoor,special=excluded.special`, s.Live, revision, a.Stages[0], a.Stages[1], a.Stages[2]); err != nil {
		return empty, err
	}
	check, err := readStages(ctx, tx, s.Live)
	if err != nil || check != a {
		return empty, invalid
	}
	return check, tx.Commit()
}

func (r region) formation(c *gin.Context) {
	q := c.Request
	ip, _, err := net.SplitHostPort(q.RemoteAddr)
	host, _, e := net.SplitHostPort(q.Host)
	if err != nil || e != nil || !net.ParseIP(ip).IsLoopback() || (!net.ParseIP(host).IsLoopback() && host != "localhost") || q.Header.Get("Origin") != "" || q.Header.Get("Sec-Fetch-Site") != "" || q.Header.Get("Forwarded") != "" || q.Header.Get("X-Forwarded-For") != "" || q.Header.Get("X-Elichika-Formation") != "1" || c.ContentType() != "application/json" {
		c.Status(http.StatusForbidden)
		return
	}
	var s selection
	decoder := json.NewDecoder(http.MaxBytesReader(c.Writer, q.Body, 512))
	decoder.DisallowUnknownFields()
	if decoder.Decode(&s) != nil || decoder.Decode(&struct{}{}) != io.EOF {
		c.Status(http.StatusBadRequest)
		return
	}
	ctx, cancel := context.WithTimeout(q.Context(), 3*time.Second)
	defer cancel()
	result, err := change(ctx, r.master(), s)
	c.Header("Cache-Control", "no-store")
	switch err {
	case nil:
		c.JSON(http.StatusOK, result)
	case stale:
		c.JSON(http.StatusConflict, result)
	case invalid:
		c.Status(http.StatusUnprocessableEntity)
	default:
		c.Status(http.StatusServiceUnavailable)
	}
}
func init() {
	for path, r := range map[string]region{"": "", "/jp": "jp"} {
		router.AddHandler("/sifac/runtime", "POST", path+"/formation", r.formation)
	}
}
