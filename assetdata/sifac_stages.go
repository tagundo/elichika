package assetdata

// SIFAC stage library: converted SIFAC stage packs are separate data, one file per stage, each with
// its own version. They never ship inside an app. The list of stages, with each file's exact size and
// SHA-256, is pinned in sifac_stage_library.json and embedded into the binary: nothing at runtime
// reads a manifest from disk, config or the network. handler/asset serves and fetches the files.
//
// Every pack name that starts with "sifacstage_" (in any letter case, or any spelling that a
// case-folding filesystem stores as the same name; see IsSIFACStagePackName) belongs to this
// feature and is never handed to the original-game CDN code, whether or not the manifest lists it.
//
// Contract for the song x stage link step (not implemented here):
//   - Read stages through FindSIFACStage/Lookup (Go) or sifac_stage_library.load_manifest()
//     (Python); never hard-code a pack name. The "link" object is reserved for that step and is
//     not interpreted by schema 1.
//   - Name sifacstage_ packs only in GL Android catalogs, as whole files (metapack_name NULL).
//     No pack may use a sifacstage_ name as its metapack: getPackUrl, /static_map and
//     /static_virtual refuse such a row. iOS catalogs keep the donor's stock pack: stage packs
//     are Android Unity bundles.
//   - When a stage gets a new version, rebind every catalog row to the new pack_name and size
//     before the server serves requests. Older names stay fetchable only while a build lists them.
//   - Python tools that fetch catalog names from the CDN (llas_asset_extractor and the costume CDN
//     tools) must skip sifacstage_ names once a catalog can contain them.

import (
	"bytes"
	_ "embed"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"regexp"
	"strconv"
	"strings"
	"sync"
	"unicode"
	"unicode/utf8"

	"elichika/log"
)

//go:embed sifac_stage_library.json
var sifacStageLibraryJSON []byte

const (
	SIFACStageManifestSchema = 1
	SIFACStageMaxSize        = 256 << 20
	SIFACStageMaxStages      = 512
	SIFACStageMaxVersion     = 999999
	// The reserved link object is measured in its canonical form: the UTF-8 length of Python's
	// json.dumps(link, separators=(",", ":"), ensure_ascii=False), which reservedJSONSize computes
	// from the decoded values. Escapes, number spellings and whitespace in the source do not
	// count, so Go and sifac_stage_library.py accept exactly the same manifests.
	SIFACStageMaxLinkBytes = 64 << 10
	SIFACStageMaxLinkDepth = 32
	// A stage thumbnail (one PNG picture, qa/native-mv/server/sifac_stage_thumbnail.py) is published
	// next to the stage file and pinned like it; the admin page (SIFAC stages) shows it.
	SIFACStageMaxThumbnailSize = 4 << 20
	sifacStagePrefix           = "sifacstage_"
)

