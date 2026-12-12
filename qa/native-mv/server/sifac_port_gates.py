"""Gates of the generic SIFAC base port (port_song P11). Every gate returns {"gate", "pass", ...evidence}.

G-NS      the FIXED node-scaling gate (nodescale_safe.py, pinned by sha256) on the finished pack, with the source root
          motion of every body clip (--source-travel) and --require-proof: travel on Reference/Move, Hips_Position X/Z
          constant, nothing divided by any character's Move value, no scale binding on member nodes, no compiled
          MemberScale. The converter's own gate (noesis sifac_anim_to_bundle) has already run in P3.
G-SM      same member + same costume in several slots, static part (same-member/understand/FEATURE.md section 6):
            (a) every member-bound Timeline track binds a slot path /EntryPoint/Live/Members/MemberN[/Model];
            (b) no Material object is shared between a member body bundle and a prop / spotlight bundle in the pack;
            (d) no hand-prop material is a body material.
          (c) per-actor material limits and the runtime proof are device checks (QA scenario S3).
G-LIGHT   performer lighting only through the stage carrier: the pack owns no m_suit / member_model row
          (no slot costume clone) and, when a stage PAC was used, reports the shared-directional carrier.
G-LEDGER  sifac_port_ledger.gate: no UNMAPPED / NO_REASON / CONFLICT / DONOR / STALE finding.
G-SIZE    pack bytes <= the MV install limit (mv_song_pack.MAX_ARCHIVE, 512 MiB: Install MV, the admin upload and the
          song library all accept that size). Over 96 MiB (the old device-QA relay lane) is reported as relayLane only.
G-INSTALL offline install scenarios on a copy of the stock root: fresh, repeat (no change), remove, reinstall.
          Neighbours (other songs' packs built on the same stage, e.g. the bulk driver's earlier ports) are installed
          first: two ports must install side by side (bulk 1212: every mu's st011 port added one shared stage key with
          its own pack, so the second install was refused), and removing this song must leave them whole.
          The pack is an MV file, so remove uses Remove MV (mv_song_remove), as a player would; MV Studio's own
          removal refuses MV-file installs. After it, every GL catalog row (and userdata.db, when present) must be
          exactly as before the song's first install, no pack file that was there before it may be gone, and every
          neighbour must still pass the MV catalog check. After the fresh install and the reinstall the song must carry
          every MV catalog structure the stock MV lives have (sifac_mv_catalog_check: the three-row m_live_mv deck,
          resolvable timeline / stage / effect / sound / jacket assets in the packages the client downloads, the
          member mapping, member_unit against the cast, dictionary keys, a _SABI chorus sheet of its own in main);
          its notes are reported, not failed.
G-REPRO   two builds from clean inputs give the same pack sha256.
"""

from contextlib import closing, contextmanager
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

RELAY_LIMIT = 100663296  # the old device-QA relay lane: reported, not gated
INSTALL_LIMIT = 512 << 20  # mv_song_pack.MAX_ARCHIVE
SLOT_PATH = re.compile(r"^/EntryPoint/Live/Members/Member([1-9]|1[0-2])(/Model)?$")
GATE_SHA256 = "ce8a6d65b0c0bb100023f59351d211d674e9e1038db4bef925fbf760eae4fce0"
GATE_DATA_SHA256 = "85edcd0ea7264a2d65714c286ac6ee5e3fed9e4f95b2e429fbc2b79cfe6f0a8d"


def _sha(path):
    return sha256(Path(path).read_bytes()).hexdigest()


def pinned_gate(gate_path):
    """The fixed nodescale_safe.py and its data file, refused unless both match the GATE-FIXED pins."""
    gate_path = Path(gate_path)
    data = gate_path.parent / "data" / "nodescale_data.json"
    found = {"gate": _sha(gate_path), "data": _sha(data)}
    if found != {"gate": GATE_SHA256, "data": GATE_DATA_SHA256}:
        raise ValueError(f"nodescale_safe.py is not the fixed gate: {found}")
    return gate_path, found


