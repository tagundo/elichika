package asset

import (
	"crypto/sha256"
	"fmt"
	"net/http"
	"net/http/httptest"
	"os"
	"sync/atomic"
	"testing"

	"elichika/assetdata"
	"elichika/config"
)

func TestGLPreviewUsesVerifiedRangeAndCachesOnlyTheSlice(t *testing.T) {
	isolatedPackLookup(t)
	const source = "prefix-preview-suffix"
	const preview = "preview"
	pack := assetdata.GLPreviewPack{
		Name: "tiny01", Metapack: "large1", Offset: 7, Size: len(preview),
		MetapackSize: len(source), SHA256: fmt.Sprintf("%x", sha256.Sum256([]byte(preview))),
	}
	var requests atomic.Int32
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		requests.Add(1)
		if r.URL.Path != "/static/"+pack.Metapack || r.Header.Get("Range") != "bytes=7-13" {
			t.Errorf("unexpected upstream request: %s %q", r.URL.Path, r.Header.Get("Range"))
		}
		w.Header().Set("Content-Range", "bytes 7-13/21")
		w.WriteHeader(http.StatusPartialContent)
		fmt.Fprint(w, preview)
	}))
	defer upstream.Close()
	cdn := upstream.URL + "/static"
	config.Conf.CdnServer = &cdn
	data, err := prepareGLPreviewPack(pack, nil, true)
	if err != nil || string(data) != preview {
		t.Fatalf("preview = %q, %v", data, err)
	}
	if _, err := os.Stat(packPath(pack.Metapack)); !os.IsNotExist(err) {
		t.Fatalf("download should only cache the preview, stat metapack: %v", err)
	}
	upstream.Close()
	if data, err := prepareGLPreviewPack(pack, nil, true); err != nil || string(data) != preview || requests.Load() != 1 {
		t.Fatalf("verified cached preview = %q, %v; requests %d", data, err, requests.Load())
	}
}

func TestGLPreviewRejectsDifferentBytesAndCanReadOriginalOffline(t *testing.T) {
	isolatedPackLookup(t)
	const preview = "preview"
	pack := assetdata.GLPreviewPack{
		Name: "tiny02", Metapack: "large2", Offset: 3, Size: len(preview), MetapackSize: 13,
		SHA256: fmt.Sprintf("%x", sha256.Sum256([]byte(preview))),
	}
	upstream := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Range", "bytes 3-9/13")
		w.WriteHeader(http.StatusPartialContent)
		fmt.Fprint(w, "damaged")
	}))
	defer upstream.Close()
	cdn := upstream.URL + "/static"
	config.Conf.CdnServer = &cdn
	if data, err := prepareGLPreviewPack(pack, nil, true); err == nil || data != nil {
		t.Fatalf("wrong bytes accepted: %q, %v", data, err)
	}
	if _, err := os.Stat(packPath(pack.Name)); !os.IsNotExist(err) {
		t.Fatalf("failed verification published a file: %v", err)
	}
	upstream.Close()
	writePack(t, packPath(pack.Metapack), "pre"+preview+"end")
	if data, err := prepareGLPreviewPack(pack, nil, false); err != nil || string(data) != preview {
		t.Fatalf("offline preview = %q, %v", data, err)
	}
}
