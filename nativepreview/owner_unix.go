//go:build unix

package nativepreview

import (
	"errors"
	"os"
	"syscall"

	"golang.org/x/sys/unix"
)

func owns(info os.FileInfo) bool {
	status, ok := info.Sys().(*syscall.Stat_t)
	return ok && int(status.Uid) == os.Geteuid()
}

func ownedSingleLink(info os.FileInfo) bool {
	return owns(info) && info.Sys().(*syscall.Stat_t).Nlink == 1
}

func lockStockCatalog(path string) (*os.File, error) {
	file, err := os.OpenFile(path, os.O_RDONLY|unix.O_NOFOLLOW, 0)
	if err != nil {
		return nil, err
	}
	info, err := file.Stat()
	if err != nil || !info.Mode().IsRegular() || info.Mode().Perm() != 0600 || !ownedSingleLink(info) {
		file.Close()
		return nil, errors.New("invalid private stock MV catalog lease")
	}
	// Android's FileChannel uses POSIX record locks. Keep the app's generation
	// readable until this process exits, including while it drains a request.
	lock := unix.Flock_t{Type: unix.F_RDLCK, Whence: unix.SEEK_SET}
	if err := unix.FcntlFlock(file.Fd(), unix.F_SETLK, &lock); err != nil {
		file.Close()
		return nil, err
	}
	return file, nil
}
