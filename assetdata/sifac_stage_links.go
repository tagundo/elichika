package assetdata

// SIFAC song x stage links: the step that sifac_stages.go reserves the "link" object for.
//
// A SIFAC MV is installed with its own ported stage (the song's .sifasmv). The same song built on
// another library stage (port_song with --stage, every gate passed) gives a stage bundle and a
// Timeline for that stage. A stage entry's link lists those builds, one entry per song:
//
//	{"format": "elichika.sifac-stage-link/1",
//	 "stage_sha256": the sha256 of the stage entry the songs were built for,
//	 "songs": [{"live_id": 93580,
//	            "base": sha256 of the song's own-stage install catalog (the MV install receipt digest),
//	            "gates": sha256 of the pair build's gates.json (every gate passed),
//	            "assets": [[table, asset_path, from_pack, from_size, sha256, size, [dependencies]], ...]}]}
//
// Each asset is one GL Android catalog row of the installed song: table "stage" (exactly one, the
// song's mvstage_ key) or "live_timeline" (its Timeline keys). from_pack/from_size are the song's own
// whole-file mvstudio_ pack; sha256/size are the pair build's pack for that row, published as the
// link file SIFACStageLinkPackName(stage, live, sha256) + ".bin" next to the stage file (same
// archive.org item and GitHub release); dependencies are the row's Android dependency keys in the
// pair build. clientdb/upgrades/sifac_stage_links.go swaps the rows at server start when the player
// chose the stage (webui/admin/sifac_stages.go) and swaps them back for the song's own stage.
//
// A link object without "format", or with another format, is left uninterpreted (schema 1). A link
// whose stage_sha256 is not the entry's sha256 was built for another version of the stage: it is
// stale and offers nothing until the pairs are built again. sifac_stage_links.py applies the same
// rules; tests/fixtures/sifac_stage_link_cases.json keeps the two identical.

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"regexp"
	"strconv"
	"strings"
	"unicode/utf8"
)

const (
	SIFACStageLinkFormat          = "elichika.sifac-stage-link/1"
	SIFACStageLinkMaxSongs        = 512
	SIFACStageLinkMaxAssets       = 8
	SIFACStageLinkMaxDependencies = 64
	SIFACStageLinkMaxKeyBytes     = 128
	// The song slots an MV file can install (mv_song_remove._LIVES).
	SIFACStageLinkMinLiveID = 93000
	SIFACStageLinkMaxLiveID = 200000
)

var (
	sifacLinkKeys     = []string{"format", "stage_sha256", "songs"}
	sifacLinkSongKeys = []string{"live_id", "base", "gates", "assets"}
	// The keys port_song gives a song's own rows (sifac_port_register): the stage model is
	// mvstage_<sha256 of the stage bundle and the song's live id>[:16] (one key per song), Timelines are
	// 8 hex digits. Stock keys never match.
	sifacLinkAssetKeys = map[string]*regexp.Regexp{
		"stage":         regexp.MustCompile(`^mvstage_[0-9a-f]{16}$`),
		"live_timeline": regexp.MustCompile(`^[0-9a-f]{8}$`),
	}
	sifacLinkManagedPack = regexp.MustCompile(`^mvstudio_[0-9a-f]{16}_[0-9a-f]{12}$`)
)

// SIFACStageLinkAsset is one catalog row a link swaps.
type SIFACStageLinkAsset struct {
	Table     string
	AssetPath string
	FromPack  string
	FromSize  int64
	// File is the link file in the stage's shape: ID, Source, Version and Platform of the stage entry;
	// PackName, File, Size and SHA256 of the file. handler/asset fetches and checks it like a stage file.
	File         SIFACStage
	Dependencies []string
}

// SIFACStageSongLink is one song's gate-passing build on a stage.
type SIFACStageSongLink struct {
	StageID string
	LiveID  int64
	Base    string
	Gates   string
	Assets  []SIFACStageLinkAsset
}

// SIFACStageLinkPackName names a link file. A link name always has a digit after the stage id, a
// stage file a "v", so the two never collide; both are in the reserved sifacstage_ namespace.
func SIFACStageLinkPackName(stageID string, liveID int64, sha256 string) string {
	if len(sha256) > 16 {
		sha256 = sha256[:16]
	}
	return sifacStagePrefix + stageID + "_" + strconv.FormatInt(liveID, 10) + "_" + sha256
}

