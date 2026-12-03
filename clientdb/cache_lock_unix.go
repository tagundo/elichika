//go:build unix

package clientdb

import (
	"os"
	"path/filepath"

	"golang.org/x/sys/unix"
)

func lockClientCache(root string) *os.File {
	if err := os.MkdirAll(root, 0755); err != nil {
		return nil
	}
	path := filepath.Join(filepath.Dir(filepath.Clean(root)), ".client-db-cache.lock")
	fd, err := unix.Open(path, unix.O_CREAT|unix.O_RDWR|unix.O_CLOEXEC|unix.O_NOFOLLOW|unix.O_NONBLOCK, 0600)
	if err != nil {
		return nil
	}
	file := os.NewFile(uintptr(fd), path)
	info, err := file.Stat()
	if err == nil && info.Mode().IsRegular() {
		for {
			err = unix.Flock(fd, unix.LOCK_EX)
			if err == nil {
				return file
			}
			if err != unix.EINTR {
				break
			}
		}
	}
	file.Close()
	return nil
}
