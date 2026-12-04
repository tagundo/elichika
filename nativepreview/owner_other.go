//go:build !unix

package nativepreview

import "os"

func owns(os.FileInfo) bool { return false }

func ownedSingleLink(os.FileInfo) bool { return false }