var (
	// The archive.org identifier rule of tools/archive_inventory, which creates and adopts items.
	sifacArchiveItemPattern = regexp.MustCompile(`^[a-z0-9][a-z0-9_.-]{4,79}$`)
	// The elichikasession ownership marker of the archive.org item: 16 random bytes in hex.
	sifacArchiveSessionPattern = regexp.MustCompile(`^[0-9a-f]{32}$`)
	sifacReleaseTagPattern     = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9._-]{0,99}$`)
	sifacStageIDPattern        = regexp.MustCompile(`^st[0-9]{3,4}$`)
	sifacStageSourcePattern    = regexp.MustCompile(`^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$`)
	sifacStageSHA256Pattern    = regexp.MustCompile(`^[0-9a-f]{64}$`)

	sifacLibraryKeys = []string{"schema", "archive_item", "archive_session", "github_release_tag", "stages"}
	sifacStageKeys   = []string{"id", "source", "version", "platform", "pack_name", "file", "size", "sha256"}
	sifacThumbKeys   = []string{"file", "size", "sha256"}
)

type SIFACStage struct {
	ID       string          `json:"id"`
	Source   string          `json:"source"`
	Version  int             `json:"version"`
	Platform string          `json:"platform"`
	PackName string          `json:"pack_name"`
	File     string          `json:"file"`
	Size     int64           `json:"size"`
	SHA256   string          `json:"sha256"`
	Link     json.RawMessage `json:"link,omitempty"`
	// Thumbnail is the stage's pinned picture, or nil.
	Thumbnail *SIFACStageThumbnail `json:"thumbnail,omitempty"`
}

// SIFACStageThumbnail pins a stage's thumbnail: SIFACStageThumbnailName(id, SHA256) + ".png".
type SIFACStageThumbnail struct {
	File   string `json:"file"`
	Size   int64  `json:"size"`
	SHA256 string `json:"sha256"`
}

// SIFACStageThumbnailName is a thumbnail's name in the stage namespace, without the ".png".
func SIFACStageThumbnailName(id, sha256 string) string {
	if len(sha256) > 16 {
		sha256 = sha256[:16]
	}
	return sifacStagePrefix + id + "_thumb_" + sha256
}

// ThumbnailFile is the stage's thumbnail in the shape of a stage entry (ID, Source, Version and
// Platform of the stage; PackName, File, Size and SHA256 of the picture), so handler/asset fetches,
// checks and stores it like a stage file. ok is false when the stage has no thumbnail.
func (s SIFACStage) ThumbnailFile() (file SIFACStage, ok bool) {
	if s.Thumbnail == nil {
		return SIFACStage{}, false
	}
	return SIFACStage{ID: s.ID, Source: s.Source, Version: s.Version, Platform: s.Platform,
		PackName: SIFACStageThumbnailName(s.ID, s.Thumbnail.SHA256), File: s.Thumbnail.File,
		Size: s.Thumbnail.Size, SHA256: s.Thumbnail.SHA256}, true
}

type SIFACStageLibrary struct {
	Schema      int    `json:"schema"`
	ArchiveItem string `json:"archive_item"`
	// ArchiveSession is the elichikasession marker that sifac_stage_library.py prints into every
	// archive.org upload of the item. It is required with ArchiveItem, so the upload workflow can
	// recognize the maintainer's item by identifier, elichikaaccount and this pinned value.
	ArchiveSession   string       `json:"archive_session"`
	GitHubReleaseTag string       `json:"github_release_tag"`
	LocalOnly        bool         `json:"local_only,omitempty"`
	Stages           []SIFACStage `json:"stages"`
}

// SIFACStagePackName derives the served pack name. A new version always gets a new name, because
// the game checks packs by name and size only and skips names it already has.
func SIFACStagePackName(id string, version int, sha256 string) string {
	if len(sha256) > 16 {
		sha256 = sha256[:16]
	}
	return sifacStagePrefix + id + "_v" + strconv.Itoa(version) + "_" + sha256
}

// ValidSIFACStageID reports whether id has the manifest's stage-id form (st011, st101, ...).
func ValidSIFACStageID(id string) bool { return sifacStageIDPattern.MatchString(id) }

// IsSIFACStagePackName reports whether name is in the reserved namespace. It is deliberately broad,
// so no alias of a stage file reaches the CDN code. Android 11+ shared storage on ext4/f2fs uses
// Linux casefold, which compares names after full case folding (CaseFolding.txt C+F) with every
// Default_Ignorable_Code_Point dropped. So the prefix matches in any letter case, with simple folds
// such as U+017F long s, with the ligatures U+FB05 and U+FB06 for "st", and with default-ignorable
// code points (U+115F, U+1160, U+3164 and U+FFA0 are letters that validAssetPath accepts) anywhere
// in it. It also matches U+0131 dotless i, which Linux casefold does not fold (that folding is
// Turkic-only): harmless over-breadth.
func IsSIFACStagePackName(name string) bool {
	want := sifacStagePrefix
	for _, got := range name {
		if want == "" {
			break
		}
		if sifacDefaultIgnorable(got) {
			continue
		}
		if folded, ok := sifacFullCaseFolds[got]; ok {
			if !strings.HasPrefix(want, folded) {
				return false
			}
			want = want[len(folded):]
			continue
		}
		next, size := utf8.DecodeRuneInString(want)
		if !sameLetterIgnoringCase(got, next) {
			return false
		}
		want = want[size:]
	}
	return want == ""
}

// sifacFullCaseFolds lists every letter whose full case folding (status F) is more than one rune,
// all of them ASCII letters of sifacStagePrefix. Only "st" occurs in the prefix today; the others
// keep the check exact if the prefix ever changes.
var sifacFullCaseFolds = map[rune]string{
	'ß': "ss", 'ẞ': "ss", 'ﬀ': "ff", 'ﬁ': "fi", 'ﬃ': "ffi", 'ﬅ': "st", 'ﬆ': "st",
}

// sifacDefaultIgnorable covers Default_Ignorable_Code_Point, which Linux casefold drops: the
// property is Other_Default_Ignorable_Code_Point plus format characters (Cf) and variation
// selectors, minus a few Cf characters. Including those few only makes the namespace broader.
func sifacDefaultIgnorable(r rune) bool {
	return unicode.In(r, unicode.Other_Default_Ignorable_Code_Point, unicode.Cf, unicode.Variation_Selector)
}

func sameLetterIgnoringCase(got, want rune) bool {
	if got == want || unicode.ToUpper(got) == unicode.ToUpper(want) || unicode.ToLower(got) == unicode.ToLower(want) {
		return true
	}
	for folded := unicode.SimpleFold(got); folded != got; folded = unicode.SimpleFold(folded) {
		if folded == want {
			return true
		}
	}
	return false
}

// Find returns the stage whose current pack_name is exactly packName.
func (l SIFACStageLibrary) Find(packName string) (SIFACStage, bool) {
	for _, stage := range l.Stages {
		if stage.PackName == packName {
			return stage, true
		}
	}
	return SIFACStage{}, false
}

// Lookup returns the stage with the given id.
func (l SIFACStageLibrary) Lookup(id string) (SIFACStage, bool) {
	for _, stage := range l.Stages {
		if stage.ID == id {
			return stage, true
		}
	}
	return SIFACStage{}, false
}

var (
	pinnedSIFACStageLibrary     SIFACStageLibrary
	pinnedSIFACStageLibraryOnce sync.Once
)

// PinnedSIFACStageLibrary returns the manifest embedded in this build. An invalid manifest is logged
// and treated as empty, so a server that does not use stages still starts; CI fails on it instead.
func PinnedSIFACStageLibrary() SIFACStageLibrary {
	pinnedSIFACStageLibraryOnce.Do(func() {
		library, err := ParseSIFACStageLibrary(sifacStageLibraryJSON)
		if err != nil {
			log.Printf("sifac stage library: invalid pinned manifest: %v\n", err)
			library = SIFACStageLibrary{Schema: SIFACStageManifestSchema}
		}
		pinnedSIFACStageLibrary = library
	})
	return pinnedSIFACStageLibrary
}

// FindSIFACStage looks packName up in the pinned manifest.
func FindSIFACStage(packName string) (SIFACStage, bool) {
	return PinnedSIFACStageLibrary().Find(packName)
}

// ParseSIFACStageLibrary decodes and validates a manifest. sifac_stage_library.py validate() applies
// the same rules; tests/fixtures/sifac_stage_library_cases.json keeps the two identical.
func ParseSIFACStageLibrary(data []byte) (SIFACStageLibrary, error) {
	var library SIFACStageLibrary
	if !utf8.Valid(data) {
		return library, errors.New("manifest is not valid UTF-8")
	}
	if bytes.HasPrefix(data, []byte("\xef\xbb\xbf")) {
		return library, errors.New("manifest starts with a byte order mark")
	}
	fields, err := strictJSONObject(data, sifacLibraryKeys, []string{"local_only"})
	if err != nil {
		return library, err
	}
	schema, err := strictJSONInt(fields["schema"], "schema")
	if err != nil {
		return library, err
	}
	if schema != SIFACStageManifestSchema {
		return library, fmt.Errorf("unsupported schema %d", schema)
	}
	library.Schema = SIFACStageManifestSchema
	if library.ArchiveItem, err = strictJSONString(fields["archive_item"], "archive_item"); err != nil {
		return library, err
	}
	if library.ArchiveItem != "" && (!sifacArchiveItemPattern.MatchString(library.ArchiveItem) || strings.Contains(library.ArchiveItem, "..")) {
		return library, fmt.Errorf("invalid archive_item %q", library.ArchiveItem)
	}
	if library.ArchiveSession, err = strictJSONString(fields["archive_session"], "archive_session"); err != nil {
		return library, err
	}
	if library.ArchiveSession != "" && !sifacArchiveSessionPattern.MatchString(library.ArchiveSession) {
		return library, errors.New("archive_session must be 32 lowercase hex digits")
	}
	if library.ArchiveItem != "" && library.ArchiveSession == "" {
		return library, errors.New("archive_item is set but archive_session is empty")
	}
	if library.GitHubReleaseTag, err = strictJSONString(fields["github_release_tag"], "github_release_tag"); err != nil {
		return library, err
	}
	if library.GitHubReleaseTag != "" && (!sifacReleaseTagPattern.MatchString(library.GitHubReleaseTag) || strings.Contains(library.GitHubReleaseTag, "..")) {
		return library, fmt.Errorf("invalid github_release_tag %q", library.GitHubReleaseTag)
	}
	// A v* tag starts the APK and Docker release workflows (android.yml, docker.yml).
	if strings.HasPrefix(library.GitHubReleaseTag, "v") || strings.HasPrefix(library.GitHubReleaseTag, "V") {
		return library, fmt.Errorf("github_release_tag %q starts with v, which starts the app release workflows", library.GitHubReleaseTag)
	}
	rawStages := fields["stages"]
	if len(rawStages) == 0 || rawStages[0] != '[' {
		return library, errors.New("stages must be an array")
	}
	var entries []json.RawMessage
	if err := json.Unmarshal(rawStages, &entries); err != nil {
		return library, fmt.Errorf("stages: %w", err)
	}
	if len(entries) > SIFACStageMaxStages {
		return library, fmt.Errorf("too many stages (%d, at most %d)", len(entries), SIFACStageMaxStages)
	}
	if raw, ok := fields["local_only"]; ok {
		if string(raw) != "true" || library.ArchiveItem != "" || library.GitHubReleaseTag != "" || library.ArchiveSession != "" {
			return library, errors.New("local_only must be true with no remote hosts or archive session")
		}
		library.LocalOnly = true
	}
	if !library.LocalOnly && len(entries) != 0 && library.ArchiveItem == "" && library.GitHubReleaseTag == "" {
		return library, errors.New("stages are listed but neither archive_item nor github_release_tag is set")
	}
	library.Stages = make([]SIFACStage, 0, len(entries))
	ids, sources := map[string]bool{}, map[string]bool{}
	for index, entry := range entries {
		stage, err := parseSIFACStage(entry)
		if err != nil {
			return library, fmt.Errorf("stage %d: %w", index, err)
		}
		if ids[stage.ID] {
			return library, fmt.Errorf("duplicate stage id %q", stage.ID)
		}
		if sources[stage.Source] {
			return library, fmt.Errorf("duplicate stage source %q", stage.Source)
		}
		ids[stage.ID], sources[stage.Source] = true, true
		library.Stages = append(library.Stages, stage)
	}
	return library, nil
}

func parseSIFACStage(raw json.RawMessage) (SIFACStage, error) {
	var stage SIFACStage
	fields, err := strictJSONObject(raw, sifacStageKeys, []string{"link", "thumbnail"})
	if err != nil {
		return stage, err
	}
	if stage.ID, err = strictJSONString(fields["id"], "id"); err != nil {
		return stage, err
	}
	if !ValidSIFACStageID(stage.ID) {
		return stage, fmt.Errorf("invalid id %q", stage.ID)
	}
	if stage.Source, err = strictJSONString(fields["source"], "source"); err != nil {
		return stage, err
	}
	if !sifacStageSourcePattern.MatchString(stage.Source) {
		return stage, fmt.Errorf("invalid source %q", stage.Source)
	}
	version, err := strictJSONInt(fields["version"], "version")
	if err != nil {
		return stage, err
	}
	if version < 1 || version > SIFACStageMaxVersion {
		return stage, fmt.Errorf("version %d is outside 1-%d", version, SIFACStageMaxVersion)
	}
	stage.Version = int(version)
	if stage.Platform, err = strictJSONString(fields["platform"], "platform"); err != nil {
		return stage, err
	}
	if stage.Platform != "android" {
		return stage, fmt.Errorf("unsupported platform %q", stage.Platform)
	}
	if stage.Size, err = strictJSONInt(fields["size"], "size"); err != nil {
		return stage, err
	}
	if stage.Size < 1 || stage.Size > SIFACStageMaxSize {
		return stage, fmt.Errorf("size %d is outside 1-%d", stage.Size, SIFACStageMaxSize)
	}
	if stage.SHA256, err = strictJSONString(fields["sha256"], "sha256"); err != nil {
		return stage, err
	}
	if !sifacStageSHA256Pattern.MatchString(stage.SHA256) {
		return stage, errors.New("sha256 must be 64 lowercase hex digits")
	}
	if stage.PackName, err = strictJSONString(fields["pack_name"], "pack_name"); err != nil {
		return stage, err
	}
	if want := SIFACStagePackName(stage.ID, stage.Version, stage.SHA256); stage.PackName != want {
		return stage, fmt.Errorf("pack_name %q must be %q", stage.PackName, want)
	}
	if stage.File, err = strictJSONString(fields["file"], "file"); err != nil {
		return stage, err
	}
	if stage.File != stage.PackName+".bin" {
		return stage, fmt.Errorf("file %q must be %q", stage.File, stage.PackName+".bin")
	}
	if link, present := fields["link"]; present && string(link) != "null" {
		if link[0] != '{' {
			return stage, errors.New("link must be an object or null")
		}
		var compact bytes.Buffer
		if err := json.Compact(&compact, link); err != nil {
			return stage, fmt.Errorf("link: %w", err)
		}
		size, err := checkReservedJSON(compact.Bytes())
		if err != nil {
			return stage, fmt.Errorf("link: %w", err)
		}
		if size > SIFACStageMaxLinkBytes {
			return stage, fmt.Errorf("link is larger than %d bytes", SIFACStageMaxLinkBytes)
		}
		stage.Link = json.RawMessage(compact.Bytes())
	}
	if raw, present := fields["thumbnail"]; present && string(raw) != "null" {
		thumbnail, err := parseSIFACStageThumbnail(stage.ID, raw)
		if err != nil {
			return stage, fmt.Errorf("thumbnail: %w", err)
		}
		stage.Thumbnail = &thumbnail
	}
	return stage, nil
}

func parseSIFACStageThumbnail(id string, raw json.RawMessage) (SIFACStageThumbnail, error) {
	var thumbnail SIFACStageThumbnail
	fields, err := strictJSONObject(raw, sifacThumbKeys, nil)
	if err != nil {
		return thumbnail, err
	}
	if thumbnail.Size, err = strictJSONInt(fields["size"], "size"); err != nil {
		return thumbnail, err
	}
	if thumbnail.Size < 1 || thumbnail.Size > SIFACStageMaxThumbnailSize {
		return thumbnail, fmt.Errorf("size %d is outside 1-%d", thumbnail.Size, SIFACStageMaxThumbnailSize)
	}
	if thumbnail.SHA256, err = strictJSONString(fields["sha256"], "sha256"); err != nil {
		return thumbnail, err
	}
	if !sifacStageSHA256Pattern.MatchString(thumbnail.SHA256) {
		return thumbnail, errors.New("sha256 must be 64 lowercase hex digits")
	}
	if thumbnail.File, err = strictJSONString(fields["file"], "file"); err != nil {
		return thumbnail, err
	}
	if want := SIFACStageThumbnailName(id, thumbnail.SHA256) + ".png"; thumbnail.File != want {
		return thumbnail, fmt.Errorf("file %q must be %q", thumbnail.File, want)
	}
	return thumbnail, nil
}

// strictJSONObject decodes exactly one JSON object. Keys are matched exactly (encoding/json alone
// would match them case-insensitively), every required key must be present, unknown and duplicate
// keys are rejected, and nothing but whitespace may follow the object.
func strictJSONObject(data []byte, required, optional []string) (map[string]json.RawMessage, error) {
	allowed := make(map[string]bool, len(required)+len(optional))
	for _, key := range required {
		allowed[key] = true
	}
	for _, key := range optional {
		allowed[key] = true
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	token, err := decoder.Token()
	if err != nil {
		return nil, err
	}
	if delim, ok := token.(json.Delim); !ok || delim != '{' {
		return nil, errors.New("expected a JSON object")
	}
	fields := map[string]json.RawMessage{}
	for decoder.More() {
		token, err := decoder.Token()
		if err != nil {
			return nil, err
		}
		key, _ := token.(string)
		if !allowed[key] {
			return nil, fmt.Errorf("unknown field %q", key)
		}
		if _, duplicate := fields[key]; duplicate {
			return nil, fmt.Errorf("duplicate field %q", key)
		}
		var value json.RawMessage
		if err := decoder.Decode(&value); err != nil {
			return nil, err
		}
		fields[key] = value
	}
	if _, err := decoder.Token(); err != nil {
		return nil, err
	}
	if _, err := decoder.Token(); err != io.EOF {
		return nil, errors.New("unexpected data after the JSON object")
	}
	for _, key := range required {
		if _, present := fields[key]; !present {
			return nil, fmt.Errorf("missing field %q", key)
		}
	}
	return fields, nil
}

func strictJSONString(raw json.RawMessage, name string) (string, error) {
	var value string
	if len(raw) == 0 || raw[0] != '"' {
		return "", fmt.Errorf("%s must be a string", name)
	}
	if err := json.Unmarshal(raw, &value); err != nil {
		return "", fmt.Errorf("%s: %w", name, err)
	}
	return value, nil
}

// strictJSONInt accepts only a JSON integer: no string, float, exponent, boolean or null.
func strictJSONInt(raw json.RawMessage, name string) (int64, error) {
	var value int64
	if len(raw) == 0 || (raw[0] != '-' && (raw[0] < '0' || raw[0] > '9')) || bytes.ContainsAny(raw, ".eE") {
		return 0, fmt.Errorf("%s must be an integer", name)
	}
	if err := json.Unmarshal(raw, &value); err != nil {
		return 0, fmt.Errorf("%s must be an integer", name)
	}
	return value, nil
}

// checkReservedJSON applies the rules Python's json module needs for the uninterpreted link object
// to round-trip: no duplicate keys, at most SIFACStageMaxLinkDepth levels, finite numbers and no
// unpaired UTF-16 surrogate escapes. It returns the canonical size (see SIFACStageMaxLinkBytes).
func checkReservedJSON(data []byte) (int, error) {
	if !pairedSurrogateEscapes(data) {
		return 0, errors.New("unpaired surrogate escape")
	}
	decoder := json.NewDecoder(bytes.NewReader(data))
	decoder.UseNumber()
	var walk func(depth int) (int, error)
	walk = func(depth int) (int, error) {
		token, err := decoder.Token()
		if err != nil {
			return 0, err
		}
		switch value := token.(type) {
		case json.Number:
			return canonicalJSONNumberSize(string(value))
		case string:
			return canonicalJSONStringSize(value), nil
		case bool:
			if value {
				return len("true"), nil
			}
			return len("false"), nil
		case nil:
			return len("null"), nil
		case json.Delim:
			if depth >= SIFACStageMaxLinkDepth {
				return 0, fmt.Errorf("nested deeper than %d levels", SIFACStageMaxLinkDepth)
			}
			size, members := 2, 0 // the brackets
			keys := map[string]bool{}
			for decoder.More() {
				if members > 0 {
					size++ // ","
				}
				members++
				if value == '{' {
					key, err := decoder.Token()
					if err != nil {
						return 0, err
					}
					if keys[key.(string)] {
						return 0, fmt.Errorf("duplicate key %q", key)
					}
					keys[key.(string)] = true
					size += canonicalJSONStringSize(key.(string)) + 1 // ":"
				}
				member, err := walk(depth + 1)
				if err != nil {
					return 0, err
				}
				size += member
			}
			if _, err := decoder.Token(); err != nil {
				return 0, err
			}
			return size, nil
		}
		return 0, fmt.Errorf("unexpected JSON token %v", token)
	}
	return walk(0)
}

// canonicalJSONStringSize is the length of a decoded string as Python's json.dumps writes it with
// ensure_ascii=False: quotes, two-character escapes for '"', '\\', \b, \f, \n, \r and \t, \u00XX
// for the other control characters and raw UTF-8 for everything else.
func canonicalJSONStringSize(value string) int {
	size := 2
	for _, r := range value {
		switch {
		case r == '"' || r == '\\' || r == '\b' || r == '\f' || r == '\n' || r == '\r' || r == '\t':
			size += 2
		case r < 0x20:
			size += 6
		default:
			size += utf8.RuneLen(r)
		}
	}
	return size
}

// canonicalJSONNumberSize is the length of a JSON number as Python writes it after json.loads.
// An integer keeps its digits (only -0 becomes 0); any number with a fraction or an exponent is a
// float, written as repr(float).
func canonicalJSONNumberSize(text string) (int, error) {
	value, err := strconv.ParseFloat(text, 64)
	if err != nil {
		return 0, fmt.Errorf("number %s is out of range", text)
	}
	if !strings.ContainsAny(text, ".eE") {
		if strings.TrimLeft(text, "-0") == "" {
			return 1, nil
		}
		return len(text), nil
	}
	return len(pythonFloatRepr(value)), nil
}

// pythonFloatRepr is Python's repr(float): the shortest round-trip digits, in fixed notation with
// at least one fractional digit when the decimal exponent is from -4 to 15, otherwise in
// exponent notation with a sign and at least two exponent digits (1e+16, 1.5e-05).
func pythonFloatRepr(value float64) string {
	exponent := strconv.FormatFloat(value, 'e', -1, 64)
	power, _ := strconv.Atoi(exponent[strings.IndexByte(exponent, 'e')+1:])
	if power < -4 || power >= 16 {
		return exponent
	}
	fixed := strconv.FormatFloat(value, 'f', -1, 64)
	if !strings.Contains(fixed, ".") {
		fixed += ".0"
	}
	return fixed
}

func pairedSurrogateEscapes(data []byte) bool {
	escape := func(at int) (rune, bool) {
		if at+6 > len(data) || data[at] != '\\' || data[at+1] != 'u' {
			return 0, false
		}
		value, err := strconv.ParseUint(string(data[at+2:at+6]), 16, 16)
		return rune(value), err == nil
	}
	for index := 0; index < len(data); index++ {
		if data[index] != '\\' {
			continue
		}
		code, ok := escape(index)
		if !ok {
			index++ // an escaped quote or backslash
			continue
		}
		switch {
		case code >= 0xD800 && code < 0xDC00:
			low, ok := escape(index + 6)
			if !ok || low < 0xDC00 || low > 0xDFFF {
				return false
			}
			index += 11
		case code >= 0xDC00 && code <= 0xDFFF:
			return false
		default:
			index += 5
		}
	}
	return true
}
