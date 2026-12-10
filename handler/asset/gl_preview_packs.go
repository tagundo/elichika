package asset

import (
	"bytes"
	"context"
	"crypto/sha256"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"time"

	"elichika/assetdata"
	"elichika/config"
	"elichika/log"

	"github.com/gin-gonic/gin"
)

func readGLPreviewBytes(reader io.Reader, pack assetdata.GLPreviewPack) ([]byte, error) {
	data := make([]byte, pack.Size)
	if _, err := io.ReadFull(reader, data); err != nil {
		return nil, err
	}
	if fmt.Sprintf("%x", sha256.Sum256(data)) != pack.SHA256 {
		return nil, fmt.Errorf("preview pack %s has an unexpected SHA-256", pack.Name)
	}
	return data, nil
}

func readGLPreviewFile(file string, offset int, pack assetdata.GLPreviewPack) ([]byte, error) {
	source, err := os.Open(file)
	if err != nil {
		return nil, err
	}
	defer source.Close()
	return readGLPreviewBytes(io.NewSectionReader(source, int64(offset), int64(pack.Size)), pack)
}

func downloadGLPreviewBytes(ctx context.Context, pack assetdata.GLPreviewPack, request *http.Request) ([]byte, error) {
	url, err := sourceCDNURL(*config.Conf.CdnServer, pack.Metapack, request)
	if err != nil {
		return nil, err
	}
	last := pack.Offset + pack.Size - 1
	res, err := cdnGetRangeWithContext(ctx, url, pack.Offset, last, request)
	if err != nil {
		return nil, err
	}
	defer res.Body.Close()
	switch res.StatusCode {
	case http.StatusPartialContent:
		expected := fmt.Sprintf("bytes %d-%d/%d", pack.Offset, last, pack.MetapackSize)
		if res.Header.Get("Content-Range") != expected || (res.ContentLength >= 0 && res.ContentLength != int64(pack.Size)) {
			return nil, fmt.Errorf("CDN returned an unexpected range for %s", pack.Metapack)
		}
	case http.StatusOK:
		// An upstream without Range support can still supply the original.
		if res.ContentLength >= 0 && res.ContentLength != int64(pack.MetapackSize) {
			return nil, fmt.Errorf("CDN returned an unexpected size for %s", pack.Metapack)
		}
		if _, err := io.CopyN(io.Discard, res.Body, int64(pack.Offset)); err != nil {
			return nil, err
		}
	default:
		return nil, fmt.Errorf("CDN returned %d for %s", res.StatusCode, pack.Metapack)
	}
	return readGLPreviewBytes(res.Body, pack)
}

func prepareGLPreviewPack(pack assetdata.GLPreviewPack, request *http.Request, cache bool) ([]byte, error) {
	return prepareGLPreviewPackContext(context.Background(), pack, request, cache)
}

func prepareGLPreviewPackContext(ctx context.Context, pack assetdata.GLPreviewPack, request *http.Request, cache bool) ([]byte, error) {
	lock := cacheLockFor(pack.Name)
	lock.Lock()
	defer lock.Unlock()
	if err := ctx.Err(); err != nil {
		return nil, err
	}
	if local, ok := localPath(pack.Name); ok {
		if data, err := readGLPreviewFile(local, 0, pack); err == nil {
			return data, nil
		}
	}
	var data []byte
	if local, ok := localPath(pack.Metapack); ok {
		data, _ = readGLPreviewFile(local, pack.Offset, pack)
	}
	if data == nil {
		var err error
		if data, err = downloadGLPreviewBytes(ctx, pack, request); err != nil {
			return nil, err
		}
	}
	if cache {
		if err := saveGLPreviewPack(packPath(pack.Name), data); err != nil {
			return data, err
		}
	}
	return data, nil
}

func saveGLPreviewPack(path string, data []byte) error {
	dir := filepath.Dir(path)
	if err := os.MkdirAll(dir, 0755); err != nil {
		return err
	}
	file, err := os.CreateTemp(dir, ".gl-preview-*")
	if err != nil {
		return err
	}
	defer os.Remove(file.Name())
	_, err = file.Write(data)
	closeErr := file.Close()
	if err != nil {
		return err
	}
	if closeErr != nil {
		return closeErr
	}
	return os.Rename(file.Name(), path)
}

func serveGLPreviewPack(ctx *gin.Context, pack assetdata.GLPreviewPack) {
	data, err := prepareGLPreviewPack(pack, ctx.Request, cacheEnabled())
	if err != nil {
		log.Printf("preview pack %s: %v\n", pack.Name, err)
		if data == nil {
			ctx.Status(http.StatusBadGateway)
			return
		}
	}
	ctx.Header("Content-Type", "application/octet-stream")
	http.ServeContent(ctx.Writer, ctx.Request, pack.Name, time.Time{}, bytes.NewReader(data))
}
