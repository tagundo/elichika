"""Tool metadata + field schemas for the elichika admin panel.

Field types: text, checkbox, select, dynamic_select (options fetched from
/api/options/<tool>, optionally depending on another field's value).

Display text (tool label/description and each field's label/help) is written in
English here and translated server-side via adminui.i18n using the app's
language (SIFAS_LANG). Option *values* are never translated — they double as the
identifiers the tools dispatch on.
"""
from functools import partial
import os
import sys

from adminui import i18n
from adminui.tools.assets_extract import character_choices as extract_characters
from adminui.tools.assets_extract import costume_options as extract_costume_options
from adminui.tools.assets_extract import run_extract
from adminui.tools.backup import run_backup
from adminui.tools.reset import run_clear_packs, run_missing_costumes
from adminui.tools.costume_clone import character_choices, costume_options, run_costume_clone
from adminui.tools.costume_delete import (
    clone_delete_options, costume_delete_options, run_clone_delete, run_costume_delete,
)
from adminui.tools import addon_history, addon_remove, addon_replay, costume_games
from adminui.tools.costume_cdn import costume_cdn_options, run_costume_cdn
from adminui.tools.game_quality import run_game_quality
from adminui.tools.installers import (
    options_for, run_card, run_costume, run_db, run_dictionary, run_live, run_tower,
    running_on_android,
)
from adminui.tools.restore import restore_options, run_restore
from adminui.tools.mv_remove import options as mv_remove_options
from adminui.tools.mv_remove import run as run_mv_remove
from adminui.tools.mv_timeline import camera_options, override_options, pack_options, run_install_song, song_pack_options
from adminui.tools.mv_timeline import run_install as run_mv_timeline_pack
from adminui.tools.mv_timeline import run_restore as run_mv_timeline_restore
from adminui.tools import sifac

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


# Under the file list of an installer. The button is named as the page names it ("Add files").
_FILES_HELP = ("Files you can install appear here. Use “Add files” to choose one from this device; "
               "files put in the sukusta/{folder} folder are listed too.")
_SEVERAL_HELP = " Pick several to install them one after another (on a computer: hold Ctrl/Cmd and click)."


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
         "help": _FILES_HELP,
         "help_folder": folder}
    if multi:
        f["multi"] = True
        f["label"] = "Files to install"
        f["help"] = _FILES_HELP + _SEVERAL_HELP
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

def _recover_zip(kind, label):
    return {
        "id": f"recover_{kind}_zip",
        "label": label,
        "description": "Compare the original ZIP with the backup made immediately before installation. A match saves only the record. Later removal keeps pack and chart files.",
        "run_label": "Check and recover record",
        "run": partial(addon_replay.run, kind),
        "options": partial(addon_replay.options, kind),
        "fields": [
            {"name": "snapshot", "label": "Database backup made just before installation",
             "type": "dynamic_select", "choices": "rows", "required": True,
             "empty": "No database backups found. Unrecorded installations will be kept."},
            {**_addon(kind, max_files=1), "depends_on": "snapshot", "label": "Original add-on ZIP",
             "help": "Select the original ZIP or choose “Add files”. Allow space for a copy of the ZIP and uncompressed databases."},
        ],
    }


def _shadow_file():
    from pathlib import Path
    from adminui.jobs import MANAGER
    return Path(MANAGER._runtime_root) / "sifas-mv-shadow"


def _shadow_default():
    try:
        return "sifac" if _shadow_file().read_bytes() == b"sifac" else "stock"
    except OSError:
        return "stock"


def _save_shadow(job, params):
    import tempfile
    mode = params.get("style")
    if mode not in ("stock", "sifac"):
        raise ValueError("Invalid shadow style")
    dest = _shadow_file()
    with tempfile.NamedTemporaryFile(dir=dest.parent, delete=False) as tmp:
        try:
            tmp.write(mode.encode("ascii"))
            tmp.close()
            os.replace(tmp.name, dest)
        finally:
            if os.path.exists(tmp.name):
                os.unlink(tmp.name)
    return i18n.tr("Shadow settings saved. Reopen the MV.", params.get("lang"))


