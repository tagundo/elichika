package asset

import (
	"sort"
	"strings"

	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/log"
)

type archiveCompactPack struct {
	Name         string `json:"name"`
	Metapack     string `json:"metapack"`
	Offset       int    `json:"offset"`
	Size         int    `json:"size"`
	MetapackSize int    `json:"metapack_size"`
	SHA256       string `json:"sha256"`
}

// ArchiveRequirement keeps requested whole packs and verified preview ranges separate.
type ArchiveRequirement struct {
	Names   []string             `json:"names"`
	Compact []archiveCompactPack `json:"compact"`
}

// ArchiveRequired builds one verified pack plan for the desktop and embedded hosts.
func ArchiveRequired(scope assetdata.DownloadSelection) (*ArchiveRequirement, error) {
	selected, err := SelectedDownloadFiles(scope)
	if err != nil {
		return nil, err
	}
	removed, err := upgrades.PruneLegacyGLArchiveMetapacks(config.AssetPath, scope, selected,
		config.CdnPackDirectory(), config.StaticDataPath)
	if err != nil {
		log.Printf("Archive selection kept legacy GL metapacks: %v", err)
	} else if removed != 0 {
		log.Printf("Archive selection omitted %d unreferenced legacy GL metapacks.", removed)
	}
	return planArchiveRequirement(selected), nil
}

func planArchiveRequirement(selected map[string]struct{}) *ArchiveRequirement {
	plan := &ArchiveRequirement{Names: make([]string, 0, len(selected)), Compact: []archiveCompactPack{}}
	for name := range selected {
		if assetdata.IsSIFACStagePackName(name) || strings.HasPrefix(name, "mvstudio_") {
			continue // library stages and installed MVs are not in the SIFAS archive.org item
		}
		if pack, compact := assetdata.FindGLPreviewPack(name); compact {
			plan.Compact = append(plan.Compact, archiveCompactPack{
				Name: pack.Name, Metapack: pack.Metapack, Offset: pack.Offset,
				Size: pack.Size, MetapackSize: pack.MetapackSize, SHA256: pack.SHA256,
			})
		} else {
			plan.Names = append(plan.Names, name)
		}
	}
	sort.Strings(plan.Names)
	sort.Slice(plan.Compact, func(i, j int) bool { return plan.Compact[i].Name < plan.Compact[j].Name })
	return plan
}

// LegacyNames expands the preview ranges for older consumers of the CLI marker.
func (plan *ArchiveRequirement) LegacyNames() []string {
	names := append(make([]string, 0, len(plan.Names)+len(plan.Compact)), plan.Names...)
	seen := make(map[string]bool, len(plan.Compact))
	for _, pack := range plan.Compact {
		index := sort.SearchStrings(plan.Names, pack.Metapack)
		if !seen[pack.Metapack] && (index == len(plan.Names) || plan.Names[index] != pack.Metapack) {
			names = append(names, pack.Metapack)
			seen[pack.Metapack] = true
		}
	}
	sort.Strings(names)
	return names
}