// ParseSIFACStageLink interprets stage.Link. ok is false when the stage has no song link (no link,
// or a link object of another format). stale is true when the link was built for another version
// of the stage; songs is then nil. An error means the link claims this format and breaks its rules.
func ParseSIFACStageLink(stage SIFACStage) (songs []SIFACStageSongLink, ok, stale bool, err error) {
	if len(stage.Link) == 0 || string(stage.Link) == "null" {
		return nil, false, false, nil
	}
	var probe map[string]json.RawMessage
	if err := json.Unmarshal(stage.Link, &probe); err != nil {
		return nil, false, false, fmt.Errorf("link: %w", err)
	}
	// Map keys match exactly (only struct fields match case-insensitively); a format that is not a
	// string, or another string, leaves the object to the format that names it.
	var format string
	if raw, present := probe["format"]; !present || len(raw) == 0 || raw[0] != '"' ||
		json.Unmarshal(raw, &format) != nil || format != SIFACStageLinkFormat {
		return nil, false, false, nil
	}
	fields, err := strictJSONObject(stage.Link, sifacLinkKeys, nil)
	if err != nil {
		return nil, true, false, fmt.Errorf("link: %w", err)
	}
	built, err := strictJSONString(fields["stage_sha256"], "stage_sha256")
	if err != nil {
		return nil, true, false, fmt.Errorf("link: %w", err)
	}
	if !sifacStageSHA256Pattern.MatchString(built) {
		return nil, true, false, errors.New("link: stage_sha256 must be 64 lowercase hex digits")
	}
	songs, err = parseSIFACStageLinkSongs(stage, fields["songs"])
	if err != nil {
		return nil, true, false, fmt.Errorf("link: %w", err)
	}
	if built != stage.SHA256 {
		return nil, true, true, nil
	}
	return songs, true, false, nil
}

func parseSIFACStageLinkSongs(stage SIFACStage, raw json.RawMessage) ([]SIFACStageSongLink, error) {
	if len(raw) == 0 || raw[0] != '[' {
		return nil, errors.New("songs must be an array")
	}
	var entries []json.RawMessage
	if err := json.Unmarshal(raw, &entries); err != nil {
		return nil, fmt.Errorf("songs: %w", err)
	}
	if len(entries) == 0 || len(entries) > SIFACStageLinkMaxSongs {
		return nil, fmt.Errorf("songs must list 1 to %d songs", SIFACStageLinkMaxSongs)
	}
	songs := make([]SIFACStageSongLink, 0, len(entries))
	for index, entry := range entries {
		song, err := parseSIFACStageSongLink(stage, entry)
		if err != nil {
			return nil, fmt.Errorf("song %d: %w", index, err)
		}
		if index > 0 && song.LiveID <= songs[index-1].LiveID {
			return nil, fmt.Errorf("song %d: live_id %d is not after %d (sorted, once each)", index, song.LiveID, songs[index-1].LiveID)
		}
		songs = append(songs, song)
	}
	return songs, nil
}

func parseSIFACStageSongLink(stage SIFACStage, raw json.RawMessage) (SIFACStageSongLink, error) {
	song := SIFACStageSongLink{StageID: stage.ID}
	fields, err := strictJSONObject(raw, sifacLinkSongKeys, nil)
	if err != nil {
		return song, err
	}
	if song.LiveID, err = strictJSONInt(fields["live_id"], "live_id"); err != nil {
		return song, err
	}
	if song.LiveID < SIFACStageLinkMinLiveID || song.LiveID > SIFACStageLinkMaxLiveID {
		return song, fmt.Errorf("live_id %d is outside %d-%d", song.LiveID, SIFACStageLinkMinLiveID, SIFACStageLinkMaxLiveID)
	}
	for _, name := range []string{"base", "gates"} {
		value, err := strictJSONString(fields[name], name)
		if err != nil {
			return song, err
		}
		if !sifacStageSHA256Pattern.MatchString(value) {
			return song, fmt.Errorf("%s must be 64 lowercase hex digits", name)
		}
		if name == "base" {
			song.Base = value
		} else {
			song.Gates = value
		}
	}
	rawAssets := fields["assets"]
	if len(rawAssets) == 0 || rawAssets[0] != '[' {
		return song, errors.New("assets must be an array")
	}
	var assets []json.RawMessage
	if err := json.Unmarshal(rawAssets, &assets); err != nil {
		return song, fmt.Errorf("assets: %w", err)
	}
	if len(assets) == 0 || len(assets) > SIFACStageLinkMaxAssets {
		return song, fmt.Errorf("assets must list 1 to %d rows", SIFACStageLinkMaxAssets)
	}
	stages, files, froms := 0, map[string]bool{}, map[string]bool{}
	for index, rawAsset := range assets {
		asset, err := parseSIFACStageLinkAsset(stage, song.LiveID, rawAsset)
		if err != nil {
			return song, fmt.Errorf("asset %d: %w", index, err)
		}
		if index > 0 {
			previous := song.Assets[index-1]
			if asset.Table < previous.Table || asset.Table == previous.Table && asset.AssetPath <= previous.AssetPath {
				return song, fmt.Errorf("asset %d: rows must be sorted by table and asset_path, once each", index)
			}
		}
		if files[asset.File.SHA256] {
			return song, fmt.Errorf("asset %d: two rows name the same file", index)
		}
		if froms[asset.FromPack] {
			return song, fmt.Errorf("asset %d: two rows name the same from_pack", index)
		}
		files[asset.File.SHA256], froms[asset.FromPack] = true, true
		if asset.Table == "stage" {
			stages++
		}
		song.Assets = append(song.Assets, asset)
	}
	if stages != 1 {
		return song, fmt.Errorf("assets must hold exactly one stage row, not %d", stages)
	}
	return song, nil
}

