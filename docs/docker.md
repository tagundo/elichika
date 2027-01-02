# Elichika with Docker

Use **one container per data directory**. All three tags of `ghcr.io/tagundo/elichika`
support `linux/amd64` and `linux/arm64`.

| Tag | Normal startup | Tools | Fixed tag for a published build |
| --- | --- | --- | --- |
| `latest` | Existing server and WebUI | Opt in with the tools configuration | `<full commit SHA>` |
| `server` | Same server and WebUI | Omitted to save space | `server-<full commit SHA>` |
| `tools` | Existing NAS tools launcher | Enabled by default | `tools-<full commit SHA>` |

**Already using latest?** No new settings, passwords or mounts are needed for the default
server. The download is larger. To use the smaller image, replace only `:latest` with
`:server` in your image name, keep the same volume and recreate the container.
Existing `:tools` users can keep their image name, non-root user, library and credentials.
An image pinned by digest stays on that build until you update the digest.

On `latest`, an unset or empty `ELICHIKA_TOOLS_ENABLED` or the literal `false` starts the
classic server. Only `true` starts the [authenticated tools](#nas-tools-edition). Other
values stop startup. Opening 8772 and 8770 alone does not enable anything. Remove any
router forwards for the panels. The server's own WebUI uses separate credentials.

## Run the published image

```
mkdir elichika && cd elichika
docker run -d --name elichika -p 8080:8080 -v "$PWD/data:/data" --restart unless-stopped ghcr.io/tagundo/elichika:latest
```

Or with Docker Compose, from the `docker` folder of this repository:

```
docker compose pull
docker compose up -d
```

For a local build of the published targets, run `git submodule update --init -- assets modtools`
at the repository root. Use `docker build -f docker/Dockerfile.tools --target latest -t elichika:local .`
or select the `server` or `tools` target. The original standalone `docker/Dockerfile` still
provides a server-only source build without the Python modules.

The admin WebUI is at `http://<host>:8080/webui/admin`.

## Default server storage in `/data`

- `userdata.db`: the accounts.
- `serverdata.db`: the server data, including installed mods.
- `config.json`: the server settings.

Everything else is rebuilt when the container starts. If the CDN cache is on, downloaded game packs go to the container's `static/` folder and are downloaded again after the container is recreated. To keep them, set `cdn_cache_dir` in `config.json` to a folder under `/data`, for example `/data/packs`.

## Updating the published server

Back up the `data` folder first, or export your accounts in the WebUI. Then:

```
docker compose pull
docker compose up -d
```

Without Compose, `docker pull ghcr.io/tagundo/elichika:latest`, then remove the container and start it again with the same `docker run` command.

## Game clients on other devices

The game clients from the Elichika releases connect to `localhost:8080`, the phone itself. To play against a server on another machine, the client must reach that machine's port 8080, for example with a client patched to that address or a port forward on the phone. There is no built-in setting for this yet.

## NAS tools edition

This mode is available on `latest` and `tools`. It uses the same Python tool registries
and web assets as the app. The browser handles WebGL. The NAS runs the game server, converters,
database jobs and storage. Native game playback, phone file pickers and the in-game MP4 recorder
are separate client features.

| Service | Default browser URL on your computer with SSH forwarding |
| --- | --- |
| Dev tools | <http://127.0.0.1:8772/> |
| Server status and manual start | <http://127.0.0.1:8772/server> |
| Modding tools, 3D model and 3D MV | <http://127.0.0.1:8770/> |
| Game WebUI, with its own credentials | <http://127.0.0.1:8080/webui/admin/> |

A 404 on port 8080 at `/` is normal. Use the exact host, protocol and port. Each tools port
has its own browser login prompt. Both use HTTP Basic with user **admin** and the random
password generated below. This account controls all accounts, game data, settings exposed
by the tools and shared files. Use it only for one trusted administrator.

### Prepare the checkout and writable folders

Use Docker Compose v2 and BuildKit on a 64-bit Linux host. The first build can take longer on ARM64 because UnityPy may compile from source. Run the following as an ordinary
user with Docker access from a clean checkout of this version. The two pinned submodules are required only for a local build. Keep private inputs and local modifications outside the build tree.

```sh
cd docker
umask 077
mkdir -p data library tools-secrets
chmod 700 data library tools-secrets
test -f tools-secrets/password || openssl rand -hex 32 > tools-secrets/password
chmod 600 tools-secrets/password
```

The tools Compose file defaults to UID and GID 1000. If the owner on your NAS differs, put that
non-root user's numeric IDs in `docker/.env` as `TOOLS_UID=1026` and `TOOLS_GID=100`, for
example. Both writable directories and the password file must be accessible to that user.
Check the container's mapped UID on rootless Docker or hosts with user namespaces. Do not
make the password world-readable or run the container as root to work around permissions.
Read the password locally in a private terminal or password manager. Never paste it into a URL,
an issue or a Compose file.

**Migrating from another container** — Stop the previous server, including any automatic restart
policy, before copying data. Back up its whole data directory, configuration and custom assets.
For a trial migration, use a copy in the new `docker/data` folder. The old server-only image
keeps some files outside its volume. Preserve any custom files there before removing the old
container. Keep the original installation for rollback. Never run two servers on the same files.
Existing configurations must listen on `0.0.0.0:8080` inside the container. Docker controls
which host IPs are published.

### Switching from server mode to tools mode

1. Stop the server. Keep an offline copy of the entire volume and the previous image digest.
   If the previous container is still running, export any custom material outside `/data` before removing it.
2. Try the tools configuration on a copy. Check ownership of the **files inside** the copy as well
   as its directories. The default server can create root-owned databases. Give the dedicated,
   non-root tools user read/write access to the copy and the library. Keep the secrets mount read-only.
3. Use the tools Compose file below. It sets `ELICHIKA_TOOLS_ENABLED=true` in the container.
   A variable in `.env` alone is not passed through by the original server Compose file.
   Tools mode stores its editable assets in `/data/assets` and may require several GB of free space.
4. Verify your accounts, settings and both tool logins before retiring the old installation.
   For rollback, stop the tools container and restore the original volume with the previous
   image and Compose configuration. Switching off the panels does not migrate edited assets
   back into the server-only image.

### Start with SSH forwarding

Set `ELICHIKA_TOOLS_IMAGE=ghcr.io/tagundo/elichika:latest` in `docker/.env` for the combined image.
The existing `ELICHIKA_TOOLS_IMAGE=ghcr.io/tagundo/elichika:tools` setting also works.
From the `docker` folder run

```sh
docker compose -f docker-compose.tools.yml config --quiet
docker compose -f docker-compose.tools.yml pull --policy always
docker compose -f docker-compose.tools.yml up --no-build -d
docker compose -f docker-compose.tools.yml logs --tail 50
```

For a **local build**, leave `ELICHIKA_TOOLS_IMAGE` unset. From the repository root run
`git submodule update --init -- assets modtools`, then in `docker` run
`docker compose -f docker-compose.tools.yml up --build -d`. Keep the source clean.

On your computer, substitute your NAS login and address. Keep this SSH session open.

```sh
ssh -N -o ExitOnForwardFailure=yes \
  -L 127.0.0.1:8772:127.0.0.1:8772 \
  -L 127.0.0.1:8770:127.0.0.1:8770 \
  -L 127.0.0.1:8080:127.0.0.1:8080 user@192.168.1.20
```

Open the URLs in the table above. Leave `ELICHIKA_TOOLS_IP` unset for this method. Keep Docker
up to date, use a dedicated Docker network and keep untrusted containers off it. Do not publish
the HTTP tools on a LAN interface or proxy them onto the public internet.

### Direct HTTPS on a trusted LAN

If SSH forwarding is inconvenient, choose the NAS's fixed IPv4 address. Set
`ELICHIKA_TOOLS_IP=192.168.1.20` in `docker/.env` and supply a trusted certificate chain
as `tools-secrets/cert.pem` plus its matching unencrypted private key as
`tools-secrets/key.pem` (mode 600). The certificate needs the chosen IP as an IP subject
alternative name. For a private test certificate, substitute your real NAS address and run
this once in the `docker` folder if there is no existing key pair.

```sh
umask 077
test ! -e tools-secrets/key.pem && test ! -e tools-secrets/cert.pem &&
  openssl req -x509 -newkey rsa:3072 -nodes -days 90 \
    -subj /CN=192.168.1.20 -addext subjectAltName=IP:192.168.1.20 \
    -keyout tools-secrets/key.pem -out tools-secrets/cert.pem
openssl x509 -in tools-secrets/cert.pem -noout -fingerprint -sha256
docker compose -f docker-compose.tools.yml up -d --force-recreate
```

Trust only the public certificate on the administrator's machine after checking its fingerprint
over a trusted channel. Renew it before expiry. Use `https://192.168.1.20:8772/` and
`https://192.168.1.20:8770/`. A missing password or missing LAN certificate prevents startup.
The gateway rejects a different host, port or request origin. DNS aliases, path prefixes and
reverse proxies that change the origin are unsupported. Allow only your administration device
through the NAS firewall and verify Docker's published-port firewall rules.

Port 8080 stays on loopback unless you explicitly set `ELICHIKA_GAME_IP` to the NAS LAN IP.
The tools password and TLS cover only ports 8772 and 8770. Set independent WebUI credentials
and firewall rules before sharing 8080. Never forward any of the three ports from the internet.

### Files, updates and recovery

- `./data` holds the private server state, including `assets`, databases, WebUI, configuration,
  caches and `backup_db`. The pinned game databases are copied on first use. Existing files are
  preserved across recreation. A partial GL or JP database tree stops startup. Allow storage for
  both the working databases and backups. Back up the entire directory while stopped.
- `./library` is the dedicated workspace the browser may browse, upload to and download from.
  **Add files** in Dev tools places add-ons in `addons/`. Model extractions and edited files
  use `extracted/`, `modded/`, `mods/` and `suit/`. Use the browser to transfer files.
  Never mount a whole NAS share, home, host root, Docker socket or secret directory here.
  Exclude other writers. Avoid symlinks, devices, external hard links and nested mounts.
  Server-side tools still use the private database through their specific operations.
- `./tools-secrets` is read-only inside the container. To rotate the password, replace the file
  with a new 32-byte random hex string, keep permissions restricted, then recreate the container.
  Browsers cache Basic credentials. Close the private browsing session after use.
- Supply your own game packs, model files and required SIFAC kit through the normal tools.
  The image includes the editing code and codec helpers. External downloads and update checks
  need outbound connectivity. Only install trusted ZIP and SQL files. SQL imports can change
  game tables. The NAS importer blocks database attachments, PRAGMA statements and extension loading.
- Both panels share one maintenance lock. Wait for **Running** on the Server page after initial
  preparation. Jobs that require offline access stop the managed server. A backup or restore
  can leave it stopped. A failed installation stays stopped for inspection. Review the live log,
  restore a known good backup if necessary, then choose **Server → Start server**. Wait for
  active jobs before stopping Compose. Never force a restart while files are being written.
- For an upgrade, stop Compose, take a snapshot of both writable folders, update the checkout
  and pull the new tools tag or rebuild with the updated submodules, then recreate the tools container. Existing game files and WebUI assets
  are preserved. Check release-specific migration instructions before changing the asset baseline.
  Keep the existing secret directory private and outside backups you share.

### Costume editing on port 8770

When transplanting parts, the model editor can fit head ornaments and optionally remove
the original hair colour painted into them. Check the trim in the 3D preview before saving.
Swinging hair parts transferred to the Body mesh follow the head without independent swing.
Automatic empty UV placement tries 100% first and reports the scale used. The preview
respects cutout and blended materials. Check the saved costume in the intended game client too.

### SIFAC on the NAS

1. In **Dev tools** on port 8772, open the SIFAC song and stage installer. Supply your
   trusted `sifac-kit.zip` and the required song and stage files. Select the region and
   install the songs. Repeat for the other region if needed.
2. Standalone iOS clients that read stage cues from the server also need a compatible
   `sifac-runtime.zip`. Use **Add files** in the same installer to upload it once. You
   can also place it in `addons/` on the library volume while the container is stopped.
   Leave the file there for future repairs. Use the runtime archive from your own matching
   build. The song kit, Android-only inputs and chart archive cannot supply these cues.
3. Check **SIFAC stage cues** at `/server` on port 8772. Each region shows **no installed
   songs**, **missing**, **ready** or **update failed**. An upload waits for active jobs
   to finish. If verification fails, check the archive and upload the compatible file again.
   The previous verified set stays available. A running server alone does not confirm that
   the client can fetch cues.
4. Use the stage selector on port 8772 to set the hall, outdoor and special slots per
   song and region. Wait for **Running** before reconnecting the game from the title screen.
   The stage assignments also determine the models used in MV Studio on port 8770.

The tools verify the pinned index and all listed files locally. They refresh the client
stage mapping after an installation, stage change or database restore. No NAS shell command
is required. The tools image does not redistribute the runtime archive or game assets.

The signed update catalog accepts schema 1 with minimum app and game versions up to
`2027010104` and `2026122426` respectively. An incompatible offer requires an upgrade.
The last verified kit stays active.

### Validation

Run `go test ./docker/tools` and
`PYTHONPATH=.:modtools python3 -m unittest docker.tools.test_runtime` from the checkout root.
For the real image test, use a **disposable**, fresh installation on an isolated host with
ports 8770 and 8772 free. The smoke test uploads sample files, stops the game, backs up and
restores the test databases and restarts the game. Never run it on your real installation.

```sh
python3 docker/tools/smoke.py --disposable --password docker/tools-secrets/password
```

For the LAN test add `--host 192.168.1.20 --ca docker/tools-secrets/cert.pem` or supply the
issuing CA certificate. A successful run verifies authenticated requests, rejected requests,
library boundaries, both upload paths, GL and JP catalogs, the codec probe, job events and restart.
