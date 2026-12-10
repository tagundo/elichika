# Elichika with Docker

*This is advanced usage: you should know what Docker is and how to use it.*

A ready image for `linux/amd64` and `linux/arm64` (most Synology and other NAS models, Raspberry Pi) is published at `ghcr.io/tagundo/elichika` each time `main` changes.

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

To build the image yourself instead, run `docker compose build` in the `docker` folder. The build context is the repository root.

The admin WebUI is at `http://<host>:8080/webui/admin`.

## What is kept in `/data`

- `userdata.db`: the accounts.
- `serverdata.db`: the server data, including installed mods.
- `config.json`: the server settings.

Everything else is rebuilt when the container starts. If the CDN cache is on, downloaded game packs go to the container's `static/` folder and are downloaded again after the container is recreated. To keep them, set `cdn_cache_dir` in `config.json` to a folder under `/data`, for example `/data/packs`.

## Updating

Back up the `data` folder first, or export your accounts in the WebUI. Then:

```
docker compose pull
docker compose up -d
```

Without Compose, `docker pull ghcr.io/tagundo/elichika:latest`, then remove the container and start it again with the same `docker run` command.

## Game clients on other devices

The game clients from the Elichika releases connect to `localhost:8080`, the phone itself. To play against a server on another machine, the client must reach that machine's port 8080, for example with a client patched to that address or a port forward on the phone. There is no built-in setting for this yet.
