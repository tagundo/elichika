# adminui — elichika Database Admin WebUI

A small local browser panel for the most-used **Developer Menu** database tools,
so you can run them with clicks instead of the Termux text menu.

## Tools (first cut)

| Tool | Wraps | Input |
|------|-------|-------|
| **Backup Database** | `database_backup.py` | one click |
| **Restore Database** | `database_restore.py` | pick a backup from the list |
| **Costume Clone** | `costume_clone.py` | source → costume → check one or several target characters |
| **Remove Costume / Clone** | `costume_management.py` | select one or several → review → confirm removal |
| **Remove MV** | `mv_song_remove.py`, `mv_studio_manage.py` | pick an installed MV → review → confirm removal |

Each shows a live log + progress and can stop the elichika server first (these
tools modify the server's database files).

## Run it

From the elichika install directory:

```bash
python -m adminui
```

Open the printed URL (default `http://127.0.0.1:8772/`). On desktop a browser
opens automatically. The panel `chdir`s to the install dir, because the wrapped
scripts use paths relative to it.

Options: `--host 0.0.0.0` (LAN), `--port 8772`, `--no-browser`.

Open the panel by IP address or as `localhost`, also from another device
(`http://192.168.0.10:8772/`). Requests under any other name, such as
`http://my-pc.local:8772/`, get a 403 answer, because a web site can point its own
name at this panel. A tool runs only when the request comes from the panel's own
page, or from a program such as `curl`, which names no page.

## Notes

- **Backup / Restore** call the scripts' real functions directly
  (`backup_database_files`, `list_backup_folders`, `restore_from_backup`), so the
  behaviour is identical to the CLI. Restore auto-backs up the current state first.
- **Costume Clone** imports `costume_clone.py` and calls its `list_costumes` /
  `clone_costumes` functions directly (the script is import-safe; its interactive
  CLI lives under `__main__`), so the behaviour matches the CLI. The clone
  gives each copy independent model assets, including its face and animation
  model dependencies, and preserves the source's platform, mask views and colour
  attachments. Shader dependencies remain shared. It resolves source packs locally or from
  the CDN, validates them before changing databases, then backs up and stages
  the writes. A database backup covers recovery from a partial commit failure.
  A batch backs up once, isolates each target separately, and reports completed,
  failed and unattempted targets without claiming the whole batch succeeded.
  Exact source bundles and complete target-specific dependency maps reuse
  immutable inspection and conversion results within that operation. Targets
  retain separate model identities. Installed scene-source verification reuses
  one read-only handle per database while still checking every owned row,
  source file and preserved archive. No validation result is kept for a later
  operation. Large clone sections use bounded NumPy blocks for the same XOR
  stream; small sections or an absent NumPy use the original scalar codec.
  Byte-for-byte oracle checks cover signed keys and block boundaries. All
  regional masters, language/platform catalogs and ownership
  records remain synchronized: the startup language setting controls loading,
  and does not make other published client catalogs optional.
- **Remove Costume / Clone** first reviews references and requires a second
  removal action. Review completion explicitly means that nothing has been
  removed. Select several checkboxes to review them together; the confirmation
  applies to that exact selection and its reviewed options. A changed selection,
  reference or owned record requires a new review. Real completion is displayed
  only after the removal result arrives, then the installed list is refreshed.
  The batch uses one combined review, backup and recovery journal. Optional
  default replacement changes supported HOME/live/MV
  suit references while retaining their characters, cards, poses and other
  slots. It verifies the official per-character default and account ownership;
  ambiguous references remain blocked. The database snapshots and quarantined
  files stay under `.costume-management/deletions` for recovery.
  Original game costumes are hidden unless the advanced option is checked and
  require an additional confirmation popup. Game-required defaults, card/reward
  references and other unresolved dependencies remain protected even then.
  Unknown/shared files and dictionaries are retained. An installed scene's
  donor costume also stays protected until that scene is removed, so later
  re-editing does not lose its source. Legacy custom costumes
  require the stock index packaged from the clean initialized build; never
  generate that index from an installed, modded database. Costumes from ordinary
  ZIPs have no record of their installation. Their models, picture, downloads and
  names are found through the rows of the costume: rows without encryption keys are
  an installer's. What another costume, mod or record uses is kept.
- **Recover a copied song’s installation record** can match an older Live Addon
  copy to its automatic pre-copy backup and the ZIP used to make it. Supply the
  same base live ID if it was entered separately. Keep enough free space for an
  uncompressed copy of that region’s databases and the ZIP. Recovery compares
  the replayed rows and files with the installed copy and saves only a receipt.
  A missing chart, changed row, ambiguous pack or incomplete backup prevents recovery.
- To recover an ordinary song or JP card, use the matching ZIP recovery tool
  with the original archive and the standard DB backup taken immediately before
  installation. Keep space for the ZIP and uncompressed databases. A private
  replay checks the installer’s rows, generated IDs and files against the
  current data. Recovery stores only a removal record. It never restores the DB.
  These records say **Keep files** because old backups had no file inventory.
  Removing the entry keeps the ZIP, packs and charts on disk. An incomplete
  backup, changed files or ambiguous matches can prevent recovery.
- **Remove a card or live add-on** lists installations with receipts, including
  recovered song copies. It checks references and current contents again before
  removal. Keep the original ZIP and the `addon-receipts` folder. A database
  backup alone does not preserve an add-on's files or its removal record.
- Add-on installers lock every database they write from its first use, so a running
  server is noticed while nothing has changed. The statements wait in
  `unfinished_addon.json` while they are committed. If the process ends there, the next
  installation, repair or removal finishes them first; do not delete that file.
- Rina's corrected HOME scaling uses a shared board model for HOME and board-MV,
  paired with the unmasked-MV model. Reopen an old modified ZIP in the updated
  viewer, save a new Mod ZIP, add it to the game and select the added costume.
  Existing installed costumes are not silently rewritten. The ZIP preserves
  canonical originals and edit recipes so repeat saves and Node/Mesh changes
  do not accumulate scaling. It keeps the game it was made for. Installing it adds
  the models for the other one; the preserved archive stays the author's, so a
  later edit reaches both games, too.
- Managed apps refuse game-data preparation and Go startup while a costume
  operation is incomplete. HTTP backup/editing tools remain available. Do not
  delete recovery journals to force a start: keep their snapshots and files for
  verified recovery. Restoring an unrelated DB backup alone does not establish
  that a pending multi-file costume transaction was fully rolled back.
- These tools write installation data: keep "Stop the elichika server first" on,
  and restart the server afterwards. Install Costume in the Android app also
  offers automatic restart after a successful batch. This option stops the
  server even if the separate stop checkbox is off, and restarts only a server
  that was running beforehand. Failed installs and manual Stop keep it off.
  The choice is remembered on that device; automatic restart requires the app's
  server controller and is unavailable in the standalone PC / Termux panel.
- Costume extraction names each model using its owner in masterdata, including
  name-search results that span several characters. Models are saved under
  `Download/sukusta/extracted/3d_model` for the modding tools.
- Pure standard-library (no web framework). Same pattern as the SIFAS `webtools`
  panel.

## Remove MV

**Remove MV** (Server content tab, after Install MV) lists the MVs installed from MV files
(`.sifasmv`), installs that stopped halfway, and songs made in MV Studio. Original game songs are
never listed.

- **Review removal** changes nothing. It shows the game rows (counted, and by key under *Removed
  rows*), chart, motion and review files and MV files that go, the player data that changes (records
  of the song; decks and the home screen that use one of its costumes get the original costume
  back), and what stays: rows another MV still uses, SIFAC stage library files, and MV files no
  installed MV claims. A review is blocked while a live or a profile showcase uses the song, or
  when a player does not own the original costume.
- **Remove this MV** asks once more, then stops the server, makes a restorable backup (every GL
  catalog, `userdata.db`, the song's files; its MV files move into the backup), removes the song in
  one transaction and, in the app, starts the server again if it was running. *Restore Database*
  brings it back; every kept backup keeps its own copy of the files a later removal deletes.
- What an MV file installed is taken from the install record that Install MV keeps, without the
  rows the install found already in the game; for older installs, from the same MV file in the MV
  folders, or worked out from the song ID. Rows that look like original game data are never removed.
  MV Studio songs go through MV Studio's own removal.
- If moving or deleting a file fails after the removal, the MV is still removed; the clean-up is
  finished the next time Remove MV or Install MV runs.
- Without the panel: Developer Menu → *Remove an installed MV* (`python3 mv_song_remove.py`).

## SIFAC songs and stages

**Install SIFAC songs and stages**, **SIFAC stages** and **Remove SIFAC songs and stages** (Server
content tab) work on one game region at a time, Global or Japan; each region has its own
installation.

- Both regions use the same numbers and the same files. Installing the songs in the second region
  downloads and converts nothing again, and removing them from one region leaves the packs, charts
  and player data the other one uses.
- The rows for the Japanese game are made from the same catalog (`sifac_region.py`): it has other
  names for the packs of the game itself. If its databases lack something a chosen song uses, nothing
  is changed and the message names what is missing.
- A song the Japanese game has too (the same jacket) gets the title, reading and credits it has
  there, with "(SIFAC nnnn)" after the title. The others keep the title of the catalog.
- While a song has the same stage in all three slots, the slots share one 3D asset (live × 100 + 1).
  As soon as one differs, each has its own: + 1 outdoor, + 2 hall, + 3 special.
- Players' accounts are the same in both regions. A login leaves out what a region does not have: an
  unfinished live of such a song is offered again where the song still is, and is given up when the
  song is removed from both.
- Start the server once before installing songs for the Japanese game. The server prepares its
  databases at the first start and leaves databases alone that something else has changed.
- The songs stay in their region: the copy of Japanese content into the Global databases at the
  server start leaves them out, and Global clients download nothing because of them.
- A client that downloads its SIFAC cue data reads `/sifac/runtime/...` (Global) or
  `/sifac/runtime/jp/...` (Japan); see `sifac_runtime_data.py`.
- **Update or repair SIFAC songs and stages** runs the first two rows of the install list as a tool
  of its own: what is installed (the default), or all songs and stages. An installation keeps its
  choice about the files for Android clients.

### Converted arcade charts

**Install converted SIFAC charts** and **Remove converted SIFAC charts** give installed SIFAC songs
the charts of the arcade game for Beginner, Intermediate and Advanced and take them out again
(`sifac_charts.py`; `docs/sifac_charts.ko.md`).

- The chart package is the ZIP file that `sifac_chart_convert.py` writes on a computer that has the
  original song archives. Put it in `sukusta/sifac` or the add-ons folder; the form lists the ZIP
  files there that are chart packages once songs are chosen.
- These two tools have no region: the regions share the chart files, so one run serves every region
  that has the song. The first row of the song list says how many songs of each region have
  converted charts.
- Everything is checked and tried before the server is stopped. A package that cannot be installed,
  or that changes nothing, leaves the server running.
- **Remove SIFAC songs and stages** takes the converted charts of the chosen songs out first, in its
  region; the other region keeps its own.
- While one region has a song's converted charts, the other region cannot add that song. Remove the
  converted charts, install the song there, then install the charts again.
- Without the panel: `python3 sifac_charts.py install --charts PATH`, `remove`, `status`.
