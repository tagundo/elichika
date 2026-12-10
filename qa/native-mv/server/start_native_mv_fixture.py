"""Serve a private disposable GL Android MV fixture and meter exact cache misses."""

import argparse
import base64
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import sqlite3
import struct
import subprocess
from tempfile import TemporaryDirectory
from threading import Lock, Thread
import time
import traceback
import urllib.request
from zipfile import ZipFile, ZipInfo

from archive_https import PublicHTTP
from prove_local_mv_session import GL, SESSION_SHA, assets_for_session, check, file_hash, loopback_port, protocol_module


PACK_PATH = re.compile(r"/(?:static|static_map|static_virtual)/([a-z0-9]{6})\Z")
GIN_LINE = re.compile(r"\|\s*(\d{3})\s*\|.*?\|\s*(GET|POST|HEAD)\s+\"([^\"]+)\"")
API_PATH = re.compile(r"/[a-zA-Z_0-9/.-]{1,130}\Z")
MAX_CACHE_MISS_BYTES = 128_000_000
PHONE_PORT = 8080
SONG_PACKAGE_ROWS = {"live:1000601": 5, "live:1203503": 3, "music:12035": 2, "suit:102111001": 3}
SONG_EXTRA_BYTES = 23_209_095
SONG_EXTRA_PACKS = {"20xv34", "2l3f4e", "5dr8om", "wr985y", "zkqh7p", "j5bpp2"}
COMMON_CUTIN_PACKS = (
    {"name": "r3rk7n", "bytes": 10_450_355,
     "sha256": "51698c12dc362705e8cdf6ac8ef0a7e8b6638bc0a460fe76629968552618ff0d",
     "cutinSections": [("skill_timeline", "Lq", 0, 115158), ("skill_effect", "ni", 115158, 118107),
                       ("skill_timeline", "*Z", 233265, 172707), ("skill_effect", "}G", 405972, 147755),
                       ("skill_effect", "r4", 553727, 105283)]},
    {"name": "t9h11f", "bytes": 10_426_730,
     "sha256": "06f829e37782cdab12d41e699dec5def8eeff3432a479454f1d3ca17ce620e4c",
     "cutinSections": [("skill_timeline", "#(", 10045927, 256149), ("skill_effect", "eJ", 10302076, 124654)]},
)
COMMON_CUTIN_BYTES = sum(pack["bytes"] for pack in COMMON_CUTIN_PACKS)
LOADING_CARD_PACKS = (
    {"name": "if153x", "bytes": 3_735_727,
     "sha256": "a2b7b5818aba1b2ac40bd61ede32d7fc4f4b5e42f67bc04264b6433f36a15c95",
     "catalogSections": [("texture", "w{d", 1510329, 80161)]},
    {"name": "s2wvq8", "bytes": 4_258_358,
     "sha256": "db5bcc73ba5b29e80db5e7fe6957e25fd360137f70c74c5ea04fa8d3c5e83818",
     "catalogSections": [("texture", "U^", 2423189, 81790)]},
)
LOADING_CARD_BYTES = sum(pack["bytes"] for pack in LOADING_CARD_PACKS)


def private_json(path, contents):
    with os.fdopen(os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "w", encoding="utf-8") as handle:
        json.dump(contents, handle, indent=2, ensure_ascii=False)
        handle.write("\n")