TOOLS = [
    {
        "id": "game_quality",
        "label": "Game Graphics Quality",
        "description": ("Edit the game’s live and MV graphics profiles. Changes are saved on this server and apply after "
                        "you connect the game again from its title screen."),
        "run": run_game_quality,
        "fields": [],
    },
    {
        "id": "sifas_mv_shadow",
        "label": "SIFAS MV shadows",
        "description": "Choose performer shadows for regular songs on this server. Reopen the MV to apply to playback and MP4 export. SIFAC songs keep their own shadows. Requires a compatible client.",
        "run_label": "Save shadow settings",
        "run": _save_shadow,
        "fields": [{"name": "style", "label": "Shadow style", "type": "select", "default": "stock",
                    "options": [{"value": "stock", "label": "SIFAS · Original (default)"},
                                {"value": "sifac", "label": "SIFAC · Projected silhouette"}]}],
    },
    {
        "id": "clear_packs",
        "label": "Clear Pack Cache",
        "description": ("Delete the game files this server has downloaded, to free storage. Installed mods are kept. "
                        "The game downloads a file again when it needs it."),
        "confirm": {"title": "Delete the downloaded game files?",
                    "text": ("The game files this server has downloaded are deleted. The game downloads them again "
                             "when it needs them. If you chose to also delete the files of removed mods, those "
                             "files are deleted for good and cannot be downloaded again."),
                    "button": "Delete the files"},
        "run": run_clear_packs,
        "fields": [
            {"name": "damaged", "label": "Also delete damaged game files", "type": "checkbox", "default": False},
            {"name": "unused", "label": "Also delete files of removed mods", "type": "checkbox", "default": False,
             "help": "And packs of older game versions. A database backup from before the removal still needs them."},
        ],
    },
    {
        "id": "missing_costumes",
        "label": "Find Costumes Without Files",
        "description": ("List installed costumes whose files are gone, for example because an earlier version deleted "
                        "them with the pack cache. Nothing is changed."),
        "run_label": "Check",
        "run": run_missing_costumes,
        "fields": [],
    },
    {
        "id": "backup",
        "label": "Backup Database",
        "description": ("Copy the game data, the server data and all accounts (the database files) into a folder "
                        "named after the date and time. Some things that are kept elsewhere, such as game notices, "
                        "are not in the backup."),
        "run": run_backup,
        "fields": [_STOP],
    },
    {
        "id": "restore",
        "label": "Restore Database",
        "description": ("Bring the game data, the server data and all accounts back to the time of a backup. "
                        "The state from just before is backed up first, so you can go back. Things that are not "
                        "in a backup, such as game notices, stay as they are."),
        "confirm": {"title": "Restore this backup?",
                    "text": ("Every account on this server and the game data go back to the time of the chosen "
                             "backup. Progress made after that time is replaced. The current state is saved first, "
                             "as a backup marked “saved automatically just before a restore”, so you can "
                             "return to it by restoring that backup."),
                    "button": "Restore this backup"},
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
             "options": [{"value": "1", "label": "With the Rina board"},
                         {"value": "2", "label": "Bare face"}], "default": "1"},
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
            {"name": "platform", "label": "Asset platform", "type": "select", "default": "auto",
             "options": [{"value": "auto", "label": "Automatic"}, {"value": "android", "label": "Android"},
                         {"value": "ios", "label": "iOS"}],
             "help": "The asset editing tools take the files of either game. Automatic uses those that are on this device already."},
            _char_field("character", "Character",
                        "Pick a character to list their costumes — or use search below.",
                        choices=_EXTRACT_CHARACTERS, required=False),
            {"name": "search", "label": "Or search costumes", "type": "text",
             "help": "Type part of a costume or character name to search across everyone."},
            {"name": "costume", "label": "Costumes to extract", "type": "dynamic_select",
             "source": "costume", "depends_on": ["character", "search"], "multi": True,
             "help": "You can pick several costumes to extract at once (on a computer: hold Ctrl/Cmd and click)."},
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
        "description": "Adds costumes from a costume add-on ZIP. Press “Add files” and choose the ZIP you downloaded.",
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
        # The page also shows how many there are above the tools for costumes (web/ui/app.js).
        "id": "costume_games",
        "label": "Make Installed Costumes Work in Both Games",
        "description": ("Costumes that were installed for the Android or the iOS game (iPhone, iPad, Mac) only get the version for "
                        "the other one, too. Their numbers, names and owners stay. The ZIP is not needed."),
        "run_label": "Make them work in both",
        "run": costume_games.run,
        "options": costume_games.options,
        "fields": [
            {"name": "costumes", "label": "Costumes that work in only one game", "type": "dynamic_select", "source": "costumes",
             "multi": True, "help": "Choose some of them, or none to complete all."},
            _BACKUP, _STOP, _RESTART],
    },
    {
        "id": "install_live",
        "label": "Install Live / Song (zip)",
        "description": "Adds a song from a song add-on ZIP. Press “Add files” and choose the ZIP you downloaded.",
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
        "description": ("Adds a card from a card add-on ZIP. The card is added to the Japanese game only, on Android "
                        "and iOS. Press “Add files” and choose the ZIP you downloaded."),
        "run": run_card,
        "options": options_for("card"),
        "fields": [_addon("card"), _BACKUP, _STOP],
    },
    {
        "id": "recover_live_record",
        "label": "Recover a copied song’s installation record",
        "description": "Compare an older copied song with its original ZIP and automatic backup. Only a matching installation record is saved. This does not remove the song or restore a database.",
        "run_label": "Check and recover record",
        "run": addon_history.run,
        "options": addon_history.options,
        "fields": [
            {"name": "snapshot", "label": "Backup made before copying the song", "type": "dynamic_select",
             "choices": "rows", "required": True, "empty": "No automatic backups of copied songs were found. Keep unrecorded data in place."},
            {**_addon("live", max_files=1), "depends_on": "snapshot", "label": "Original Live Addon ZIP",
             "help": "Choose the ZIP used when copying the song. Use “Add files” if it is missing."},
            {"name": "base_live_id", "label": "Base live ID (optional)", "type": "text"},
        ],
    },
    _recover_zip("card", "Recover a JP card ZIP installation record"),
    _recover_zip("live", "Recover an ordinary song ZIP installation record"),
    {
        "id": "remove_addon",
        "label": "Remove a card or live add-on",
        "description": "Recover a missing record first. Entries marked “Keep files” remove database entries only.",
        "confirm": {"title": "Remove the selected add-on?",
                    "text": "This stops the server and removes the selected data. “Keep files” entries retain packs and charts. Other entries also remove their files. Keep the original ZIP for reinstallation.",
                    "button": "Remove"},
        "run_label": "Remove",
        "run": addon_remove.run,
        "options": addon_remove.options,
        "fields": [
            {"name": "installation", "label": "Installed add-on", "type": "dynamic_select", "required": True,
             "choices": "rows", "empty": "No recorded card or live installations."},
            _BACKUP,
        ],
    },
    {
        "id": "install_tower",
        "label": "Install Tower / DLP (zip)",
        "description": "Adds a tower / DLP from an add-on ZIP. Press “Add files” and choose the ZIP you downloaded.",
        "run": run_tower,
        "options": options_for("tower"),
        "fields": [_addon("tower"), _BACKUP, _STOP],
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
        "description": ("Install an MV timeline pack from MV Studio, or an old live camera timeline zip, into a 3D MV "
                        "slot. It works in the Android and the iOS game. A backup is kept, and Restore MV timeline "
                        "undoes it. Press “Add files” and choose the file."),
        "run": run_mv_timeline_pack,
        "options": pack_options,
        "fields": [
            {"name": "addon", "label": "File to install", "type": "dynamic_select", "source": "addon",
             "required": True, "multi": True,
             "file_add": {"extensions": ["sifasmv", "zip"], "max_files": 128, "max_bytes": 512 * 1024 * 1024,
                          "max_total_bytes": 8 * 1024 * 1024 * 1024},
             "help": _FILES_HELP + _SEVERAL_HELP, "help_folder": "mvtimeline"},
            {"name": "target", "label": "Target 3D MV slot", "type": "dynamic_select", "depends_on": "addon",
             "help": ("The pack's own target comes first; the pack's details are shown with it. Several files each go "
                      "into the slot they name.")},
            {"name": "target_custom", "label": "Other target 3D asset ID (optional)", "type": "text", "default": "",
             "help": "Any 3D MV of the region, e.g. 1012001. Overrides the slot above."},
            {"name": "region", "label": "Region", "type": "select", "default": "auto",
             "options": [{"value": "auto", "label": "Automatic"}, {"value": "gl", "label": "Global (GL)"},
                         {"value": "jp", "label": "Japan (JP)"}, {"value": "both", "label": "Both Global and Japan"}],
             "help": "Automatic: a pack goes into the game its MV is from, an old zip into GL and JP."},
            {"name": "apply_stage", "label": "Change the stage too (recommended)", "type": "checkbox",
             "default": True,
             "help": ("Puts the pack's stage, stage effect, props, quality and shader into the slot with the "
                      "timeline. Off: the slot keeps its own stage, and the timeline's stage-bound tracks (stage "
                      "effects, stage lights) may address objects that stage does not have.")},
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
        "description": ("Applies a .sql file to the game and account databases (advanced). Press “Add files” and "
                        "choose the .sql file."),
        "run": run_db,
        "options": options_for("db"),
        "fields": [_addon("sql"), _BACKUP, _STOP],
    },
    {
        "id": "dictionary_swap",
        "label": "Swap JP Client Dictionary",
        "description": ("Replace the text of the Japanese (JP) game with another language. The Japanese text is "
                        "overwritten, and this tool cannot bring it back. To be able to go back, run “Backup "
                        "Database” first and later choose that backup in “Restore Database” (this also "
                        "takes all accounts back to that time)."),
        "confirm": {"title": "Overwrite the Japanese text?",
                    "text": ("The Japanese text of the JP game is overwritten with the chosen language. If you have "
                             "not made a backup with “Backup Database”, this cannot be undone."),
                    "button": "Replace the text"},
        # installers.run_dictionary ends with a hint to "swap back to ja", a choice that does not exist.
        "run": lambda job, params: (run_dictionary(job, params), i18n.tr(
            "Text replaced. If the server is stopped, start it again", getattr(job, "lang", None)))[1],
        "fields": [
            {"name": "language", "label": "Language to use", "type": "select",
             "options": [{"value": "en", "label": "English"}, {"value": "ko", "label": "한국어"},
                         {"value": "zh", "label": "中文"}, {"value": "th", "label": "ไทย"}], "default": "en"},
            _STOP,
        ],
    },
]