def source_travel_document(clips):
    """{"clips": {name: rows}} for nodescale_safe --source-travel from noesis source-root files.

    clips: {clip name: (source_root_json_path, dense frame count)}. Rows are the source pelvis samples resampled on
    the clip's own 60 Hz frame grid, with noesis sifac_anim_to_bundle.source_travel_on_grid (the converter gate's
    own resampling), so the pack gate compares exactly what the converter gate compared.
    """
    from sifac_anim_to_bundle import read_source_root, source_travel_on_grid

    out = {}
    for name, (path, frames) in clips.items():
        rows = source_travel_on_grid(read_source_root(path), frames)
        out[name] = [[float(value) for value in row] for row in rows]
    return {"clips": out}


def gate_nodescale(pack, gate_path, source_travel_json, workdir, python=sys.executable):
    gate_path, pins = pinned_gate(gate_path)
    report = Path(workdir) / "gate-nodescale.json"
    command = [python, "-I", "-B", str(gate_path), "gate", str(pack), "--source-travel", str(source_travel_json),
               "--require-proof", "--json", str(report)]
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=3600)
    document = json.loads(report.read_text()) if report.is_file() else {"pass": False, "violations": ["no report"]}
    r5a = document.get("info", {}).get("R5a")
    return {"gate": "G-NS", "pass": result.returncode == 0 and document.get("pass") is True,
            "pins": pins, "returncode": result.returncode, "violations": document.get("violations"),
            "R5a": [{k: row.get(k) for k in ("clip", "against", "result", "maxWorldDiffM")} for row in r5a]
            if isinstance(r5a, list) else r5a, "report": str(report)}


def _pack_plaintexts(pack):
    import nodescale_safe

    return nodescale_safe.pack_payloads(pack)


def _unity_objects(raw):
    import UnityPy

    env = UnityPy.load(raw)
    objects = {}
    for asset in env.assets:
        for path_id, obj in asset.objects.items():
            objects[(asset.name, path_id)] = obj
    return objects


def timeline_member_bindings(raw):
    """Binding paths of every Timeline track bound to a member (TimelineAssetBindingInfo rows)."""
    rows = []
    for obj in _unity_objects(raw).values():
        if obj.type.name != "MonoBehaviour":
            continue
        try:
            tree = obj.read_typetree()
        except Exception:  # noqa: BLE001 - not every MonoBehaviour has a readable typetree
            continue
        for info in tree.get("bindingInfos") or ():
            path = info.get("bindObjectPath") or ""
            if "/Members/" in path or str(info.get("playableAssetPath", "")).startswith(("/Member", "/MemberMotion")):
                rows.append({"track": info.get("playableAssetPath"), "binding": path})
    return rows


def _materials(raw):
    names = {}
    for (cab, path_id), obj in _unity_objects(raw).items():
        if obj.type.name == "Material":
            names[(cab, path_id)] = obj.read_typetree()["m_Name"]
    return names


def gate_same_member(pack, catalog_roles):
    """Static same-member rules (a), (b), (d). catalog_roles: {payload sha256: role} with roles timeline / body /
    stage / prop / member_model / spotlight / other, from the pack catalog (who uses each payload)."""
    payloads = _pack_plaintexts(pack)
    findings, bindings = [], []
    roles = {}
    for name, raw in payloads.items():
        role = catalog_roles.get(name, "other")
        roles[name] = role
        if role == "timeline":
            for row in timeline_member_bindings(raw):
                bindings.append(row)
                if not SLOT_PATH.match(row["binding"]):
                    findings.append({"rule": "a", "detail": f"{row['track']} binds {row['binding']}"})
    body = {key for name, raw in payloads.items() if roles[name] in ("body", "member_model")
            for key in _materials(raw)}
    for name, raw in payloads.items():
        if roles[name] in ("prop", "spotlight"):
            shared = body & set(_materials(raw))
            if shared:
                findings.append({"rule": "b" if roles[name] == "spotlight" else "d",
                                 "detail": f"{name} shares {len(shared)} material objects with a body"})
    return {"gate": "G-SM", "pass": not findings, "findings": findings, "memberBindings": bindings,
            "roles": dict(sorted(roles.items())),
            "rulesNotStatic": {"c": "per-actor material limits: device scenario S3 (the stock suit bundles are not in "
                                    "the pack)",
                               "runtime": "FOVMOD 'Material isolation: bound (1)' + two slots with one member and "
                                          "suit: device scenario S3"}}


