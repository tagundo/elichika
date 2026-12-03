//go:build elichika_inprocess

package iosbridge

import (
	"encoding/json"
	"errors"
	"io"

	"elichika/assetdata"
	"elichika/handler/asset"

	"golang.org/x/sys/unix"
)

func spoolArchiveRequired(dataRoot string, selection assetdata.DownloadSelection) (result managementResponse, err error) {
	names, err := asset.ArchiveRequiredFiles(selection)
	if err != nil {
		return result, err
	}
	body, err := json.Marshal(names)
	if err != nil {
		return result, err
	}
	if len(body) > 16*1024*1024 {
		return result, errors.New("the required Archive file list exceeded its size limit")
	}
	directory, err := openManagementDirectory(dataRoot, true)
	if err != nil {
		return result, err
	}
	defer directory.file.Close()
	file, name, err := createManagementResponse(directory)
	if err != nil {
		return result, err
	}
	defer func() {
		err = errors.Join(err, file.Close())
		if err != nil {
			_ = unix.Unlinkat(int(directory.file.Fd()), name, 0)
			result = managementResponse{}
		}
	}()
	if err = file.Chmod(0600); err != nil {
		return result, err
	}
	written, err := file.Write(body)
	if err != nil {
		return result, err
	}
	if written != len(body) {
		return result, io.ErrShortWrite
	}
	fileInfo, err := file.Stat()
	if err != nil {
		return result, err
	}
	directoryInfo, err := directory.file.Stat()
	if err != nil {
		return result, err
	}
	if !directory.visible() {
		return result, errors.New("the Archive file list spool was replaced before publication")
	}
	return managementResponse{BodyFile: file.Name(), BodyBytes: int64(written),
		spoolIdentity: &managementSpoolIdentity{directory: directoryInfo, file: fileInfo}}, nil
}