# SIFAC songs and stages. The Android app has its own installer for them.
_REGION = {"name": "region", "label": "Game region", "type": "select", "default": "gl",
           "help": "Choose the version of the game you play. The Global and the Japanese version are installed separately.",
           "options": [{"value": "gl", "label": "Global (GL)"}, {"value": "jp", "label": "Japan (JP)"}]}
_SIFAC_TOOLS = [
    {
        "id": "install_sifac",
        "label": "Install SIFAC songs and stages",
        "description": ("Install the 3D MVs and stages of SIFAC for the iPhone, iPad, Mac and Android clients of this "
                        "server. Original game songs are not changed. A song brings its own stage with it. Afterwards "
                        "you can change a song's stage in \"SIFAC stages\" and add arcade charts in \"Install converted "
                        "SIFAC charts\"."),
        "run_label": "Install",
        "run": sifac.run_install,
        "options": sifac.install_options,
        "fields": [
            _REGION,
            {"name": "units", "label": "Songs and stages", "type": "dynamic_select", "required": True, "multi": True,
             "depends_on": "region", "choices": "rows", "search": "Search songs and stages"},
            {"name": "download", "label": "Download missing files from archive.org", "type": "checkbox", "default": True,
             "help": "Files you already have are used first. A stopped download continues the next time."},
            {"name": "charts", "label": "Include Beginner, Intermediate and Advanced charts", "type": "checkbox",
             "default": True, "help": "Use the verified chart cache or download it with the songs. A failed chart download does not block songs."},
            {"name": "addon", "label": "Files you already have (optional)", "type": "dynamic_select", "multi": True,
             "depends_on": "units",
             "file_add": {"extensions": ["zip", "bin", "sifasmv"], "max_files": 128, "max_bytes": 512 * 1024 * 1024,
                          "max_total_bytes": 8 * 1024 * 1024 * 1024},
             "help": "Files of the selected songs and stages in sukusta/{folder} and …/addons are found by themselves.",
             "help_folder": "sifac"},
            {"name": "android", "label": "Keep the files for Android clients too", "type": "checkbox",
             "default": sys.platform != "ios",
             "help": "Needs about twice the space. Off: Android clients of this server list the songs but cannot play them."},
        ],
    },
    {
        "id": "repair_sifac",
        "label": "Update or repair SIFAC songs and stages",
        "description": ("Check the installed SIFAC songs and stages and repair what is missing or damaged, or install "
                        "all songs and stages at once."),
        "run_label": "Update or repair",
        "run": sifac.run_repair,
        "fields": [
            _REGION,
            {"name": "what", "label": "Songs and stages", "type": "select", "default": "installed",
             "options": [{"value": "installed", "label": "Check and repair what is installed"},
                         {"value": "all", "label": "All songs and stages"}]},
            {"name": "download", "label": "Download missing files from archive.org", "type": "checkbox", "default": True,
             "help": "Files you already have are used first. A stopped download continues the next time."},
            {"name": "charts", "label": "Include Beginner, Intermediate and Advanced charts", "type": "checkbox",
             "default": True, "help": "Use the verified chart cache or download it with the songs. A failed chart download does not block songs."},
        ],
    },
    {
        "id": "sifac_stage",
        "label": "SIFAC stages",
        "description": "Choose the stage an installed SIFAC song plays on, for all stage slots or for one.",
        "run_label": "Set the stage",
        "run": sifac.run_stage,
        "options": sifac.stage_options,
        "fields": [
            _REGION,
            {"name": "song", "label": "Song", "type": "dynamic_select", "required": True, "depends_on": "region",
             "choices": "rows", "search": "Search songs", "empty": "No SIFAC song is installed yet.", "empty_tool": "install_sifac"},
            {"name": "stage", "label": "Stage", "type": "dynamic_select", "required": True, "depends_on": ["region", "song"],
             "choices": "cards", "column": 2},
            {"name": "slot", "label": "Stage slot", "type": "select", "default": "all", "column": 2,
             "advanced": "Change only one stage slot", "help": "Hall, Outdoor and Special are the stages the game offers for a song.",
             "options": [{"value": "all", "label": "All stage slots"}, {"value": "hall", "label": "Hall"},
                         {"value": "outdoor", "label": "Outdoor"}, {"value": "special", "label": "Special"}]},
        ],
    },
    {
        "id": "remove_sifac",
        "label": "Remove SIFAC songs and stages",
        "description": ("Remove installed SIFAC songs and stages with everything their installation added, and the "
                        "converted charts of the removed songs. A song whose chosen stage is removed plays on its own "
                        "stage again."),
        "run_label": "Remove",
        "confirm": {"title": "Remove the selected SIFAC songs and stages?",
                    "text": ("They are removed from this game region, together with the converted charts of these songs. "
                             "To use them again you have to install (download) them again."),
                    "button": "Remove"},
        "run": sifac.run_remove,
        "options": sifac.remove_options,
        "fields": [
            _REGION,
            {"name": "units", "label": "Installed songs and stages", "type": "dynamic_select", "required": True, "multi": True,
             "depends_on": "region", "choices": "rows", "search": "Search songs and stages",
             "empty": "No SIFAC song is installed yet."},
        ],
    },
]
# The converted arcade charts of the installed SIFAC songs (sifac_charts). They have no region field: the regions
# share the chart files, so one run serves every region that has the song.
_SIFAC_CHART_TOOLS = [
    {
        "id": "install_sifac_charts",
        "label": "Install converted SIFAC charts",
        "description": ("Select your songs and choose sifac-charts.zip from the list or use \"Add files\". "
                         "An existing ZIP is ready to use. To download charts automatically, enable charts when downloading SIFAC songs. "
                         "Beginner, Intermediate and Advanced apply to every region with the song. There are no appeal chances."),
        "run_label": "Install",
        "run": sifac.run_charts,
        "options": sifac.chart_options,
        "fields": [
            {"name": "units", "label": "Installed SIFAC songs", "type": "dynamic_select", "required": True, "multi": True,
             "choices": "rows", "search": "Search songs", "empty": "No SIFAC song is installed yet.",
             "empty_tool": "install_sifac"},
            {"name": "addon", "label": "Chart package", "type": "dynamic_select", "required": True, "depends_on": "units",
             "file_add": {"extensions": ["zip"], "max_files": 1, "max_bytes": 512 * 1024 * 1024,
                          "max_total_bytes": 512 * 1024 * 1024},
             "empty": "No chart file found here. Add your sifac-charts.zip with \"Add files\".",
             "help": ("Your chart file (sifac-charts.zip). Add it with \"Add files\", or put it in sukusta/{folder} "
                      "and press ↻."),
             "help_folder": "sifac"},
        ],
    },
    {
        "id": "remove_sifac_charts",
        "label": "Remove converted SIFAC charts",
        "description": ("Take the converted charts of SIFAC songs out again, in every game region. The songs stay and "
                        "get back the Advanced chart they were installed with."),
        "run_label": "Remove",
        "confirm": {"title": "Remove the converted charts of the selected songs?",
                    "text": "The songs stay. To use the charts again, install the chart package again.",
                    "button": "Remove"},
        "run": sifac.run_chart_remove,
        "options": sifac.chart_remove_options,
        "fields": [
            {"name": "units", "label": "Songs with converted charts", "type": "dynamic_select", "required": True,
             "multi": True, "choices": "rows", "search": "Search songs", "empty": "No SIFAC song has converted charts yet."},
        ],
    },
]
if not running_on_android():
    _after = next(index for index, tool in enumerate(TOOLS) if tool["id"] == "remove_mv_song") + 1
    TOOLS[_after:_after] = _SIFAC_TOOLS + _SIFAC_CHART_TOOLS
