"""Tool metadata + field schemas for the elichika admin panel.

Field types: text, checkbox, select, dynamic_select (options fetched from
/api/options/<tool>, optionally depending on another field's value).

Display text (tool label/description and each field's label/help) is written in
English here and translated server-side via adminui.i18n using the app's
language (SIFAS_LANG). Option *values* are never translated — they double as the
identifiers the tools dispatch on.
"""
from adminui import i18n
from adminui.tools import sifac_github
from adminui.tools.assets_extract import character_choices as extract_characters
from adminui.tools.assets_extract import costume_options as extract_costume_options
from adminui.tools.assets_extract import run_extract
from adminui.tools.backup import run_backup
from adminui.tools.reset import run_clear_packs
from adminui.tools.costume_clone import character_choices, costume_options, run_costume_clone
from adminui.tools.costume_delete import (
    clone_delete_options, costume_delete_options, run_clone_delete, run_costume_delete,
)
from adminui.tools.costume_cdn import costume_cdn_options, run_costume_cdn
from adminui.tools.game_quality import run_game_quality
from adminui.tools.installers import (
    options_for, run_camera, run_card, run_costume, run_db, run_dictionary, run_live, run_tower,
)
from adminui.tools.restore import restore_options, run_restore
from adminui.tools.mv_download import options as mv_download_options
from adminui.tools.mv_download import run as run_mv_download
from adminui.tools.mv_remove import options as mv_remove_options
from adminui.tools.mv_remove import run as run_mv_remove
from adminui.tools.mv_timeline import override_options, pack_options, run_install_song, song_pack_options
from adminui.tools.mv_timeline import run_install as run_mv_timeline_pack
from adminui.tools.mv_timeline import run_restore as run_mv_timeline_restore

_BACKUP = {"name": "backup", "label": "Back up the database first", "type": "checkbox", "default": True}
_STOP = {"name": "stop_server", "label": "Stop the elichika server first", "type": "checkbox",
         "default": True, "help": "Recommended: these tools modify the server's database files."}
_RESTART = {"name": "restart_server", "label": "Automatically restart the server after installation",
            "type": "checkbox", "default": False, "persist": True,
            "help": "In the app: stop a running server before installing and restart it after all files "
                    "succeed. A stopped server stays off. Failed or cancelled installs stay stopped."}

# Character pickers — built once from each tool's name table so a beginner can
# choose by name instead of memorising numeric IDs.
_CHARACTERS = character_choices()
_EXTRACT_CHARACTERS = extract_characters()


def _addon(folder, multi=False, *, max_files=128, extensions=None):
    """Per-installer file picker. `folder` is the original per-type drop folder
    (suit / live / ...); the dropdown lists that folder plus the shared addons/.
    The help text is kept as a {folder} template so it can be translated before
    the folder name is substituted (see _translate_field). When `multi` is set the
    picker becomes a multi-select so several files can be installed in one run."""
    f = {"name": "addon", "label": "File to install", "type": "dynamic_select",
         "source": "addon", "required": True,
         "file_add": {"extensions": extensions or ["sql" if folder == "sql" else "zip"],
                      "max_files": max_files, "max_bytes": 512 * 1024 * 1024,
                      "max_total_bytes": (512 if max_files == 1 else 8192) * 1024 * 1024},
         "help": "Files in sukusta/{folder} and …/addons appear here.",
         "help_folder": folder}
    if multi:
        f["multi"] = True
        f["label"] = "Files to install"
        f["help"] = ("Files in sukusta/{folder} and …/addons appear here. "
                     "Hold Ctrl/Cmd (or drag) to select several — they install one after another.")
    return f


def _char_field(name, label, help_text=None, choices=None, required=True, multi=False):
    """A character field: a dropdown when the names table loaded, else plain text."""
    opts = _CHARACTERS if choices is None else choices
    f = {"name": name, "label": label}
    if required:
        f["required"] = True
    if opts:
        f.update({"type": "select", "options": opts})
        if multi:
            f["multi"] = True
    else:
        f["type"] = "text"
    if help_text:
        f["help"] = help_text
    return f


