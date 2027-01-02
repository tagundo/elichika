"""Join two checked OCI image archives without executing them or rebuilding layers."""
import hashlib
import json
import os
import argparse
from pathlib import Path
import re
import tarfile


def digest(stream):
    return hashlib.file_digest(stream, "sha256").hexdigest()


def require(condition, reason):
    if not condition:
        raise ValueError(reason)


def blob(layout, desc):
    kind, code = desc["digest"].split(":")
    require(kind == "sha256" and re.fullmatch("[a-f0-9]{64}", code), "Invalid digest")
    path = layout / "blobs" / "sha256" / code
    with path.open("rb") as stream:
        require(path.stat().st_size == desc["size"] and digest(stream) == code, "Incorrect blob")
    return path


def load(layout, arch, revision, variant):
    archive = layout.parent / (arch + ".tar")
    with archive.open("rb") as stream:
        require(digest(stream) == archive.with_suffix(".sha256").read_text().split()[0], "Archive changed")
    with tarfile.open(archive) as tar:
        index = json.load(tar.extractfile("index.json"))
        for member in tar:
            if member.isfile() and re.fullmatch("blobs/sha256/[a-f0-9]{64}", member.name):
                target = layout / member.name
                if not target.exists():
                    tar.extract(member, layout, filter="data")
    entry, = index["manifests"]
    manifest = json.loads(blob(layout, entry).read_bytes())
    require(manifest["mediaType"] == "application/vnd.oci.image.manifest.v1+json", "Expected one OCI image")
    config = json.loads(blob(layout, manifest["config"]).read_bytes())
    require(config["architecture"] == arch and config["os"] == "linux", "Wrong platform")
    settings = config["config"]
    labels = settings["Labels"]
    require(labels.get("io.elichika.variant") == variant, "Wrong image edition")
    if variant == "tools":
        require(settings.get("User") == "1000:1000" and settings["Entrypoint"][-1].endswith("/runtime.py"), "Tools startup")
        require(set(settings["ExposedPorts"]) == {"8080/tcp", "8770/tcp", "8772/tcp"}, "Tools ports")
    else:
        require(not settings.get("ExposedPorts") and not settings.get("User"), "Legacy launch settings")
        require(settings["WorkingDir"].rstrip("/") == "/root/elichika", "Legacy working directory")
        if variant == "latest":
            require(settings["Entrypoint"] == ["/usr/local/bin/elichika-start"], "Combined startup")
            require("ELICHIKA_TOOLS_ENABLED=false" in settings["Env"], "Tools must be opt-in")
        else:
            require(settings["Entrypoint"] == ["/root/elichika/elichika", "rebuild_assets", "keep_alive"], "Server startup")
    require(labels["org.opencontainers.image.revision"] == revision, "Source mismatch")
    require(labels["org.opencontainers.image.source"] == "https://github.com/tagundo/elichika", "Wrong repository")
    for layer in manifest["layers"]:
        blob(layout, layer)
    return dict(mediaType=manifest["mediaType"], digest=entry["digest"], size=entry["size"],
                platform={"os": "linux", "architecture": arch})


def assemble(root, revision, variant):
    layout = root / "layout"
    (layout / "blobs" / "sha256").mkdir(parents=True)
    media = "application/vnd.oci.image.index.v1+json"
    manifests = [load(layout, arch, revision, variant) for arch in ("amd64", "arm64")]
    index = json.dumps(dict(schemaVersion=2, mediaType=media, manifests=manifests),
                       separators=(",", ":")).encode()
    code = hashlib.sha256(index).hexdigest()
    (layout / "blobs" / "sha256" / code).write_bytes(index)
    desc = dict(mediaType=media, digest="sha256:" + code, size=len(index),
                annotations={"org.opencontainers.image.ref.name": variant})
    (layout / "index.json").write_text(json.dumps(dict(schemaVersion=2, manifests=[desc])))
    (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    print(index.decode())


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("root", type=Path)
    args = parser.parse_args()
    for variant in ("server", "tools", "latest"):
        assemble(args.root / variant, os.environ["VALIDATED_SHA"], variant)