else:
    from adminui.tools import sifac_android_data
    if sifac_android_data.available():
        from adminui.tools import sifac_common
        _after = next(index for index, tool in enumerate(TOOLS) if tool["id"] == "remove_mv_song") + 1
        # The songs of this app have their own installer. The chart tools read the same record of what is installed.
        _SIFAC_CHART_TOOLS[0]["fields"][0]["empty_tool"] = "sifac_common_install"
        TOOLS[_after:_after] = sifac_common.tools() + _SIFAC_CHART_TOOLS

# ZIPs carry their own slot IDs. Manual retargeting belongs to the pack tool.
_pack = next(t for t in TOOLS if t["id"] == "install_mv_timeline_pack")
_upload, *_rest = _pack["fields"]
TOOLS.insert(TOOLS.index(_pack), {
    "id": "install_camera", "label": "Replace Live Camera Timeline (zip)",
    "description": "Select one or more ZIPs. The camera is applied to both platforms when compatible. Otherwise only the original platform is updated.",
    "options": camera_options, "run": run_mv_timeline_pack,
    "fields": [{**_upload, "label": "Camera ZIP", "help": "", "help_folder": "livetimeline",
                "file_add": {**_upload["file_add"], "extensions": ["zip"]}},
               *[{**field, "help": "Automatic applies to GL and JP where the MV exists."}
                 if field["name"] == "region" else field for field in _rest
                 if field["name"] not in ("target", "target_custom")]],
})