def gate_lighting(pack_result, catalog):
    suits = catalog.get("catalogs", {}).get("masterdata.db", {}).get("m_suit")
    models = [table for tables in catalog.get("catalogs", {}).values() for table in tables if table == "member_model"]
    lighting = pack_result.get("performerLighting") or {}
    carrier = json.dumps(lighting).find("shared-directional") >= 0
    return {"gate": "G-LIGHT", "pass": not suits and not models and carrier,
            "ownedSuits": 0 if not suits else len(suits["rows"]), "memberModelTables": len(models),
            "sharedDirectionalCarrier": carrier}


def gate_size(pack):
    size = Path(pack).stat().st_size
    return {"gate": "G-SIZE", "pass": size <= INSTALL_LIMIT, "bytes": size, "limit": INSTALL_LIMIT,
            "relayLane": {"limit": RELAY_LIMIT, "fits": size <= RELAY_LIMIT}}


def gate_ledger(ledger):
    return {"gate": "G-LEDGER", "pass": not ledger["findings"], "summary": ledger["summary"],
            "findings": ledger["findings"][:50]}


def gate_repro(first, second):
    a, b = _sha(first), _sha(second)
    return {"gate": "G-REPRO", "pass": a == b, "first": a, "second": b}


def _song_rows(root, live_id):
    with closing(sqlite3.connect((Path(root) / "assets/db/gl/masterdata.db").as_uri() + "?mode=ro", uri=True)) as db:
        live = db.execute("SELECT live_id, live_member_mapping_id, jacket_asset_path FROM m_live WHERE live_id=?",
                          (live_id,)).fetchone()
        mapping = db.execute("SELECT position, member_master_id, suit_master_id FROM m_live_member_mapping "
                             "WHERE mapping_id=? ORDER BY position", (live_id,)).fetchall()
    return live, mapping


# Rows a removal must leave nowhere: (table, key column, key). The mapping id of an MV-only song is its live id
# (sifac_port_register.link_parts), its stage master id is STAGE_ID_BASE + live id.
def _removal_residue(root, live_id):
    from sifac_port_register import stage_master_id

    keys = (("m_live", "live_id", live_id), ("m_live_mv", "live_id", live_id),
            ("m_live_difficulty", "live_id", live_id), ("m_live_member_mapping", "mapping_id", live_id),
            ("m_live_stage", "id", stage_master_id(live_id)))
    residue = {}
    with closing(sqlite3.connect((Path(root) / "assets/db/gl/masterdata.db").as_uri() + "?mode=ro", uri=True)) as db:
        for table, column, key in keys:
            rows = db.execute(f"SELECT * FROM {table} WHERE {column}=?", (key,)).fetchall()
            if rows:
                residue[table] = [list(row) for row in rows]
    return residue