func parseSIFACStageLinkAsset(stage SIFACStage, liveID int64, raw json.RawMessage) (SIFACStageLinkAsset, error) {
	var asset SIFACStageLinkAsset
	if len(raw) == 0 || raw[0] != '[' {
		return asset, errors.New("a row must be an array")
	}
	var items []json.RawMessage
	if err := json.Unmarshal(raw, &items); err != nil {
		return asset, err
	}
	if len(items) != 7 {
		return asset, errors.New("a row must be [table, asset_path, from_pack, from_size, sha256, size, dependencies]")
	}
	var err error
	if asset.Table, err = strictJSONString(items[0], "table"); err != nil {
		return asset, err
	}
	pattern, known := sifacLinkAssetKeys[asset.Table]
	if !known {
		return asset, fmt.Errorf("table %q is not stage or live_timeline", asset.Table)
	}
	if asset.AssetPath, err = strictJSONString(items[1], "asset_path"); err != nil {
		return asset, err
	}
	if !pattern.MatchString(asset.AssetPath) {
		return asset, fmt.Errorf("asset_path %q is not a song-owned %s key", asset.AssetPath, asset.Table)
	}
	if asset.FromPack, err = strictJSONString(items[2], "from_pack"); err != nil {
		return asset, err
	}
	if !sifacLinkManagedPack.MatchString(asset.FromPack) {
		return asset, fmt.Errorf("from_pack %q is not an installed MV pack name", asset.FromPack)
	}
	if asset.FromSize, err = strictJSONInt(items[3], "from_size"); err != nil {
		return asset, err
	}
	if asset.FromSize < 1 || asset.FromSize > SIFACStageMaxSize {
		return asset, fmt.Errorf("from_size %d is outside 1-%d", asset.FromSize, SIFACStageMaxSize)
	}
	sha, err := strictJSONString(items[4], "sha256")
	if err != nil {
		return asset, err
	}
	if !sifacStageSHA256Pattern.MatchString(sha) {
		return asset, errors.New("sha256 must be 64 lowercase hex digits")
	}
	size, err := strictJSONInt(items[5], "size")
	if err != nil {
		return asset, err
	}
	if size < 1 || size > SIFACStageMaxSize {
		return asset, fmt.Errorf("size %d is outside 1-%d", size, SIFACStageMaxSize)
	}
	name := SIFACStageLinkPackName(stage.ID, liveID, sha)
	asset.File = SIFACStage{ID: stage.ID, Source: stage.Source, Version: stage.Version, Platform: stage.Platform,
		PackName: name, File: name + ".bin", Size: size, SHA256: sha}
	if len(items[6]) == 0 || items[6][0] != '[' {
		return asset, errors.New("dependencies must be an array")
	}
	var dependencies []json.RawMessage
	if err := json.Unmarshal(items[6], &dependencies); err != nil {
		return asset, err
	}
	if len(dependencies) > SIFACStageLinkMaxDependencies {
		return asset, fmt.Errorf("more than %d dependencies", SIFACStageLinkMaxDependencies)
	}
	asset.Dependencies = make([]string, 0, len(dependencies))
	for index, rawDependency := range dependencies {
		dependency, err := strictJSONString(rawDependency, "dependency")
		if err != nil {
			return asset, err
		}
		if !validSIFACLinkKey(dependency) {
			return asset, fmt.Errorf("dependency %d is empty, longer than %d bytes or holds a control character", index, SIFACStageLinkMaxKeyBytes)
		}
		// Byte order is code point order for UTF-8, which is how Python sorts str.
		if index > 0 && dependency <= asset.Dependencies[index-1] {
			return asset, fmt.Errorf("dependency %d: dependencies must be sorted, once each", index)
		}
		asset.Dependencies = append(asset.Dependencies, dependency)
	}
	return asset, nil
}