def verify_and_copy_keys(args, home, protocol):
    private = args.product / "privatekey.pem"
    public = args.product / "publickey.pem"
    n, e = protocol.rsa_public_numbers(public.read_bytes())

    def encode(num):
        return base64.b64encode(num.to_bytes((num.bit_length()+7)//8, "big"))

    modulus, exponent = encode(n), encode(e)
    literal = b"<RSAKeyValue><Modulus>" + modulus + b"</Modulus><Exponent>" + exponent + b"</Exponent></RSAKeyValue>"
    with ZipFile(args.apk) as apk:
        original = apk.read("assets/bin/Data/Managed/Metadata/global-metadata.dat")
        check(literal in original, "The development public key does not match the original local requester configuration")
    for origin in (private, public):
        target = home / origin.name
        target.write_bytes(origin.read_bytes())
        target.chmod(0o600)
    return n, e


class Monitor:
    def __init__(self, root, profiles, executor, recover_missing=True):
        self.root, self.profiles = root, profiles
        self.executor = executor
        self.recover_missing = recover_missing
        self.status = root / "traffic.jsonl"
        self.status.touch(mode=0o600, exist_ok=False)
        self.lock = Lock()
        self.scheduled = set()
        self.total = 0

    def emit(self, **record):
        with self.lock, self.status.open("a", encoding="utf-8") as stream:
            stream.write(json.dumps(record, separators=(",", ":")) + "\n")

    def watch(self, stream):
        for line in stream:
            data = GIN_LINE.search(line)
            if not data:
                continue
            status, method, target = data.groups()
            endpoint = target.partition("?")[0]
            if not API_PATH.fullmatch(endpoint) or endpoint == "/_elichika/ready":
                continue
            code = int(status)
            self.emit(method=method, route=endpoint, status=code)
            pack = PACK_PATH.fullmatch(endpoint)
            if self.recover_missing and method == "GET" and pack and code in (404, 500, 502, 503, 504):
                self.executor.submit(self.recover, endpoint, pack[1])

    def recover(self, endpoint, name):
        with sqlite3.connect((self.root / GL / "asset_a_en.db").as_uri() + "?mode=ro", uri=True) as database:
            if endpoint.startswith("/static_map/") or endpoint.startswith("/static_virtual/") or name not in self.profiles:
                matches = {row[0] for row in database.execute(
                    "SELECT metapack_name FROM m_asset_package_mapping WHERE pack_name=? AND metapack_name IS NOT NULL",
                    (name,))}
                if len(matches) == 1:
                    name = matches.pop()
            source = self.profiles.get(name)
        if source is None:
            self.emit(cacheMiss="outside-pinned-inventory", resource=name)
            return
        cache = self.root / "packs"
        target = cache / name
        with self.lock:
            if name in self.scheduled or target.exists():
                return
            self.scheduled.add(name)
            too_large = self.total + source["size"] > MAX_CACHE_MISS_BYTES
            if not too_large:
                self.total += source["size"]
        if too_large:
            self.emit(cacheMiss="budget-limit", resource=name, bytes=source["size"])
            return
        temporary = cache / ("incoming-" + name)
        for _ in range(2):
            try:
                with PublicHTTP().open(source["url"], source["size"]) as stream:
                    raw = stream.read(source["size"] + 1)
                check(len(raw) == source["size"] and hashlib.sha256(raw).hexdigest() == source["sha256"],
                      "The requested native pack did not match the trusted inventory")
                temporary.write_bytes(raw)
                temporary.replace(target)
                self.emit(cacheMiss="filled", resource=name, bytes=source["size"])
                return
            except Exception:
                temporary.unlink(missing_ok=True)
        self.emit(cacheMiss="unavailable", resource=name)


def write_device_account(home, user_id, authorization_count, authorization_key):
    check(type(user_id) is int and 0 < user_id < 1 << 31 and type(authorization_count) is int
          and 0 <= authorization_count < 1 << 31 and len(authorization_key) == 32,
          "The device test account does not fit the guarded Android import format")
    target = home / "mv-lab-account.bin"
    with os.fdopen(os.open(target, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), "wb") as output:
        output.write(struct.pack(">ii", user_id, authorization_count))
        output.write(authorization_key)


def song_package_extras(session, inventory, catalog):
    check(inventory["profile"] == "gl/android/en", "Song packs require the pinned GL Android English profile")
    check(file_hash(catalog) == session["catalog"]["assetCatalogSha256"], "Stock song package catalog differs")
    sources = {row["name"]: row for row in inventory["objects"]}
    check(len(sources) == len(inventory["objects"]), "Archive repeats a physical pack")
    already_cached = {row["name"] for row in session["packs"]}
    recorded = set()
    extra = []
    with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as db:
        for package, expected_count in SONG_PACKAGE_ROWS.items():
            query = "SELECT pack_name, file_size, metapack_name, metapack_offset FROM m_asset_package_mapping WHERE package_key=? ORDER BY pack_name"
            rows = db.execute(query, (package,)).fetchall()
            summary = db.execute("SELECT pack_num FROM m_asset_package WHERE package_key=?", (package,)).fetchone()
            check(len(rows) == expected_count and summary == (expected_count,), "Stock song package count differs")
            for name, size, metapack, offset in rows:
                source = sources.get(name)
                check(name not in recorded and source and metapack is None and offset == 0
                      and source["size"] == size, "Stock song package does not match a unique audited physical pack")
                recorded.add(name)
                if name not in already_cached:
                    extra.append({"name": name, "bytes": size, "sha256": source["sha256"], "package": package})
    check({row["name"] for row in extra} == SONG_EXTRA_PACKS and sum(row["bytes"] for row in extra) == SONG_EXTRA_BYTES,
          "The requested physical pack additions exceed the exact stock song fixture")
    return extra


def common_cutin_packs(session, inventory, catalog):
    master = catalog.with_name("masterdata.db")
    check(file_hash(catalog) == session["catalog"]["assetCatalogSha256"]
          and file_hash(master) == session["catalog"]["masterdataSha256"], "Common cutin catalogs must be pinned stock GL")
    with sqlite3.connect(master.as_uri() + "?mode=ro", uri=True) as db:
        rows = db.execute("SELECT id,cutin_type,effect_name,timeline_asset_path,effect_asset_path,wipe_asset_path "
                          "FROM m_live_cutin WHERE id BETWEEN 5 AND 8 ORDER BY id").fetchall()
        check(rows == [(5, 3, "tri_2000_001", "#(", "eJ", None), (6, 3, "tri_2000_002", "Lq", "ni", None),
                       (7, 3, "tri_2000_003", "*Z", "}G", None), (8, 99, "com_rank", None, "r4", None)],
              "Stock trio and common skill cutin identities changed")
    check(inventory["profile"] == "gl/android/en", "Common cutin requires the pinned Archive profile")
    with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as db:
        for pack in COMMON_CUTIN_PACKS:
            for table, asset, offset, size in pack["cutinSections"]:
                effect = db.execute(f"SELECT pack_name,head,size FROM {table} WHERE asset_path=?", (asset,)).fetchone()
                check(effect == (pack["name"], offset, size), "Stock skill cutin has a different section")
            rows = db.execute("SELECT package_key,file_size,metapack_name,metapack_offset,category "
                              "FROM m_asset_package_mapping WHERE pack_name=?", (pack["name"],)).fetchall()
            check(rows == [("main", pack["bytes"], None, 0, 8)], "Stock skill cutin pack mapping changed")
            found = [(row["size"], row["sha256"]) for row in inventory["objects"] if row["name"] == pack["name"]]
            check(found == [(pack["bytes"], pack["sha256"])], "Pinned Archive stock skill cutin body differs")
    return COMMON_CUTIN_PACKS


def loading_card_packs(session, inventory, catalog):
    master = catalog.with_name("masterdata.db")
    check(file_hash(catalog) == session["catalog"]["assetCatalogSha256"]
          and file_hash(master) == session["catalog"]["masterdataSha256"]
          and inventory["profile"] == "gl/android/en", "Loading card requires the pinned GL Android English catalogs")
    with sqlite3.connect(master.as_uri() + "?mode=ro", uri=True) as db:
        jacket = db.execute("SELECT jacket_asset_path FROM m_live WHERE live_id=12035").fetchone()
        background = db.execute("SELECT asset_path FROM m_ui_texture WHERE id=45").fetchone()
        check(jacket == ("w{d",) and background == ("U^",), "Stock loading card texture identities changed")
    with sqlite3.connect(catalog.as_uri() + "?mode=ro", uri=True) as db:
        for pack in LOADING_CARD_PACKS:
            for _, asset, offset, size in pack["catalogSections"]:
                texture = db.execute("SELECT pack_name,head,size FROM texture WHERE asset_path=?", (asset,)).fetchone()
                check(texture == (pack["name"], offset, size), "Stock loading card has a different texture section")
            rows = db.execute("SELECT package_key,file_size,metapack_name,metapack_offset,category "
                              "FROM m_asset_package_mapping WHERE pack_name=?", (pack["name"],)).fetchall()
            check(rows == [("main", pack["bytes"], None, 0, 8)], "Stock loading card pack mapping changed")
            found = [(row["size"], row["sha256"]) for row in inventory["objects"] if row["name"] == pack["name"]]
            check(found == [(pack["bytes"], pack["sha256"])], "Pinned Archive stock loading card body differs")
    return LOADING_CARD_PACKS


def install_edited_replay(home, catalog, pack_dir, verified_packs):
    from prepare_edited_timeline_fixture import NEW_PACK, make_replay

    packs = {pack["name"]: pack for pack in verified_packs}
    check(len(packs) == 25, "Edited QA needs the full verified 25-pack stock fixture")
    destination = home / "edited-replay"
    destination.mkdir(mode=0o700)
    with TemporaryDirectory(prefix=".native-mv-stock-", dir=home) as work:
        stock_zip = Path(work) / "stock.zip"
        with ZipFile(stock_zip, "x") as archive:
            for name, pack in sorted(packs.items()):
                source = pack_dir / name
                check(re.fullmatch(r"[a-z0-9]{6}", name) and source.is_file() and not source.is_symlink(),
                      "Invalid original file for edited QA")
                check(source.stat().st_size == pack["bytes"] and file_hash(source) == pack["sha256"],
                      "Original cache pack changed before edited QA")
                archive.writestr(ZipInfo(f"pkg{name[0]}/{name}"), source.read_bytes())
        inputs = argparse.Namespace(catalog=catalog, stock_cache=stock_zip, stock_timeline=None, camera_timeline=None)
        receipt = make_replay(inputs, destination)
    # Both are private fixture copies. The process has not started yet and
    # the published stock fingerprints above were already verified.
    shutil.copyfile(destination / "asset_a_en.db", catalog)
    with (pack_dir / NEW_PACK).open("xb") as target, (destination / NEW_PACK).open("rb") as source:
        shutil.copyfileobj(source, target)
    check(file_hash(catalog) == receipt["catalogSha256"] and file_hash(pack_dir / NEW_PACK) == receipt["newPackSha256"],
          "Edited fixture differs from its private staging receipt")
    return receipt


def create_fixture(args):
    os.umask(0o077)
    supplied = args.private_root
    supplied.mkdir(mode=0o700, parents=False, exist_ok=False)
    try:
        start(args, supplied)
    except Exception as error:
        # Profile data and keys go only in the private tree; console may be forwarded.
        private_json(supplied / "failure.json", {"type": type(error).__name__, "message": str(error)[:150]})
        stack = traceback.extract_tb(error.__traceback__, limit=-4)
        origin = " > ".join(f"{Path(frame.filename).name}:{frame.lineno}:{frame.name}" for frame in stack)
        missing = error.name if isinstance(error, ModuleNotFoundError) else None
        detail = f" ({missing})" if missing and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]{0,100}", missing) else ""
        raise SystemExit(f"Native MV fixture failed with {type(error).__name__}{detail} at {origin}")


def start(args, home):
    check(file_hash(args.session) == SESSION_SHA, "The session input proof is not pinned")
    session = json.loads(args.session.read_text())
    check(file_hash(args.apk) == session["nativeProviderInputs"]["sha256"], "The runtime APK is not the pinned GL client")
    check(file_hash(args.archive_inventory) == session["catalog"]["archiveCatalogSha256"], "Archive inventory differs")
    inventory = json.loads(args.archive_inventory.read_text())
    for name, fingerprint in (("masterdata.db", "masterdataSha256"), ("asset_a_en.db", "assetCatalogSha256")):
        check(file_hash(args.product / GL / name) == session["catalog"][fingerprint], "Installed source catalog differs")
    for name in ("assets", "server init jsons", "webui"):
        shutil.copytree(args.product / name, home / name, ignore=shutil.ignore_patterns(".git", "*.db-wal", "*.db-shm"))
    protocol = protocol_module(args.protocol)
    numbers = verify_and_copy_keys(args, home, protocol)
    pack_dir = home / "packs"
    pack_dir.mkdir(mode=0o700)
    catalog = home / GL / "asset_a_en.db"
    verified_packs = list(session["packs"])
    assets_for_session(session, inventory, pack_dir)
    if args.prefetch_song_packages:
        extra = song_package_extras(session, inventory, catalog)
        assets_for_session({"packs": extra}, inventory, pack_dir, byte_limit=SONG_EXTRA_BYTES)
        verified_packs.extend(extra)
        private_json(home / "prefetched-song-packs.json", {"live": 12035, "asset": 1203503,
                     "extraBytes": SONG_EXTRA_BYTES, "verifiedPhysicalPacks": extra})
    if args.prefetch_common_cutin:
        cutins = common_cutin_packs(session, inventory, catalog)
        assets_for_session({"packs": cutins}, inventory, pack_dir, byte_limit=COMMON_CUTIN_BYTES)
        verified_packs.extend(cutins)
        private_json(home / "prefetched-common-cutin-packs.json", {"verifiedPhysicalPacks": cutins})
    if args.prefetch_loading_card:
        loading = loading_card_packs(session, inventory, catalog)
        assets_for_session({"packs": loading}, inventory, pack_dir, byte_limit=LOADING_CARD_BYTES)
        verified_packs.extend(loading)
        private_json(home / "prefetched-loading-card-packs.json", {"verifiedPhysicalPacks": loading})
    edited = install_edited_replay(home, catalog, pack_dir, verified_packs) if args.edited_replay else None

    owner_port = loopback_port()
    origin = f"http://127.0.0.1:{owner_port}"
    tools = home / "installed-app-path"
    tools.mkdir(mode=0o700)
    nonce = secrets.token_hex(16)
    child_env = {**os.environ, "ELICHIKA_READY_TOKEN": nonce, "PATH": str(tools)}
    transport = urllib.request.build_opener(urllib.request.ProxyHandler({}), protocol.NoRedirect())

    with ExitStack() as services, ThreadPoolExecutor(max_workers=3) as executor:
        monitor = Monitor(home, {row["name"]: row for row in inventory["objects"]}, executor,
                          recover_missing=not args.archive_fallback)
        if edited:
            monitor.emit(status="edited-catalog-staged", fixture="1203503", pack=edited["newPack"],
                         packSha256=edited["newPackSha256"], catalogSha256=edited["catalogSha256"])
        cdn = "http://127.0.0.1:1/static/"
        if args.archive_fallback:
            from archive_fallback import private_archive_origin

            cdn = services.enter_context(private_archive_origin(inventory, monitor.emit))
        private_json(home / "config.json", {"server_address": f"127.0.0.1:{owner_port}",
                     "cdn_server": cdn, "cdn_cache_dir": str(pack_dir), "cdn_cache": True})
        process = subprocess.Popen([str(args.binary.resolve())], cwd=home, env=child_env, stdout=subprocess.PIPE,
                                   stderr=subprocess.STDOUT, text=True, errors="replace")
        thread = Thread(target=monitor.watch, args=(process.stdout,), daemon=True)
        thread.start()
        try:
            deadline = time.monotonic() + 360
            while time.monotonic() < deadline:
                check(process.poll() is None, "Go child exited before its device readiness check")
                try:
                    with transport.open(origin + "/_elichika/ready", timeout=1) as response:
                        body = json.loads(response.read(4096))
                except OSError:
                    time.sleep(.25)
                    continue
                check(body == {"ready": True, "token": nonce}, "Another child answered the local endpoint")
                break
            else:
                raise RuntimeError("Go child did not become ready")

            # Leave the synthetic account unlogged. Native performs its first login and owns
            # the session counters from there. No retained session key or UID reaches traffic.
            client = protocol.Client(origin, "en", numbers, [])
            client.create("android-native-local-qa-" + secrets.token_hex(16))
            account = protocol.account_snapshot(home / "userdata.db", client)
            check(account["auth_count"] == 0, "The cold fixture account already logged in")
            private_json(home / "synthetic-account.json", {
                "user_id": client.uid, "authorization_count": account["auth_count"],
                "authorization_key_b64": base64.b64encode(client.auth).decode("ascii"),
            })
            write_device_account(home, client.uid, account["auth_count"], client.auth)
            monitor.emit(status="ready-and-cold-account-created", fixture="1203503")
            private_json(home / "device-endpoint.json", {"host": "127.0.0.1", "port": owner_port,
                         "devicePort": PHONE_PORT, "serverPid": process.pid, "fixture": "gl/android/en/1203503"})
            print(f"Native MV fixture ready on host port {owner_port}; guest port {PHONE_PORT}.", flush=True)
            process.wait()
            check(process.returncode == 0, "Go fixture stopped unexpectedly")
        finally:
            if process.poll() is None:
                process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
            thread.join(timeout=3)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("binary", "product", "archive-inventory", "session", "protocol", "apk", "private-root"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--archive-fallback", action="store_true")
    parser.add_argument("--prefetch-song-packages", action="store_true")
    parser.add_argument("--prefetch-common-cutin", action="store_true")
    parser.add_argument("--prefetch-loading-card", action="store_true")
    parser.add_argument("--edited-replay", action="store_true",
                        help="Serve a freshly prepared camera and Floor edit for the private test")
    args = parser.parse_args()
    if args.edited_replay and not (args.prefetch_song_packages and args.prefetch_common_cutin and args.prefetch_loading_card):
        parser.error("--edited-replay requires the song, common cut-in and loading card pack options.")
    create_fixture(args)


if __name__ == "__main__":
    main()