def _catalog_digests(root):
    """{"<database file>/<table>": [rows, digest]} of every GL catalog and userdata.db (when present), plus each
    file's schema ("<file>/sqlite_schema": type, name, table, sql). The digest is the sum of the rows' sha256 (mod
    2**256): independent of row order, and no row is held in memory (the stock GL catalogs have ~6.7M rows)."""
    root = Path(root)
    paths = sorted((root / "assets/db/gl").glob("*.db"))
    if (root / "userdata.db").is_file():
        paths.append(root / "userdata.db")
    result = {}
    for path in paths:
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            tables = [name for (name,) in db.execute("SELECT name FROM sqlite_schema WHERE type='table' ORDER BY name")]
            queries = [("sqlite_schema", "SELECT type, name, tbl_name, sql FROM sqlite_schema")]
            queries += [(table, 'SELECT * FROM "' + table.replace('"', '""') + '"') for table in tables]
            for name, query in queries:
                count, total = 0, 0
                for row in db.execute(query):
                    total += int.from_bytes(sha256(repr(row).encode()).digest(), "big")
                    count += 1
                result[f"{path.name}/{name}"] = [count, f"{total % (1 << 256):064x}"]
    return result


def _digest_changes(before, after):
    """{"<file>/<table>": [rows before, rows after]} of every table whose rows differ (None: no such table)."""
    return {key: [(before.get(key) or [None])[0], (after.get(key) or [None])[0]]
            for key in sorted(set(before) | set(after)) if before.get(key) != after.get(key)}


@contextmanager
def _backup_root(folder):
    """Remove MV writes a restorable backup and prunes older backups in the backup root (SUKUSTA_BACKUP_ROOT, else
    <root>/backup_db). Keep both inside the gate's temporary folder, never in the operator's backup folder."""
    old = os.environ.get("SUKUSTA_BACKUP_ROOT")
    os.environ["SUKUSTA_BACKUP_ROOT"] = str(folder)
    try:
        yield
    finally:
        if old is None:
            os.environ.pop("SUKUSTA_BACKUP_ROOT", None)
        else:
            os.environ["SUKUSTA_BACKUP_ROOT"] = old


def mv_catalog(root, live_id):
    """The installed song's MV catalog against the stock MV lives' conventions (sifac_mv_catalog_check): raises with
    every failure (a row the stock client's MV mode reads that the song lacks), else returns the deck and the notes."""
    import sifac_mv_catalog_check

    result = sifac_mv_catalog_check.findings(root, live_id)
    if result["failures"]:
        raise ValueError(f"the installed MV catalog lacks what every stock MV live has ({result['rule']}): "
                         + "; ".join(f"{item['check']}: {item['detail']}" for item in result["failures"]))
    return {"rule": result["rule"], "deck": result["deck"], "notes": result["notes"]}


def _static_files(root):
    folder = Path(root) / "static"
    return {path.name for path in folder.iterdir()} if folder.is_dir() else set()