func validSIFACLinkKey(key string) bool {
	if key == "" || len(key) > SIFACStageLinkMaxKeyBytes || !utf8.ValidString(key) {
		return false
	}
	return !strings.ContainsFunc(key, func(r rune) bool { return r < 0x20 || r == 0x7f })
}

// SIFACStageLinks is every song link that this library offers, by stage id then live id. Problems
// (a stage whose link breaks the rules, or a stale link) are returned as text, one per stage; the
// other stages are still offered.
func (l SIFACStageLibrary) SongLinks() (map[string][]SIFACStageSongLink, []string) {
	links := map[string][]SIFACStageSongLink{}
	var problems []string
	for _, stage := range l.Stages {
		songs, ok, stale, err := ParseSIFACStageLink(stage)
		switch {
		case err != nil:
			problems = append(problems, fmt.Sprintf("%s v%d: %v", stage.ID, stage.Version, err))
		case stale:
			problems = append(problems, fmt.Sprintf("%s v%d: the song links were built for another version of the stage; build the pairs again", stage.ID, stage.Version))
		case ok:
			links[stage.ID] = songs
		}
	}
	return links, problems
}

// FindSongLink returns the link of one song on one stage.
func (l SIFACStageLibrary) FindSongLink(stageID string, liveID int64) (SIFACStageSongLink, bool) {
	stage, found := l.Lookup(stageID)
	if !found {
		return SIFACStageSongLink{}, false
	}
	songs, ok, _, err := ParseSIFACStageLink(stage)
	if err != nil || !ok {
		return SIFACStageSongLink{}, false
	}
	for _, song := range songs {
		if song.LiveID == liveID {
			return song, true
		}
	}
	return SIFACStageSongLink{}, false
}

// FindFile returns the stage file or the current link file whose pack name is exactly packName.
func (l SIFACStageLibrary) FindFile(packName string) (SIFACStage, bool) {
	if stage, found := l.Find(packName); found {
		return stage, true
	}
	// sifacstage_<stage id>_<live id>_<sha16>
	rest, found := strings.CutPrefix(packName, sifacStagePrefix)
	if !found {
		return SIFACStage{}, false
	}
	stageID, _, found := strings.Cut(rest, "_")
	if !found {
		return SIFACStage{}, false
	}
	stage, found := l.Lookup(stageID)
	if !found {
		return SIFACStage{}, false
	}
	songs, ok, _, err := ParseSIFACStageLink(stage)
	if err != nil || !ok {
		return SIFACStage{}, false
	}
	for _, song := range songs {
		for _, asset := range song.Assets {
			if asset.File.PackName == packName {
				return asset.File, true
			}
		}
	}
	return SIFACStage{}, false
}

// FindSIFACStageFile looks packName up in the pinned manifest, stage files and link files.
func FindSIFACStageFile(packName string) (SIFACStage, bool) {
	return PinnedSIFACStageLibrary().FindFile(packName)
}

// CanonicalSIFACStageSongLink is the song's link entry in canonical JSON (sorted keys, compact):
// what the server records when it applies the link, so a changed link is noticed and rebound.
func CanonicalSIFACStageSongLink(song SIFACStageSongLink) string {
	assets := make([]any, 0, len(song.Assets))
	for _, asset := range song.Assets {
		dependencies := asset.Dependencies
		if dependencies == nil {
			dependencies = []string{}
		}
		assets = append(assets, []any{asset.Table, asset.AssetPath, asset.FromPack, asset.FromSize,
			asset.File.SHA256, asset.File.Size, dependencies, asset.File.PackName})
	}
	value := map[string]any{"stage": song.StageID, "live_id": song.LiveID, "base": song.Base, "gates": song.Gates, "assets": assets}
	var out bytes.Buffer
	encoder := json.NewEncoder(&out)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(value); err != nil {
		return ""
	}
	return strings.TrimSuffix(out.String(), "\n")
}