# --- Developer-Menu zip installers ------------------------------------------
# These installers run their whole flow at module top level with input() prompts,
# so rather than refactor them we drive them as-is from adminui/tools/installers.py:
# a prompt-aware fake input() + the chosen file (located across the per-type drop
# folder and the shared addons/). Entries are in TOOLS below.
# -----------------------------------------------------------------------------

TOOLS = [
    {
        "id": "game_quality",
        "label": "Game Graphics Quality",
        "description": "Edit the game’s live and MV graphics profiles. Changes are saved to the game database and apply after reconnecting the game.",
        "run": run_game_quality,
        "fields": [],
    },
    {
        "id": "clear_packs",
        "label": "Clear Pack Cache",
        "description": ("Delete downloaded game packs (sukusta/packs) to free storage. "
                        "Missing packs re-download when you play."),
        "run": run_clear_packs,
        "fields": [_STOP],
    },
    {
        "id": "backup",
        "label": "Backup Database",
        "description": "Copy all game / server / user databases into a timestamped backup folder.",
        "run": run_backup,
        "fields": [_STOP],
    },
    {
        "id": "restore",
        "label": "Restore Database",
        "description": "Restore databases from a previous backup (your current state is backed up first).",
        "run": run_restore,
        "options": restore_options,
        "fields": [
            {"name": "backup", "label": "Backup to restore", "type": "dynamic_select",
             "source": "backup", "required": True},
            _STOP,
        ],
    },
    {
        "id": "costume_clone",
        "label": "Costume Clone",
        "description": "Copy a costume to several characters at once (adds a separate clone for each selected character).",
        "run": run_costume_clone,
        "options": costume_options,
        "fields": [
            _char_field("src_id", "Source character",
                        "Pick a character, then press ↻ to list their costumes."),
            {"name": "costume", "label": "Costume to clone", "type": "dynamic_select",
             "source": "costume", "depends_on": "src_id", "required": True},
            {"name": "mask", "label": "Rina board / bare face", "type": "select",
             "options": ["1 (with mask)", "2 (no mask)"], "default": "1 (with mask)"},
            _char_field("tgt_ids", "Target characters",
                        "Select every character to receive a clone. Each receives independent model assets.",
                        multi=True),
            {"name": "backup", "label": "Back up databases first", "type": "checkbox",
             "default": True, "help": "Recommended: a full DB backup is taken before the clone."},
            _STOP,
        ],
    },
    {
        "id": "costume_delete",
        "label": "Remove Costume",
        "description": ("Review and remove installed costumes. Original game costumes and "
                        "costumes currently in use are protected. A recovery backup is always kept."),
        "run": run_costume_delete,
        "options": costume_delete_options,
        "fields": [
            {"name": "allow_original", "label": "Show and allow removal of built-in costumes (advanced)",
             "type": "checkbox", "default": False,
             "help": "Built-in costumes require an additional confirmation popup. Game-required references stay protected."},
            {"name": "installation", "label": "Installed costumes", "type": "dynamic_select",
             "source": "installation", "depends_on": "allow_original", "required": True, "multi": True,
             "help": "Select up to 100 installations. Review first, then confirm removal. Older installations without a receipt appear in the unclassified legacy group."},
            {"name": "replace_in_use", "label": "Change used costumes to the character's default before removing",
             "type": "checkbox", "default": False,
             "help": "Review the HOME and MV slots that will change before confirming removal."},
        ],
    },
    {
        "id": "clone_delete",
        "label": "Remove Clone",
        "description": ("Review and remove installed clones. Costumes and original game assets are protected. "
                        "A recovery backup is always kept."),
        "run": run_clone_delete,
        "options": clone_delete_options,
        "fields": [
            {"name": "installation", "label": "Installed clones", "type": "dynamic_select",
             "source": "installation", "required": True, "multi": True,
             "help": "Select up to 100 clones. Review first, then confirm removal. Only verified clones are listed; unclassified legacy installations are available under Remove Costume."},
            {"name": "replace_in_use", "label": "Change used costumes to the character's default before removing",
             "type": "checkbox", "default": False,
             "help": "Review the HOME and MV slots that will change before confirming removal."},
        ],
    },
    {
        "id": "restore_costume_cdn",
        "label": "Restore Costume from CDN",
        "description": ("Download the selected original costume again, verify it, and replace its local model packs. "
                        "A recovery backup is kept; shared faces, custom costumes and extracted models are preserved."),
        "run": run_costume_cdn,
        "options": costume_cdn_options,
        "fields": [
            {"name": "region", "label": "Game region", "type": "select", "default": "gl",
             "options": [{"value": "gl", "label": "Global (GL)"}, {"value": "jp", "label": "Japan (JP)"}]},
            {"name": "platform", "label": "Asset platform", "type": "select", "default": "both",
             "options": [{"value": "both", "label": "Both Android and iOS"},
                         {"value": "android", "label": "Android"}, {"value": "ios", "label": "iOS"}]},
            _char_field("character", "Character", "Pick a character to list their costumes — or use search below.",
                        choices=_EXTRACT_CHARACTERS, required=False),
            {"name": "search", "label": "Or search costumes", "type": "text",
             "help": "Type part of a costume or character name to search across everyone."},
            {"name": "costume", "label": "Original costume to restore", "type": "dynamic_select", "required": True,
             "source": "costume", "depends_on": ["region", "platform", "character", "search"],
             "help": "Only official costumes are listed. Custom costumes and clones have no original CDN package."},
            {"name": "server_help", "label": "", "type": "help",
             "help": "Downloads are checked first. In the app, replacement briefly stops a running server and restarts it on success. Failed or cancelled replacement stays stopped with a recovery backup. Standalone servers need a manual restart."},
            {"name": "restore_help", "label": "", "type": "help",
             "help": "After restoring, load the costume again through 3D Model → Game assets. Reimporting an already extracted file only reopens that copy. Restart the game/server to refresh its cache."},
        ],
    },
    {
        "id": "extract_assets",
        "label": "Extract / Decrypt Assets",
        "description": ("Decrypt a character's costume model out of the game packs into the shared "
                        "extracted/ folder, ready for the Asset editing tools. Missing packs are "
                        "pulled from the CDN when enabled."),
        "run": run_extract,
        "options": extract_costume_options,
        "fields": [
            {"name": "platform", "label": "Asset platform", "type": "select", "default": "android",
             "options": [{"value": "android", "label": "Android"}, {"value": "ios", "label": "iOS"}]},
            _char_field("character", "Character",
                        "Pick a character to list their costumes — or use search below.",
                        choices=_EXTRACT_CHARACTERS, required=False),
            {"name": "search", "label": "Or search costumes", "type": "text",
             "help": "Type part of a costume or character name to search across everyone."},
            {"name": "costume", "label": "Costumes to extract", "type": "dynamic_select",
             "source": "costume", "depends_on": ["character", "search"], "multi": True,
             "help": "Hold Ctrl/Cmd (or drag) to pick several costumes to extract at once."},
            {"name": "batch", "label": "Extract all matches", "type": "checkbox", "default": False,
             "help": "Extract every costume in the list above (the character's costumes, or all "
             "search matches) instead of just the one picked."},
            {"name": "recolour_variant", "label": "Also output colour variants (irochi)",
             "type": "checkbox", "default": True,
             "help": "When a costume has an irochi (alternate-colour) version, decrypt its "
             "recolour textures and composite them onto the model automatically, so a ready-to-use "
             "recoloured model comes out alongside the base."},
            {"name": "cdn", "label": "Download missing packs from CDN", "type": "checkbox",
             "default": True, "help": "Off = only use packs already downloaded locally."},
        ],
    },
    {
        "id": "install_costume",
        "label": "Install Costume (zip)",
        "description": ("Install a costume add-on zip into the server database. Drop the zip into "
                        "sukusta/suit (or use the file picker), then pick it."),
        "run": run_costume,
        "options": options_for("costume"),
        "fields": [_addon("suit", multi=True),
            {"name": "auto_thumbnail", "label": "Generate high-quality 3D thumbnail",
             "type": "checkbox", "default": True,
             "help": "Render the costume's head, hair and upper body with its member color and SDK frame. Off keeps the thumbnail supplied in the ZIP. Rendering failure stops installation instead of using a texture."},
            {"name": "thumbnail_fit_full", "label": "Fit full character in thumbnail",
             "type": "checkbox", "default": False,
             "help": "Optional: fit the full character instead of the usual head and upper-body framing."},
            _BACKUP, _STOP, _RESTART],
    },
    {
        "id": "install_live",
        "label": "Install Live / Song (zip)",
        "description": ("Install a live (song) add-on zip into the server database. Drop the zip "
                        "into sukusta/live."),
        "run": run_live,
        "options": options_for("live"),
        "fields": [
            _addon("live"),
            {"name": "base_live_id", "label": "Base live ID (optional)", "type": "text",
             "help": "Use this song as the base and apply the overrides in the ZIP. Leave blank to use the ZIP setting or install the song normally."},
            _BACKUP, _STOP,
        ],
    },
    {
        "id": "install_card",
        "label": "Install Card (zip)",
        "description": ("Install a card add-on zip into the server database. Drop the zip into "
                        "sukusta/card."),
        "run": run_card,
        "options": options_for("card"),
        "fields": [_addon("card"), _BACKUP, _STOP],
    },
    {
        "id": "install_tower",
        "label": "Install Tower / DLP (zip)",
        "description": "Install a tower / DLP add-on zip. Drop the zip into sukusta/tower.",
        "run": run_tower,
        "options": options_for("tower"),
        "fields": [_addon("tower"), _BACKUP, _STOP],
    },
    {
        "id": "install_camera",
        "label": "Replace Live Camera Timeline (zip)",
        "description": ("Install a live camera / timeline add-on zip. Drop the zip into "
                        "sukusta/livetimeline."),
        "run": run_camera,
        "options": options_for("camera"),
        "fields": [_addon("livetimeline", multi=True), _BACKUP, _STOP],
    },
    {
        "id": sifac_github.TOOL,
        "label": "SIFAC GitHub test packs",
        "description": "Private tests only. Refresh the list to see compatible song and stage packs. No archive.org upload.",
        "run": sifac_github.run,
        "fields": [],
    },
    {
        "id": "download_sifac_songs",
        "label": "Download SIFAC MV songs",
        "description": ("Choose ported SIFAC MV songs from the Elichika song library. Each is downloaded from archive.org "
                        "(or the Elichika GitHub release), checked, and installed. Installed songs are skipped."),
        "run_label": "Download and install",
        "run": run_mv_download,
        "options": mv_download_options,
        "fields": [
            {"name": "songs", "label": "Songs", "type": "dynamic_select", "multi": True,
             "help": "Each song shows whether it is installed. Hold Ctrl/Cmd (or drag) to select several."},
            {"name": "all", "label": "Download every song that is not installed", "type": "checkbox", "default": False},
            {"name": "download_help", "label": "", "type": "help",
             "help": "The server stops while the songs install and, in the app, restarts afterwards. A cancelled or "
                     "broken download continues on the next run."},
        ],
    },
    {
        "id": "install_mv_song_pack",
        "label": "Install MV",
        "description": "Choose an MV package to install the song, stage, and timeline together.",
        "run_label": "Install",
        "run": run_install_song,
        "options": song_pack_options,
        "fields": [_addon("mvsong", max_files=1, extensions=["sifasmv", "zip"])],
    },
    {
        # The panel is web/ui/mv-remove.js: review, a confirmation, then the removal with the review token.
        "id": "remove_mv_song",
        "label": "Remove MV",
        "description": ("Remove an installed MV and everything its installation added. Original game songs are "
                        "not changed. A backup is kept."),
        "run_label": "Review removal",
        "run": run_mv_remove,
        "options": mv_remove_options,
        "fields": [
            {"name": "installation", "label": "Installed MV", "type": "dynamic_select", "required": True},
        ],
    },
    {
        "id": "install_mv_timeline_pack",
        "label": "Install MV timeline pack (.sifasmv)",
        "description": ("Install an MV timeline pack from MV Studio (or an old live camera timeline zip) into a "
                        "3D MV slot, per region and platform, with a backup. It can be undone with Restore MV "
                        "timeline. Drop the file into sukusta/mvtimeline."),
        "run": run_mv_timeline_pack,
        "options": pack_options,
        "fields": [
            {"name": "addon", "label": "File to install", "type": "dynamic_select", "source": "addon",
             "required": True,
             "file_add": {"extensions": ["sifasmv", "zip"], "max_files": 128, "max_bytes": 512 * 1024 * 1024,
                          "max_total_bytes": 8 * 1024 * 1024 * 1024},
             "help": "Files in sukusta/{folder} and …/addons appear here.", "help_folder": "mvtimeline"},
            {"name": "target", "label": "Target 3D MV slot", "type": "dynamic_select", "depends_on": "addon",
             "help": "The pack's own target comes first; the pack's details are shown with it."},
            {"name": "target_custom", "label": "Other target 3D asset ID (optional)", "type": "text", "default": "",
             "help": "Any 3D MV of the region, e.g. 1012001. Overrides the slot above."},
            {"name": "region", "label": "Region", "type": "select", "default": "gl",
             "options": [{"value": "gl", "label": "GL"}, {"value": "jp", "label": "JP"},
                         {"value": "both", "label": "GL and JP"}]},
            {"name": "apply_stage", "label": "Change the stage too (recommended)", "type": "checkbox",
             "default": True,
             "help": ("Puts the pack's stage, stage effect, props, quality and shader into the slot with the "
                      "timeline. Off: the slot keeps its own stage, and the timeline's stage-bound tracks (stage "
                      "effects, stage lights) may address objects that stage does not have.")},
            {"name": "convert", "label": "Convert a missing platform's timeline", "type": "checkbox",
             "default": True,
             "help": ("Uses MV timeline platform conversion from the asset editing tools for a platform the "
                      "pack has no timeline for. Off, or without those tools: that platform plays the source "
                      "MV's original timeline.")},
            _BACKUP, _STOP,
        ],
    },
    {
        "id": "restore_mv_timeline",
        "label": "Restore MV timeline",
        "description": ("Put back the original timeline and stage of a 3D MV that MV Studio's \"apply to game\" or "
                        "an MV timeline pack replaced. A backup is taken first."),
        "run": run_mv_timeline_restore,
        "options": override_options,
        "fields": [
            {"name": "override", "label": "Replaced MV timeline", "type": "dynamic_select", "required": True},
            _BACKUP, _STOP,
        ],
    },
    {
        "id": "install_db",
        "label": "Import DB SQL (.sql)",
        "description": ("Import a .sql patch into the master / user databases (advanced). Drop the "
                        "file into sukusta/sql."),
        "run": run_db,
        "options": options_for("db"),
        "fields": [_addon("sql"), _BACKUP, _STOP],
    },
    {
        "id": "dictionary_swap",
        "label": "Swap JP Client Dictionary",
        "description": ("Swap the JP client's text for another language's dictionary. To revert, "
                        "swap back to ja."),
        "run": run_dictionary,
        "fields": [
            {"name": "language", "label": "Language to use", "type": "select",
             "options": ["en", "ko", "zh", "th"], "default": "en"},
            _STOP,
        ],
    },
]

