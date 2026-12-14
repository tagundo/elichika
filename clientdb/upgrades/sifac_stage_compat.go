package upgrades

import (
	"bytes"
	"compress/zlib"
	"crypto/sha256"
	"database/sql"
	"encoding/hex"
	"encoding/json"
	"io"
	"reflect"
	"strconv"
	"strings"
)

// A title, credit or revision edit may change the install receipt while every
// performance byte and binding stays the same. Only the two actual installations
// can prove this. A pack's list of supported predecessors alone cannot.
type stageQuery interface {
	QueryRow(string, ...any) *sql.Row
}

const stageSnapshotLimit = 2 << 20

type stageEvidence struct {
	catalog  map[string]any
	files    map[string]json.RawMessage
	revision int64
}

func readStageEvidence(db stageQuery, live int64, digest, state string) (stageEvidence, bool) {
	var raw []byte
	var files string
	var proof stageEvidence
	if len(digest) != 64 {
		return proof, false
	}
	err := db.QueryRow(`SELECT catalog,files,revision FROM main._elichika_mv_song_pack_install
        WHERE live_id=? AND digest=? AND state=? AND target='standalone'
        AND length(catalog)<=? AND length(files)<=?`, live, digest, state, stageSnapshotLimit, stageSnapshotLimit).
		Scan(&raw, &files, &proof.revision)
	if err != nil || proof.revision < 1 {
		return proof, false
	}
	r, err := zlib.NewReader(bytes.NewReader(raw))
	if err != nil {
		return proof, false
	}
	data, err := io.ReadAll(io.LimitReader(r, stageSnapshotLimit+1))
	r.Close()
	if err != nil || len(data) > stageSnapshotLimit {
		return proof, false
	}
	sum := sha256.Sum256(data)
	if hex.EncodeToString(sum[:]) != digest || !json.Valid(data) {
		return proof, false
	}
	d := json.NewDecoder(bytes.NewReader(data))
	d.UseNumber()
	if d.Decode(&proof.catalog) != nil || proof.catalog["format"] != "elichika.gl-mv-catalog-row-delta/1" {
		return proof, false
	}
	catalogs, _ := proof.catalog["catalogs"].(map[string]any)
	master, _ := catalogs["masterdata.db"].(map[string]any)
	entry, _ := master["_elichika_mv_studio_song"].(map[string]any)
	columns, _ := entry["columns"].([]any)
	rows, _ := entry["rows"].([]any)
	if len(rows) != 1 || len(catalogs) < 2 {
		return proof, false
	}
	pair, _ := rows[0].([]any)
	if len(pair) != 2 || pair[0] != nil {
		return proof, false
	}
	values, _ := pair[1].([]any)
	if len(columns) != len(values) {
		return proof, false
	}
	var id, revision bool
	for i, key := range columns {
		switch key {
		case "live_id":
			id = values[i] == json.Number(strconv.FormatInt(live, 10))
		case "revision":
			revision = values[i] == json.Number(strconv.FormatInt(proof.revision, 10))
			values[i] = nil
		case "title", "credit", "updated_at":
			values[i] = nil
		}
	}
	if !id || !revision || json.Unmarshal([]byte(files), &proof.files) != nil || len(proof.files) == 0 {
		return proof, false
	}
	// A review's filename contains the receipt. Its own size and hash must still agree.
	for path, desc := range proof.files {
		if strings.HasPrefix(path, "native-stage-review/") && strings.HasSuffix(path, "/"+digest+".json") {
			delete(proof.files, path)
			proof.files[strings.TrimSuffix(path, digest+".json")+"review.json"] = desc
		}
	}
	return proof, true
}

func stageMatchesReceipt(db stageQuery, live int64, base, current string) bool {
	if base == current {
		return true
	}
	old, ok := readStageEvidence(db, live, base, "predecessor")
	if !ok {
		return false
	}
	now, ok := readStageEvidence(db, live, current, "installed")
	return ok && now.revision > old.revision && reflect.DeepEqual(old.files, now.files) &&
		reflect.DeepEqual(old.catalog, now.catalog)
}
