//go:build !unix

package nativepreview

import (
	"errors"
	"os"
)

func owns(os.FileInfo) bool { return false }

func ownedSingleLink(os.FileInfo) bool { return false }

func lockStockCatalog(string) (*os.File, error) {
	return nil, errors.New("private stock MV catalog requires native file locking")
}
