## Highlights

- **Remove MV.** The Server content tab can remove an MV installed from an MV file or made in MV Studio. **Review removal** lists what will go. A backup of the game and player data is made first. Only what the install added is removed; the original game song stays. Decks that used the MV's costume get an original costume back, and an interrupted removal resumes later.
- **Smaller game data download after mods, and on iPhone/iPad.** When the installed game data differs from the stock data (for example after installing mods), and in the iPhone/iPad app, the download lists still held about 1 GB of JP files that no Global song, card, screen or master data reads. They are left out now: the Light download is about 4.4 GB instead of 5.3 GB, and the full download about 16.4 GB instead of 17.4 GB. Stock Global files are untouched, and a stock Android install already used the smaller lists. It applies at the next server start.
- **Faster archive.org downloads.** Connections stay open, archive.org's file servers are remembered, and 8 files download at a time by default (up to 32; before, the server allowed at most 4). Existing installs keep their saved number: change **Concurrent Archive.org pack downloads** in the Server tab → Config Editor. In-game downloads keep more connections open.
- **MV-only songs no longer hang.** Playing the MV of a song with only an Advanced chart no longer stops at "Now Loading" when Beginner or Intermediate was the last difficulty. Installed songs are fixed at the next server start.
- **Fixes.** Android **Add files** now works in every installer. A costume retired by an MV update is replaced by the original everywhere. **Backup Database** rolls back an interrupted change before saving, and **Restore Database** removes leftover journal files.
- The SIFAC stage download is hidden while no SIFAC stage is published.

## Downloads

- **Android** uses the official update signing key. [Android build](https://github.com/tagundo/elichika/actions/runs/48503735559)
- **macOS** supports Apple Silicon on macOS 13 or later. The app is ad-hoc-signed. [Mac build](https://github.com/tagundo/elichika/actions/runs/48503738859)
- **iPhone and iPad** require re-signing through SideStore before sideloading. Physical iPhone and iPad gameplay remains untested. [IPA build](https://github.com/tagundo/elichika/actions/runs/48503735633)

Android and macOS use source `e7351c18d6a7e56c861088f1551e44ff68924680`. The IPA uses `1aeefed75e6a895bd9f8aa48fbfe33c68247d564`, which merges that source into the unified IPA branch. `SHA256SUMS` lists the checksums of the three installables.
