//go:build unix

package nativepreview

import (
	"os"
	"syscall"
)

func owns(info os.FileInfo) bool {
	status, ok := info.Sys().(*syscall.Stat_t)
	return ok && int(status.Uid) == os.Geteuid()
}

func ownedSingleLink(info os.FileInfo) bool {
	return owns(info) && info.Sys().(*syscall.Stat_t).Nlink == 1
}
