package asset

import (
	"sort"

	"elichika/assetdata"
)

// ArchiveRequiredFiles resolves the same required original packs for the CLI and
// embedded hosts. Compact GL previews can be rebuilt from those originals.
func ArchiveRequiredFiles(scope assetdata.DownloadSelection) ([]string, error) {
	selected, err := SelectedDownloadFiles(scope)
	if err != nil {
		return nil, err
	}
	for name := range selected {
		if pack, compact := assetdata.FindGLPreviewPack(name); compact {
			selected[pack.Metapack] = struct{}{}
			delete(selected, name)
		}
	}
	names := make([]string, 0, len(selected))
	for name := range selected {
		names = append(names, name)
	}
	sort.Strings(names)
	return names, nil
}
