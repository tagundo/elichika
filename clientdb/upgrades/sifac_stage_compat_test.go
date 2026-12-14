package upgrades

import (
	"bytes"
	"compress/zlib"
	"fmt"
	"path/filepath"
	"testing"
)

func TestSIFACStageMetadataCompatibility(t *testing.T) {
	for _, row := range []struct {
		name, binding, files, state string
		allowed                     bool
	}{
		{"retitle", "unchanged", "same", "predecessor", true},
		{"changed timeline", "changed", "same", "predecessor", false},
		{"changed bytes", "unchanged", "other", "predecessor", false},
		{"no installation evidence", "unchanged", "", "predecessor", false},
		{"interrupted", "unchanged", "same", "pending", false},
	} {
		t.Run(row.name, func(t *testing.T) {
			dir := sifacTestInstall(t)
			db, err := openExisting(filepath.Join(dir, "masterdata.db"))
			if err != nil {
				t.Fatal(err)
			}
			defer db.Close()
			_, err = db.Exec("CREATE TABLE _elichika_mv_song_pack_install (live_id INTEGER, digest TEXT, state TEXT, target TEXT, revision INTEGER, catalog BLOB, files TEXT)")
			if err != nil {
				t.Fatal(err)
			}
			put := func(rev int, binding, files, state string) string {
				text := fmt.Sprintf(`{"format":"elichika.gl-mv-catalog-row-delta/1","catalogs":{"masterdata.db":{"_elichika_mv_studio_song":{"columns":["live_id","title","revision"],"rows":[[null,[93580,"Title %d",%d]]]}},"asset_a_en.db":{"binding":"%s"}}}`, rev, rev, binding)
				var buf bytes.Buffer
				z := zlib.NewWriter(&buf)
				if _, err := z.Write([]byte(text)); err != nil {
					t.Fatal(err)
				}
				if err := z.Close(); err != nil {
					t.Fatal(err)
				}
				digest := sifacTestSHA(text)
				f := "{}"
				if files != "" {
					f = fmt.Sprintf(`{"static/%s":[12,"%s"]}`, linkTestStage, sifacTestSHA(files))
				}
				if _, err := db.Exec("INSERT INTO _elichika_mv_song_pack_install VALUES(93580,?,?,'standalone',?,?,?)", digest, state, rev, buf.Bytes(), f); err != nil {
					t.Fatal(err)
				}
				return digest
			}
			prev := put(1, "unchanged", row.files, row.state)
			target := put(2, row.binding, "same", "installed")
			if _, err := db.Exec("UPDATE _elichika_mv_song_pack_receipt SET digest=? WHERE live_id=93580", target); err != nil {
				t.Fatal(err)
			}
			library := sifacTestLibrary(t, sifacTestStage(t, "st004", []sifacTestSong{sifacTestPair("st004", prev, false)}, false))
			offers, _, err := SIFACStageOffers(dir, library)
			if err != nil || len(offers) != 1 || (len(offers[0].Stages) > 0) != row.allowed {
				t.Fatalf("offers %+v %v", offers, err)
			}
			result, err := SIFACStageLinks(dir, sifacTestChoose(t, dir, SIFACStageChoices{linkTestLive: "st004"}), library)
			if err != nil || (result.Applied == 1) != row.allowed {
				t.Fatalf("applied %+v %v", result, err)
			}
			if _, err := db.Exec("UPDATE _elichika_mv_song_pack_install SET catalog=x'0102'"); err != nil {
				t.Fatal(err)
			}
			if stageMatchesReceipt(db, 93580, prev, target) {
				t.Fatal("corrupt evidence accepted")
			}
		})
	}
}
