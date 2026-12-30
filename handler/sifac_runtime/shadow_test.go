package sifac_runtime

import (
	"path/filepath"
	"testing"
)

func TestStockShadow(t *testing.T) {
	root, get := server(t)
	for _, pair := range [][2]string{{"", "stock"}, {"sifac", "sifac"}, {"sifac\n", "stock"}, {"stock", "stock"}} {
		if pair[0] != "" {
			write(t, filepath.Dir(root), map[string]string{"sifas-mv-shadow": pair[0]})
		}
		r := get("/sifac/runtime/stock-shadow", "")
		if r.Code != 200 || r.Header().Get("Cache-Control") != "no-store" || r.Body.String() != pair[1] {
			t.Fatalf("mode %q: %d %q", pair[0], r.Code, r.Body.String())
		}
	}
}