_BY_ID = {t["id"]: t for t in TOOLS}


def get_tool(tool_id):
    return _BY_ID.get(tool_id)


def _translate_field(field, lang):
    f = dict(field)
    for key in ("label", "help", "search", "empty", "advanced"):
        if key in f:
            f[key] = i18n.tr(f[key], lang=lang)
    folder = f.pop("help_folder", None)
    if folder and "help" in f:
        f["help"] = f["help"].replace("{folder}", folder)
    if "options" in f:
        f["options"] = [dict(option, label=i18n.tr(option.get("label", ""), lang))
                        if isinstance(option, dict) else i18n.tr(option, lang)
                        for option in f["options"]]
    return f


def own_region():
    """The region of the game an app with one game carries (ELICHIKA_GAME_REGION), or None: the server serves both."""
    region = os.environ.get("ELICHIKA_GAME_REGION")
    return region if region in ("gl", "jp") else None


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
                if t["id"] == "sifas_mv_shadow":
                    tool[k][0]["default"] = _shadow_default()
                if t["id"] == "restore_costume_cdn" or t in _SIFAC_TOOLS or own_region():
                    for field in tool[k]:
                        if field["name"] == "region":
                            field["default"] = own_region() or ("jp" if i18n.normalize(lang) == "ja" else "gl")
            else:
                tool[k] = v
        out.append(tool)
    return out
