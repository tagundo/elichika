# elichika3

[2026.12.29.3 source map and verification](ci/official/2026.12.29.3/README.md) · [Release downloads](https://github.com/tagundo/elichika/releases/tag/v2026.12.29.3)

The Android Elichika manager supports both GL and JP. The original download
name includes GL for compatibility. Select a separate GL or JP game client.

This is a fork of [[tatara_hisoka/elichika]](https://gitlab.com/tatara_hisoka/elichika), which is based on [[arina999999997/elichika]](https://github.com/arina999999997/elichika) and originally derived from [[YumeMichi/elichika]](https://github.com/YumeMichi/elichika).

**Note**: This repository is intended for my personal use.

For modding support, I recommend using [[tatara_hisoka/elichika]](https://gitlab.com/tatara_hisoka/elichika).
For playing the game without mods, use [[arina999999997/elichika]](https://github.com/arina999999997/elichika).


## Installing
### Disclaimer about the client
The clients provided might not work on your specific devices. If it doesn't work, try using another device or an emulator.

Note that this part concern only this server implementation, and it only provide the easiest way to do things.

You should check out checkout the [LL hax docs](https://docs.sif.moe/sifas/) for clarification and general knowledge, as it explain things better (or it can lead you to places where you can ask questions).

### Android — standalone app (APK, easiest)
A single installable app runs the server **and** its dev/modding tools on your phone,
replacing the whole Termux setup. Grab the latest `elichika-*.apk` from the
[**Releases**](https://github.com/tagundo/elichika/releases) page.

1. Install it (allow "Install unknown apps" for your browser/file manager when asked).
2. Open **elichika**, grant storage permission, tap **Start** — the server runs at
   `127.0.0.1:8080` as a foreground service. The in-app **Guide (❓)** explains the rest.
3. Point the SIFAS client at `127.0.0.1:8080` — that step is outside this app; see the
   [LL-hax wiki](https://carette.codeberg.page/ll-hax-docs/sifas/).

Three WebView tabs expose the server Web UI, the dev tools and the SIFAS modding tools.
All community builds share one signing key, so a newer APK installs over an older one.
The APK is built by GitHub Actions (see `.github/workflows/android.yml`, `android/README.md`).

> Fan-made, not affiliated with Bushiroad / KLab; for personal, educational use.

### Docker on a NAS

Choose a tag of `ghcr.io/tagundo/elichika` on Linux AMD64 or ARM64.

| Tag | Default startup | Use it for |
| --- | --- | --- |
| `latest` | Game server and WebUI on 8080 | Existing server setups. Tools are bundled and disabled by default. |
| `server` | Game server and WebUI on 8080 | Smaller downloads without the Python editors. |
| `tools` | Server and both authenticated panels | Existing NAS tools setups with their current Compose files. |

Existing `latest` users can keep their Compose file and `/data` mount. The admin page is
`/webui/admin/`. A 404 at `/` is normal. Back up your data before updating.

To enable **Dev tools** (8772) and **Modding tools** (8770) on `latest`, follow the
[NAS setup](docs/docker.md#nas-tools-edition). The [tools Compose file](docker/docker-compose.tools.yml)
sets `ELICHIKA_TOOLS_ENABLED=true`, runs as an unprivileged user and mounts a dedicated
library and credentials. Publishing ports alone does not enable the tools. Use SSH forwarding
or HTTPS on a trusted LAN. Keep all three ports off the public internet.

For SIFAC stage cues on standalone iOS clients, follow the
[NAS SIFAC setup](docs/docker.md#sifac-on-the-nas) and check both regions on the Server page.

### macOS — standalone Apple Silicon app
The macOS companion bundles the server, Python tools and shared 3D editor in
`Elichika.app` for macOS 13 or later. It uses native file panels, menus and server
controls, with no separate Python or Go installation. See the
[macOS build, downloads and usage guide](macos/README.md) for review artifacts
and validation details.

### Android — Termux (manual)
To install the server manually, first install termux, you can get it from [f-droid](https://f-droid.org/en/packages/com.termux/) or [github](https://github.com/termux/termux-app#github). Note that the google play store version will most likely NOT WORK.

Then run the install script inside termux, this will take care of everything:
```
curl -L https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/install.sh | bash
```

To run a command, copy (or type) it and hit the enter button.
### PC (Windows, Linux, MacOS)
You can setup the server in a desktop machine to play on android or ios.

#### Setup manually
Install git and go, and then use the same install script with termux (on Windows, run inside git bash or some other linux shell emulator):

```
curl -L https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/install.sh | bash
```

This will leave some trashes, so you can clone the respository and build manually, look at the scripts for the necessary steps.

## Running the server
After installing, you need to run the server to play using the following command:

```
~/run_elichika3
```

If you have GUI for Windows/Linux, you can also just run the executable directly.

Note that whenever you want to play, the server need to be on, so if you already closed termux or the server, you will have to run it again.

### Double-click the menu (macOS / Windows)
If you'd rather not type anything in a terminal, the install folder ships with double-click launchers for the menu (run server, update, downloads, dev/mod tools, ...):

- **macOS**: double-click `elichika_menu.command` inside the install folder.
- **Windows**: double-click `elichika_menu.cmd` inside the install folder (it uses the Git Bash that comes with Git for Windows).

After installing/updating, a matching shortcut is also placed on your **Desktop** (`menu_elichika3.command` on macOS, `menu_elichika3.cmd` on Windows), so you can open the menu without digging into the folder. From there, pick `1` to run the server (press **Ctrl+C** while it's running to stop it and return to the menu — there is no separate "stop server" entry anymore), or `2` to update.

## Updating the server
The easiest way on macOS/Windows (and Linux/Android too) is straight from the
**menu**: open it (double-click the launcher, or run `~/menu_elichika3`) and
choose **`2. Update Server`**, then pick the normal or basic update below. Both
keep your data. You can also run either update directly from the command line.

There are 2 ways to update the server:

- The basic update is more stable but will take longer because it will be downloading more stuff and rebuilding more stuff.
- The normal update is faster, but if your server version is too old, something might break.

Regardless of what update methods you want, it is also a good idea to backup ``userdata.db`` or to export your data (with the WebUI) before doing this, as updating from a too old version might result in breaking changes anyway.


### Basic update
You can update the server using a basic update logic:

```
curl -L https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/basic_update.sh | bash
```

If you have a new enough version, you can also run:

```
~/basic_update_elichika3
```
to do the same thing.

The basic update basically backup your data, reinstall, and then restore your data. This will work for pretty much every version, but it can be slower than the normal update.

### Normal update
If you update the server regularly, then you can use the normal update and it should work:

```
curl -L https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/update.sh | bash
```

If your version is new enough, then running:

```
~/update_elichika3
```

would be enough.

## Test build (Test branch)
If you want to try the `Test` branch without disturbing your stable install, you can install it into a **separate** directory (`elichika3_test`). The stable (`elichika3`) and test (`elichika3_test`) installs are independent and can coexist, each with its own shortcuts.

To install the test build (the installer is fetched from `main`; it clones the `Test` branch's code):

```
curl -L https://raw.githubusercontent.com/tagundo/elichika/refs/heads/main/bin/install_test.sh | bash
```

This creates a parallel set of shortcuts so it's easy to use from Termux on Android:

```
~/run_elichika3_test            # run the test server
~/menu_elichika3_test           # open the menu for the test build
~/update_elichika3_test         # normal update (pulls the Test branch)
~/basic_update_elichika3_test   # basic update (reinstalls from the Test branch)
```

The update commands work exactly like the stable ones, except they track the `Test` branch and operate on the `elichika3_test` directory. As with the stable build, backing up `userdata.db` (or exporting via the WebUI) before updating is recommended.

## Playing the game
With the server running, and the client network setup correctly, simply open the game and play.

The first time you login, you will be given a random user id. If you wish to, you can use the transfer account to obtain a specific user id.

### Multi accounts / Account transfer
You can use the account transfer system to switch / create account. Select ``transfer with password``. 
![Transfer system](docs/images/transfer_1.png)

Enter your user / player id and a password:

- UserId is an non-negative integer with at most 9 digits.
- If user is in the database, password will be checked against the stored password.
- Otherwise a new account with that player id and password.
    - You can also leave the password empty.
    - If you are not running the server yourself, it's highly recommended that you setup a password, because other user can take over your account if they know your user id.
    - Passwords are securely stored with bcrypt.

![Set the id and password](docs/images/transfer_2.png)

After that, confirm the transfer and you can login with the new user id.

![Confirm transfer](docs/images/transfer_3.png)

At any point, you can use the transfer id system inside the game to change your password.

![Use the system](docs/images/transfer_4.png)
![Set up new password](docs/images/transfer_5.png)
![Result](docs/images/transfer_6.png)

### Client version
You can use both the Japanese and Global client for the same server (and the same database).

However, it's recommended to not play one account (user id) in both Japanese and Global client, because some contents are exclusive to only 1 server, and will cause the client to freeze.

### Multi devices
You can use multiple devices to play the game from one server, if you have set things up correctly.

Playing the game on another device while the current one is running will cause the current one to disconnect, preventing any error being done to your user data.

## WebUI
The WebUI allow you to interact with the server in a more direct way, both to change the server and to change your player data.

To use the WebUI, navigate to the relevant address using a web browser.

### Language
The WebUI interface runs in **English by default** and can switch to **한국어**
or **日本語**. Set the default with the `webui_language` option in the admin
Config Editor (or in `config.json`), and switch per-session with the language
selector in the admin panel — it adds `?l=en|ko|ja` to the URL. Untranslated
labels fall back to English. This is the *interface* language only; the in-game
data locale (cards, skills, events) is chosen separately via the `?l=` selector
in the user WebUI and is unaffected. WebUI interface strings are translated in
the [`i18n`](i18n/i18n.go) package, keyed by their English source text; the
admin panel is translated first, with the remaining pages filled in over time.

### Admin
The admin WebUI is used to change the server's behaviors.

It can be found at: `<server_address>/webui/admin`, which default to http://127.0.0.1:8080/webui/admin

To use the admin webui, you will need the admin password, but it is empty by default.

Checkout the various features for a detailed explaination of each of them.

To build a Live Addon from an installed song, see [Reuse a base live](docs/live_addon_reuse.md).

Detailed explanations of some config options:

- Server's address:

    - The address to host the server at.
    - Default to ``0.0.0.0:8080`` (server listen at port 8080 on all interfaces).

- CDN server's address:

    - The server for clients to download assets.
    - Default to  https://llsifas.imsofucking.gay/static/ (special thanks to sarah for hosting it).
    - `elichika` also has the ability to host the CDN itself:

        - To do this, put the relevant files in `elichika/static`:
          - For each package, the server expect it in `elichika/static/<package_name>`
        - Then set the CDN server address to the STRING (no protocol) `elichika` (or `elichika_tls` if you're using HTTPS).
        - This will automatically use whatever the address the client reach `elichika` with as the CDN server.
        - Aside from that, you can also just use the address like normal.
        - You should look into this if you want to further develop the game/server, as doing so might require redownloading things a lot.
    - You can also use other CDNs, but keep in mind that there are some requirements that need to be met, otherwise some download will result in errors.

- Cache CDN packs locally and serve them (`cdn_cache`):

    - When enabled, `elichika` stops handing the upstream CDN address to the client and serves every pack itself, acting as the CDN.
    - The first time a pack is needed, `elichika` downloads it from the CDN server's address (the upstream) into the cache directory and then serves it from there. Later requests are served straight from the cache without touching the network.
    - The cache directory is set by `cdn_cache_dir`:
        - Leave it empty (default) and packs are cached in the existing `static/` folder. This is the simplest option for PC/Docker, where no extra folder is needed.
        - On termux/Android it instead defaults to the shared sukusta folder (`~/storage/downloads/sukusta/packs`) so the cache is shared with the game and the `llas_asset_extractor.py` tooling; you can still set it explicitly. A leading `~/` is expanded to your home directory.
    - Lookup order when serving a pack is `<cdn_cache_dir>/` -> `static/` -> download from the upstream into `<cdn_cache_dir>/`.
    - This is useful if you want a local mirror that fills itself up on demand: keep the CDN server's address pointed at a real CDN (the upstream to pull from) and turn this on.

- Resource config:

    - The config of how the resources work on the server.
    - `original` means the resources behave like it would in the original server. Every action that cost resources will consume those resources.
    - `comfortable` is the default settings. Things like star gems, LP, AP are unlimited. The daily song play limit or the daily tap bond limit is also removed. This is the recommended settings if you just want to play and experience the game without all the money-making limitation.
    - `free` is the free settings. Generally, resources can only go up and not down.
    - Keep in mind that some resources/systems are not controlled by these settings, but they are pretty minor.
    - And this doesn't apply to the accessories (but apply to the accessory items).

- Default item count:

    - The amount of items to give a player to start with.
    - Default to a generous amount, but you can set it to 0 to have a more true experience.
    - A new account has this amount of every item from the start. On an older or imported account, an item that is missing gets this amount when it is obtained for the first time.

- Timezone:

    - The timezone for the daily reset, the birthdays and the login bonuses, as a name from the tz database such as `Asia/Seoul`.
    - Leave it empty (default) to use the timezone of the device the server runs on. In a container that has none, set the `TZ` environment variable or this setting.

- Game-data language(s) to load at startup (`locales`):

    - Which language(s) of game data the server builds into memory on start: Japanese / English / Korean / Chinese, or all of them (comma-separated, e.g. `ja` or `ja,en,zh,ko`).
    - Loading fewer languages makes the server start noticeably faster — pick the region(s) your client actually uses. Default is all four; an empty or invalid value safely falls back to all four.
    - On the Android app you can set this from **Settings → Game-data language** without opening the WebUI.


### User
The user WebUI has features to help you with playing the game:

- Doing things quickly in your account, or setting up a maxed account.
- Adding resources to skip the grind.
- Import / export data.
- Reset progress (per aspect: main / side / member / linkage / event story, DLP with its used cards and ranking scores), or — in the **Danger zone** at the bottom of the Reset Progress page — **reset the whole account to a fresh new-account state while keeping your login** (an *account* reset). Your saved login (authentication) and the take-over password are preserved, so the game client keeps talking to the server; only the account data is wiped. Installed mod costumes are server data and are NOT removed by this — use the app console's **Reset server** for that. This cannot be undone, so export a backup first if you might want it back.

It can be located at: `<server_address>/webui/user`, which default to http://127.0.0.1:8080/webui/user

Check out the user [docs](webui/user/README.md) for more details.

Note that the user WebUI is not an account data editor, something like that might be developed later on.

### Dev and modding tools
The Android app runs these panels locally on the phone. On a NAS, use the
[tools Compose file](docker/docker-compose.tools.yml) and follow the [setup guide](docs/docker.md#nas-tools-edition).
The two installations have separate accounts and files.

**Dev tools (`:8772`)** — database and content management

- Extract / decrypt costume models out of the game packs into the shared `extracted/` folder (pick several costumes at once; an irochi colour variant comes out as a ready-to-use recoloured model). A disk index cache makes repeat extractions fast.
- Install costume / live / card / tower / DB add-on zips (multi-select for costume).
  A costume works in the Android and in the iOS game (iPhone, iPad, Mac) after its installation, whichever of the two its files were made for: Elichika makes the other version. Installing the ZIP again adds a version that an earlier installation left out. Cards are added to the Japanese game only, on Android and iOS.
- Install MV timeline packs and old live camera timeline ZIPs from their separate panels. They are checked against the original MV, work in the Android and in the iOS game, and Restore MV timeline undoes them.
- Make costumes that earlier versions installed for one game only work in both: a line above the costume tools says how many there are. The ZIPs are not needed.
- Clone a costume onto another character.
- Back up and restore all databases, and clear the downloaded pack cache (installed mods are kept).

**Console (advanced)** — **Reset server (remove mods)**: restores the original (vanilla) game data bundled with the APK, removing every installed or cloned mod costume / live / card, and resets all accounts to a new-account state. Logins are kept, so the game client keeps working against the freshly reset server. Settings, downloaded game packs and your files under `Download/sukusta` are untouched. This cannot be undone — make a DB backup and export your account first if unsure.

**Modding tools (`:8770`)** — edit the extracted 3D costume bundles in your library

- Costume transplant (wear one character's costume on another, with thigh and skin-tone matching), part transplant, and costume recolour (irochi, single or folder-batch).
- Mesh / skeleton tweaks: breast size & jiggle, skirt length, hip size, thigh, node scaling, swing collider.
- Texture import (ASTC on-device via a bundled encoder) and costume packer.

Edited bundles are written where the game and the other tools can find them and open in AssetStudio.

## More docs
Checkout the [docs](https://github.com/tagundo/elichika/tree/master/docs) for more details on the server and how to do more advanced stuffs.

Docs can also be found in relevant package in `.md` files. 

## Credit
Special thanks to the LL Hax community in general for:

- Archiving and hosting database / assets
- General and specific knowledges about the game

Even more special thanks for the specific individuals or groups (in no particular order):

- YumeMichi for original elichika.
- arina999999997 for fork elichika.
- triangle for informations and scripts to encode/decode database, for patching the iOS clients, for daily theater logs, for databases across all versions, and for various missing asset files.
- gam for various missing asset files.
- [SIFAStheatre](https://twitter.com/SIFAStheatre) and [Idol Story](https://twitter.com/idoldotst) for Daily theater English tranlation and for the original Japanese transcript.
- ethan for hosting various resource, for hosting a public testing server, and for help with docker.
- [yunimoo](https://github.com/yunimoo) for help with docker, and for resolving TODOs.
- rayfirefirst, cppo for various cryptographic keys.
- tungnotpunk for iOS client and help with network structure.
- Suyooo for the very helpful [SIFAS wiki](https://suyo.be/sifas/wiki/), for providing more accurate stage data, and for the bad word lists.
- sarah for hosting public Internet CDN.
- AuahDark for helping with the embedded client development.
- Caret for the LL Hax discord.
- Yousifrill for drawing body texture.
- [NishikinoClinic](https://x.com/NishikinoClinic) for SIFAS Tool.
- [AyakaMods](https://ayakamods.com/games/love-live-school-idol-festival-all-stars.217/) for SIFAS modpage.
- [dark lord](https://github.com/NaufalFajri) for contribute.
- [Ethan Wolfe](https://github.com/eman1can) for SIFAS-lesson-data.
- And other people who more than deserve to be here.

## Disclaimer
This repository is designed for single player of SIFAS only.