def gate_install(stock, pack, live_id, workdir, previous=(), neighbours=(), timeline=None):
    """Offline install scenarios on one copy of the stock root (sequential, to bound disk use). previous: older packs
    of this song (installed first, then upgraded). neighbours: other songs' packs (installed before everything).
    timeline: the MV install check of the pack's main Timeline against its stock template (port_song.install_check:
    the check registration and MV Studio edits run; installing a pack never parses the Timeline), recorded as the
    "timeline" scenario."""
    import mv_song_pack
    import mv_song_remove
    from database_maintenance import guard

    pin = _sha(pack)
    scenarios = []
    baseline = []  # the catalogs before the song's first install (a previous pack of the song, or the fresh one)
    files = []  # the pack files in static/ at that moment
    neighbour_lives = []
    with TemporaryDirectory(prefix="port-install-", dir=workdir) as temporary, \
            _backup_root(Path(temporary) / "backups"):
        root = Path(temporary) / "root"
        shutil.copytree(stock, root)

        def install(path, digest):
            before = None if baseline else (_catalog_digests(root), _static_files(root))
            result = mv_song_pack.install_package(root, path, expected_sha256=digest)
            if before is not None and result.get("liveId") == live_id:
                baseline.append(before[0])
                files.append(before[1])
            return result

        def record(name, function):
            try:
                result = function()
                scenarios.append({"scenario": name, "ok": True, **result})
            except Exception as error:  # noqa: BLE001 - each scenario is reported
                scenarios.append({"scenario": name, "ok": False, "error": f"{type(error).__name__}: {error}"})

        def neighbour(path):
            result = mv_song_pack.install_package(root, path, expected_sha256=_sha(path))
            if result.get("liveId") in (None, live_id):
                raise ValueError(f"the neighbour pack {Path(path).name} is not another song's pack "
                                 f"(live {result.get('liveId')})")
            neighbour_lives.append(result["liveId"])
            return {"pack": Path(path).name, "install": _brief(result)}

        for index, other in enumerate(neighbours):
            record(f"neighbour-{index}", lambda other=other: neighbour(other))
        for index, older in enumerate(previous):
            record(f"previous-{index}", lambda older=older: {"install": _brief(install(older, _sha(older)))})

        def fresh():
            first = install(pack, pin)
            live, mapping = _song_rows(root, live_id)
            if live is None or not mapping:
                raise ValueError("the installed song has no m_live / member mapping row")
            return {"install": _brief(first), "memberMapping": [list(row) for row in mapping],
                    "mvCatalog": mv_catalog(root, live_id)}

        def repeat():
            again = mv_song_pack.install_package(root, pack, expected_sha256=pin)
            changes = {key: again["catalog"][key] for key in ("deleted", "inserted", "updated")}
            if again["filesAdded"] or any(changes.values()):
                raise ValueError(f"a repeated install changed the root: {changes}")
            return {"install": _brief(again)}

        def remove():
            if not baseline:
                raise ValueError("the song was never installed, so there is nothing to remove")
            # pack_dirs=[]: the install record identifies the song; the operator's MV folders are never read.
            with guard(root):
                review = mv_song_remove.plan(root, live_id, pack_dirs=[])
                done = mv_song_remove.remove(root, live_id, review_token=review["review_token"], pack_dirs=[],
                                             log=None)
            residue = _removal_residue(root, live_id)
            if residue:
                raise ValueError(f"the removed song still has catalog rows: {residue}")
            changed = _digest_changes(baseline[0], _catalog_digests(root))
            if changed:
                raise ValueError(f"the removal left the catalogs different from before the install "
                                 f"(table: [rows before, rows after]): {changed}")
            gone = sorted(files[0] - _static_files(root))
            if gone:
                raise ValueError(f"the removal deleted pack files that were there before the install: {gone}")
            if done["warnings"]:
                raise ValueError(f"the removal did not finish cleanly: {done['warnings']}")
            intact = {str(other): mv_catalog(root, other)["deck"] for other in neighbour_lives}
            summary = review["summary"]
            return {"removed": True, "source": summary["source"], "rows": summary["rows"],
                    "mainPackage": summary["mainPackage"], "droppedTables": summary["droppedTables"],
                    "kept": summary["kept"], **({"neighboursIntact": intact} if neighbour_lives else {})}

        def reinstall():
            return {"install": _brief(mv_song_pack.install_package(root, pack, expected_sha256=pin)),
                    "mvCatalog": mv_catalog(root, live_id)}

        for name, function in (("fresh", fresh), ("repeat", repeat), ("remove", remove), ("reinstall", reinstall)):
            record(name, function)
    if timeline is not None:
        scenarios.append({"scenario": "timeline", **timeline})
    return {"gate": "G-INSTALL", "pass": all(row["ok"] for row in scenarios), "packSha256": pin,
            "scenarios": scenarios}


def _brief(result):
    keep = ("liveId", "assetId", "nativeDifficultyId", "pickerStageId", "target", "filesAdded", "revision")
    brief = {key: result.get(key) for key in keep if key in result}
    if isinstance(result.get("catalog"), dict):
        brief["catalog"] = {key: (len(value) if isinstance(value, (list, dict)) else value)
                            for key, value in result["catalog"].items() if key in ("deleted", "inserted", "updated")}
    return brief
