"""Exercise Elichika's real signed loopback protocol for stock GL Android song 12035."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import hashlib
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time
import urllib.parse
import urllib.request

from archive_https import PublicHTTP

SESSION_SHA = "7d092bbe178b2502f3776d08aefc097826a8b163ea7913b399a0a771a922b6f0"
GL = Path("assets/db/gl")
RESOURCE_LIMIT = 20_000_000


class ProbeFailure(Exception):
    pass


def check(value, status):
    if not value:
        raise ProbeFailure(status)


def file_hash(path):
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def loopback_port():
    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        return server.getsockname()[1]


def protocol_module(path):
    spec = importlib.util.spec_from_file_location("existing_elichika_game_probe", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def assets_for_session(manifest, archive, cache, byte_limit=RESOURCE_LIMIT):
    check(archive["profile"] == "gl/android/en", "The physical inventory is not GL Android English")
    profiles = {row["name"]: row for row in archive["objects"]}
    packs = manifest["packs"]
    check(sum(row["bytes"] for row in packs) <= byte_limit, "The selected fixture exceeds its fetch budget")

    def fetch(pack):
        source = profiles[pack["name"]]
        check((source["size"], source["sha256"]) == (pack["bytes"], pack["sha256"]), "Pack provenance differs")
        with PublicHTTP().open(source["url"], source["size"]) as handle:
            raw = handle.read(source["size"] + 1)
        check(len(raw) == pack["bytes"] and hashlib.sha256(raw).hexdigest() == pack["sha256"],
              "Downloaded original pack did not match its audit")
        (cache / pack["name"]).write_bytes(raw)

    with ThreadPoolExecutor(max_workers=4) as workers:
        list(workers.map(fetch, packs))


def fixture_data(product, root, golden):
    for name in ("masterdata.db", "asset_a_en.db"):
        fingerprint = "masterdataSha256" if name == "masterdata.db" else "assetCatalogSha256"
        check(file_hash(product / GL / name) == golden["catalog"][fingerprint], "Installed GL source identity differs")
    for name in ("assets", "server init jsons", "webui"):
        shutil.copytree(product / name, root / name, ignore=shutil.ignore_patterns(".git", "*.db-wal", "*.db-shm"))
    private = root / "privatekey.pem"
    public = root / "publickey.pem"
    subprocess.run(["openssl", "genpkey", "-algorithm", "RSA", "-pkeyopt", "rsa_keygen_bits:1024",
                    "-out", str(private)], check=True, stderr=subprocess.DEVNULL)
    subprocess.run(["openssl", "pkey", "-in", str(private), "-pubout", "-out", str(public)],
                   check=True, stderr=subprocess.DEVNULL)
    cache = root / "packs"
    cache.mkdir(mode=0o700)
    return cache


def wait_ready(process, origin, token, transport, timeout, log_path):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            with log_path.open("rb") as handle:
                handle.seek(max(0, log_path.stat().st_size - 12_288))
                tail = handle.read().decode(errors="replace")
            # Before readiness the source has no authorized protocol calls or player data.
            # Only report a bounded filesystem error and dependency class, never request text.
            summary = []
            for line in tail.splitlines():
                if "no such file or directory" in line:
                    path = re.search(r"(?:(?:assets|webui|server init jsons)/)?[A-Za-z0-9_. /-]{1,96}(?=: no such file or directory)", line)
                    if path:
                        summary.append("missing " + path[0].split("open ")[-1].split("stat ")[-1].strip())
                elif "no space left on device" in line:
                    summary.append("fixture storage exhausted")
                elif "permission denied" in line:
                    summary.append("fixture permission error")
                elif line.startswith("panic: "):
                    cause = line[7:].replace(str(log_path.parent), "<fixture>")
                    summary.append("server initialization panic: " + cause[:145])
            raise ProbeFailure("Go server exited before committing readiness" + (" (" + "; ".join(sorted(set(summary))) + ")" if summary else ""))
        try:
            with transport.open(origin + "/_elichika/ready", timeout=1) as response:
                body = json.loads(response.read(4096))
        except OSError:
            time.sleep(.25)
            continue
        check(body == {"ready": True, "token": token}, "A different process answered the readiness request")
        return
    raise ProbeFailure("The isolated Go server did not announce readiness")


def read_capped(transport, url, bound):
    with transport.open(url, timeout=45) as response:
        check(response.status == 200, "A local file was not available")
        raw = response.read(bound + 1)
    check(0 < len(raw) <= bound, "A local response exceeds its expected size")
    return raw


def read_client_manifest(transport, origin, root):
    name = "masterdata_a_en"
    local = (root / GL / name).read_bytes()
    check(len(local) >= 41 and hashlib.sha1(local[20:]).digest() == local[:20], "Published manifest checksum did not verify")
    body = io.BytesIO(local[20:])

    def prefix():
        size = body.read(1)
        check(bool(size), "The client manifest is truncated")
        value = body.read(size[0])
        check(len(value) == size[0], "The client manifest is truncated")
        return value.decode("ascii")

    version, language = prefix(), prefix()
    check(language == "en" and re.fullmatch(r"[0-9a-f]{16}", version), "Unexpected Android English manifest identity")
    references = [(prefix(), prefix()) for _ in range(body.read(1)[0])]
    cipher = {}
    for database, clear_hash in references:
        digest = body.read(20).hex()
        length = body.read(4)
        check(len(length) == 4 and database not in cipher and re.fullmatch(r"[A-Za-z0-9_.-]+\.db", database),
              "Invalid public database manifest reference")
        size = (int.from_bytes(length[1:], "little") << 7) + length[0]
        cipher[database] = (clear_hash, digest, size)
    check(not body.read(1), "The client manifest contains unexpected trailing data")
    public = origin + "/static/" + version + "/"
    check(read_capped(transport, public + name, 256 * 1024) == local, "The client-facing manifest differs from the prepared one")
    verified = {}
    for database in ("masterdata.db", "asset_a_en.db"):
        clear_hash, encrypted_hash, size = cipher[database]
        check(0 < size < 128_000_000, "Client database exceeds its fixture bound")
        with (root / GL / database).open("rb") as handle:
            actual = hashlib.file_digest(handle, "sha1").hexdigest()
        check(actual == clear_hash, "The client manifest describes a different installed database")
        data = read_capped(transport, public + database, size)
        check(len(data) == size and hashlib.sha1(data).hexdigest() == encrypted_hash,
              "Published client database bytes did not match the encrypted manifest")
        verified[database] = {"bytes": size, "clearSha1": clear_hash, "cipherSha1": encrypted_hash}
    return {"version": version, "language": language, "manifestSha256": hashlib.sha256(local).hexdigest(),
            "verifiedDatabases": verified, "referencedDatabases": len(references)}


def check_packages(client, transport, origin, plans, root):
    logical = {}
    with sqlite3.connect((root / GL / "asset_a_en.db").as_uri() + "?mode=ro", uri=True) as database:
        for pack in plans:
            for section in pack["sections"]:
                key = section["logicalPack"]
                if key == pack["name"]:
                    address = pack["name"], 0, pack["bytes"]
                else:
                    rows = set(database.execute("SELECT metapack_name,metapack_offset,file_size FROM m_asset_package_mapping "
                                                "WHERE pack_name=?", (key,)))
                    check(len(rows) == 1, "Logical pack has ambiguous metapack membership")
                    address = rows.pop()
                    check(address[0] == pack["name"], "Published catalog uses a different physical pack")
                check(address == logical.setdefault(key, address), "Logical pack has conflicting physical byte ranges")

    names = sorted(logical)
    urls = client.request("/asset/getPackUrl", {"pack_names": names}).get("url_list", [])
    check(len(urls) == len(names), "Pack URL response does not cover the requested native graph")
    received_size = 0
    routes = {}
    for name, url in zip(names, urls):
        address, offset, size = logical[name]
        expected_path = ["/static/" + name, "/static_map/" + name, "/static_virtual/" + name]
        parsed = urllib.parse.urlsplit(url)
        check(parsed.scheme + "://" + parsed.netloc == origin and not parsed.query and not parsed.fragment
              and parsed.path in expected_path, "The returned pack URL is not the owned loopback endpoint")
        body = read_capped(transport, url, size)
        with (root / "packs" / address).open("rb") as physical:
            physical.seek(offset)
            expected = physical.read(size)
        check(body == expected and len(body) == size, "A served logical pack differs from the pinned catalog bytes")
        route = parsed.path.split("/")[1]
        routes[route] = routes.get(route, 0) + 1
        received_size += size
    return {"logicalPacks": len(names), "servedBytes": received_size, "verifiedRoutes": routes}


def check_protocol(protocol, origin, transport, root, session):
    receipts = []
    numbers = protocol.rsa_public_numbers((root / "publickey.pem").read_bytes())
    client = protocol.Client(origin, "en", numbers, receipts)
    client.create("direct-mv-local-" + secrets.token_hex(16))
    model = client.login()
    cast = session["predictedAccount"]["performers"][0]
    owned = protocol.dictionary(model["user_suit_by_suit_id"])
    members = protocol.dictionary(model["user_member_by_member_id"])
    member, suit = cast["memberId"], cast["costumeId"]
    check(member in members and suit in owned, "The synthetic account did not own the fixture costume and member")
    picker = session["picker"]
    fresh = protocol.dictionary(model["user_live_mv_deck_custom_by_id"])
    check(picker["liveId"] not in fresh, "The synthetic default Custom deck unexpectedly has a saved selection")
    bootstrap = client.request("/bootstrap/fetchBootstrap", {"bootstrap_fetch_types": [2, 3, 4, 5, 9],
                               "device_token": "native-mv-local-" + secrets.token_hex(16),
                               "device_name": "Disposable Native MV input test"})
    check(isinstance(bootstrap.get("user_model_diff"), dict), "Authenticated Bootstrap did not return user state")
    manifest = read_client_manifest(transport, origin, root)
    packs = check_packages(client, transport, origin, session["packs"], root)
    staged = client.request("/liveMv/start", {"live_master_id": picker["liveId"],
                            "live_mv_deck_type": session["predictedAccount"]["deckType"],
                            "stage_master_id": picker["pickerStageId"]})
    check(type(staged.get("uniq_id")) is int and staged["uniq_id"] > 0 and isinstance(staged.get("user_model_diff"), dict),
          "The original signed MV-start route did not return its nonce and user diff")
    account = protocol.account_snapshot(root / "userdata.db", client)
    check(account["auth_count"] == client.auth_count and account["command"] == client.command,
          "Synthetic account/session counters were not committed")
    return {"signedRequests": receipts, "androidEnglishClientCatalog": manifest, "servedPacks": packs,
            "freshCustomDeck": True, "memberAndOutfitOwned": True, "mvStartNoncePresent": True}


def run(args):
    check(file_hash(args.session) == SESSION_SHA, "Session locator does not match the known stock fixture")
    session = json.loads(args.session.read_text())
    archive = json.loads(args.archive_inventory.read_text())
    protocol = protocol_module(args.protocol)
    with tempfile.TemporaryDirectory(prefix="elichika-android-mv-session-", dir=args.temporary_root) as name:
        root = Path(name)
        print("Staging isolated GL server fixture and verified native packs.", flush=True)
        cache = fixture_data(args.product, root, session)
        port = loopback_port()
        origin = f"http://127.0.0.1:{port}"
        local_config = {"server_address": f"127.0.0.1:{port}", "cdn_server": "http://127.0.0.1:1/static/",
                        "cdn_cache_dir": str(cache), "cdn_cache": True}
        (root / "config.json").write_text(json.dumps(local_config))
        token = secrets.token_hex(16)
        # The installed Android process does not have a desktop git binary.
        # The actual Go clientdb code uses that distinction with migrated app data.
        child_tools = root / "installed-app-path"
        child_tools.mkdir(mode=0o700)
        child_env = {**os.environ, "ELICHIKA_READY_TOKEN": token, "PATH": str(child_tools)}
        transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), protocol.NoRedirect())
        with (root / "server.log").open("wb") as log:
            process = subprocess.Popen([str(args.binary.resolve())], cwd=root, env=child_env, stdout=log, stderr=log)
            try:
                wait_ready(process, origin, token, transport, args.timeout, root / "server.log")
                print("Owned Go fixture ready. Checking signed client routes.", flush=True)
                assets_for_session(session, archive, cache)
                result = check_protocol(protocol, origin, transport, root, session)
            finally:
                if process.poll() is None:
                    process.terminate()
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        process.kill()
                        process.wait()
    evidence = {"schema": "elichika.gl-android-mv-loopback-audit/1", "picker": session["picker"],
                "expectedScene": session["expected"], "sourceSessionSha256": SESSION_SHA,
                "serverBinarySha256": file_hash(args.binary), "protocolProbeSourceSha256": file_hash(args.protocol),
                "serverReadiness": "verified matching launcher-owned loopback token",
                "executedOriginalAndroidGame": False, "nativeStageExecution": "unverified",
                "outsideScope": ["native package startup/cache state", "startup Home/common packs", "rendering/audio clocks"],
                **result}
    with args.output.open("x", encoding="utf-8") as handle:
        json.dump(evidence, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--binary", required=True, type=Path)
    parser.add_argument("--product", required=True, type=Path)
    parser.add_argument("--archive-inventory", required=True, type=Path)
    parser.add_argument("--session", required=True, type=Path)
    parser.add_argument("--protocol", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    parser.add_argument("--temporary-root", default="/dev/shm", type=Path)
    parser.add_argument("--timeout", default=360, type=int)
    args = parser.parse_args()
    run(args)


if __name__ == "__main__":
    main()
