//go:build !unix

package clientdb

import "os"

func lockClientCache(string) *os.File { return nil }
