"""Join two checked OCI image archives without executing them or rebuilding layers."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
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


def load(layout, arch, revision):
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
    labels = config["config"]["Labels"]
    require(labels["org.opencontainers.image.revision"] == revision, "Source mismatch")
    require(labels["org.opencontainers.image.source"] == "https://github.com/tagundo/elichika", "Wrong repository")
    for layer in manifest["layers"]:
        blob(layout, layer)
    return dict(mediaType=manifest["mediaType"], digest=entry["digest"], size=entry["size"],
                platform={"os": "linux", "architecture": arch})


def assemble(root, revision):
    layout = root / "layout"
    (layout / "blobs" / "sha256").mkdir(parents=True)
    media = "application/vnd.oci.image.index.v1+json"
    manifests = [load(layout, arch, revision) for arch in ("amd64", "arm64")]
    index = json.dumps(dict(schemaVersion=2, mediaType=media, manifests=manifests),
                       separators=(",", ":")).encode()
    code = hashlib.sha256(index).hexdigest()
    (layout / "blobs" / "sha256" / code).write_bytes(index)
    desc = dict(mediaType=media, digest="sha256:" + code, size=len(index),
                annotations={"org.opencontainers.image.ref.name": "tools"})
    (layout / "index.json").write_text(json.dumps(dict(schemaVersion=2, manifests=[desc])))
    (layout / "oci-layout").write_text('{"imageLayoutVersion":"1.0.0"}')
    print(index.decode())


if __name__ == "__main__":
    assemble(Path(sys.argv[1]), os.environ["VALIDATED_SHA"])