_BY_ID = {t["id"]: t for t in TOOLS}


def get_tool(tool_id):
    return _BY_ID.get(tool_id)


def _translate_field(field, lang):
    f = dict(field)
    if "label" in f:
        f["label"] = i18n.tr(f["label"], lang=lang)
    if "help" in f:
        f["help"] = i18n.tr(f["help"], lang=lang)
    folder = f.pop("help_folder", None)
    if folder and "help" in f:
        f["help"] = f["help"].replace("{folder}", folder)
    if "options" in f:
        f["options"] = [dict(option, label=i18n.tr(option.get("label", ""), lang))
                        if isinstance(option, dict) else i18n.tr(option, lang)
                        for option in f["options"]]
    return f


def public_tools(lang=None):
    """The registry without the (non-serialisable) run/options callables, with
    display text translated into *lang* (English is the fallback)."""
    out = []
    for t in TOOLS:
        tool = {}
        for k, v in t.items():
            if k in ("run", "options"):
                continue
            if k in ("label", "description", "run_label"):
                tool[k] = i18n.tr(v, lang=lang)
            elif k == "fields":
                tool[k] = [_translate_field(f, lang) for f in v]
                if t["id"] == "restore_costume_cdn":
                    next(field for field in tool[k] if field["name"] == "region")["default"] = "jp" if i18n.normalize(lang) == "ja" else "gl"
            else:
                tool[k] = v
        out.append(tool)
    return out
