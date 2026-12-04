//go:build !embedded

package main

import (
	_ "embed"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"os/exec"
	"sort"
	"strconv"
	"strings"

	"elichika/assetdata"
	"elichika/clientdb/upgrades"
	"elichika/config"
	"elichika/handler/asset"
)

// The app adapters and standalone command share the same publication pin and
// verifier so a release cannot send them to different Archive snapshots.
//
//go:embed archive-hosted-catalog.json
var archivePin string

//go:embed archive_profile_download.py
var archiveProvider string

//go:embed archive_profile_download_bridge.py
var archiveBridge string

func archiveScope(args []string) (assetdata.DownloadSelection, bool, error) {
	missing := len(args) > 0 && args[len(args)-1] == "--missing"
	if missing {
		args = args[:len(args)-1]
	}
	fields := []string{"both", "both", "all"}
	if len(args) > len(fields) {
		return assetdata.DownloadSelection{}, false, fmt.Errorf("usage: download_archive [region] [platform] [language] [--missing]")
	}
	for index, arg := range args {
		if arg == "" || strings.HasPrefix(arg, "-") {
			return assetdata.DownloadSelection{}, false, fmt.Errorf("invalid Archive scope %q", arg)
		}
		fields[index] = arg
	}
	scope := assetdata.DownloadSelection{Region: assetdata.Region(fields[0]), Platform: assetdata.Platform(fields[1]), Language: assetdata.Language(fields[2])}
	return scope, missing, scope.Validate()
}

type archiveCompactPack struct {
	Name         string `json:"name"`
	Metapack     string `json:"metapack"`
	Offset       int    `json:"offset"`
	Size         int    `json:"size"`
	MetapackSize int    `json:"metapack_size"`
	SHA256       string `json:"sha256"`
}

type archiveRequirement struct {
	Names   []string             `json:"names"`
	Compact []archiveCompactPack `json:"compact"`
}

func archiveRequired(scope assetdata.DownloadSelection) (*archiveRequirement, error) {
	selected, err := asset.SelectedDownloadFiles(scope)
	if err != nil {
		return nil, err
	}
	removed, err := upgrades.PruneLegacyGLArchiveMetapacks(config.AssetPath, scope, selected,
		config.CdnPackDirectory(), config.StaticDataPath)
	if err != nil {
		fmt.Fprintf(os.Stderr, "Archive selection kept legacy GL metapacks: %v\n", err)
	} else if removed != 0 {
		fmt.Fprintf(os.Stderr, "Archive selection omitted %d unreferenced legacy GL metapacks.\n", removed)
	}
	return planArchiveRequirement(selected), nil
}

func planArchiveRequirement(selected map[string]struct{}) *archiveRequirement {
	plan := &archiveRequirement{Names: make([]string, 0, len(selected)), Compact: []archiveCompactPack{}}
	for name := range selected {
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

func (plan *archiveRequirement) legacyNames() []string {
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

func writeArchiveRequired(writer io.Writer, args []string) error {
	if len(args) != 3 {
		return fmt.Errorf("archive_required expects region, platform, and language")
	}
	scope, missing, err := archiveScope(args)
	if err != nil || missing {
		return fmt.Errorf("invalid required Archive scope")
	}
	plan, err := archiveRequired(scope)
	if err != nil {
		return err
	}
	body, err := json.Marshal(plan.legacyNames())
	if err != nil {
		return err
	}
	if _, err := fmt.Fprintf(writer, "ELICHIKA_ARCHIVE_REQUIRED=%s\n", body); err != nil || len(plan.Compact) == 0 {
		return err
	}
	body, err = json.Marshal(plan)
	if err != nil {
		return err
	}
	_, err = fmt.Fprintf(writer, "ELICHIKA_ARCHIVE_COMPACT_REQUIRED=%s\n", body)
	return err
}

func runArchiveDownload(args []string) error {
	scope, missing, err := archiveScope(args)
	if err != nil {
		return err
	}
	var plan *archiveRequirement
	if missing {
		plan, err = archiveRequired(scope)
		if err != nil {
			return err
		}
	}
	planJSON, err := json.Marshal(plan)
	if err != nil {
		return err
	}
	var python string
	for _, candidate := range []string{"python3", "python"} {
		if path, err := exec.LookPath(candidate); err == nil {
			python = path
			break
		}
	}
	if python == "" {
		return fmt.Errorf("install Python 3.10 or newer for the Archive download command")
	}
	entry := `import json, sys, types
def bundled_module(name, source):
    mod = types.ModuleType(name)
    sys.modules[name] = mod
    exec(compile(source, name + ".py", "exec"), mod.__dict__)
    return mod
provider = bundled_module("archive_profile_download", ` + strconv.Quote(archiveProvider) + `)
bridge = bundled_module("archive_profile_download_bridge", ` + strconv.Quote(archiveBridge) + `)
def progress(packet):
    phase = packet["stage"]
    if phase in ("files", "complete"):
        print(f'Archive {phase}: {packet["completed_files"]}/{packet["total_files"]} files'
              f' ({bridge.byte_label(packet["completed_bytes"])} / {bridge.byte_label(packet["total_bytes"])}),'
              f' {packet["reused_files"]} reused', flush=True)
try:
    source = bridge.source_from_json(` + strconv.Quote(archivePin) + `)
    packs, static, region, platform, language, workers = sys.argv[1:]
    provider.download(source, packs, static_packs=static, region=region, platform=platform,
                      language=language, workers=int(workers),
                      required_names=provider.decode_required_files(json.loads(` + strconv.Quote(string(planJSON)) + `)), progress=progress)
except provider.DownloadError as error:
    print(str(error), file=sys.stderr)
    sys.exit(1)
except KeyboardInterrupt:
    sys.exit(130)
`
	process := exec.Command(python, "-I", "-B", "-", config.CdnPackDirectory(), config.StaticDataPath,
		string(scope.Region), string(scope.Platform), string(scope.Language), strconv.Itoa(int(config.Conf.ArchiveWorkers())))
	process.Stdin = strings.NewReader(entry)
	process.Stdout, process.Stderr = os.Stdout, os.Stderr
	return process.Run()
}
