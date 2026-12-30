"""Mac only. Review and resume a single interrupted staged costume publication."""
import os
from pathlib import Path
import re
import secrets
import shutil
import tempfile

import costume_management as cm
from costume_scene_installer import _safe_file, _sync_directory
from database_maintenance import guard


def _require(ok):
    if not ok:
        raise cm.ManagementError("COSTUME_RECOVERY_UNVERIFIED")


def _hash(path):
    _safe_file(path)
    if not path.exists():
        return None
    _require(path.is_file())
    return cm._hash_file(path)


def _db_name(name):
    _require(re.fullmatch(r"userdata\.db|assets/db/(gl|jp)/(masterdata|asset_[ai]_[a-z]+|dictionary_[a-z]+_k)\.db", name))


def _legacy_pairs(row, root, stage):
    """Older Mac receipts lack hashes. Replay inserts on a scratch DB only.
    The resulting bytes must match the staged or already published database.
    Unknown update plans, lost snapshots or a different SQLite layout refuse.
    """
    from contextlib import closing
    from types import SimpleNamespace
    from costume_scene_installer import _connect, _stage_databases

    _require(stage.is_dir() and len(row["suit_ids"]) == 1)
    rows = {}
    for item in row["owned_rows"]:
        name = item["db"]
        _db_name(name)
        _require(name != "userdata.db" and
                 all(re.fullmatch(r"[a-zA-Z_][a-zA-Z0-9_]*", column)
                     for column in [item["table"], *item["row"]]))
        rows.setdefault(name, []).append(item)
    if any(_safe_file(stage / location / "userdata.db").exists() for location in ("old", "new")):
        rows["userdata.db"] = []
    pairs = {}
    for name, inserts in rows.items():
        live, old, new = (_safe_file(folder / name) for folder in (root, stage / "old", stage / "new"))
        base = stage / "old" if old.is_file() else root
        original = base / name
        before = _hash(original)
        _require(before)
        if old.is_file() and _hash(live) == before:
            # Already restored by an earlier recovery attempt.
            pairs[name] = [before, before]
            continue
        if name == "userdata.db":
            with closing(_connect(original, readonly=True)) as db:
                inserts = [dict(db=name, table="u_suit", row=dict(user_id=uid,
                           suit_master_id=row["suit_ids"][0], is_new=0))
                           for uid, in db.execute("SELECT user_id FROM u_status")]
        main = any(i["table"] == "m_asset_package_mapping" and i["row"].get("package_key") == "main"
                   for i in inserts)
        plan = SimpleNamespace(root=base, rows=inserts, db_paths=[name], shared_updates=[name] if main else [])
        with tempfile.TemporaryDirectory(dir=stage) as temporary:
            _stage_databases(plan, Path(temporary))
            after = _hash(Path(temporary) / "new" / name)
        _require(after and _hash(new if new.is_file() else live) == after)
        _require(old.is_file() or new.is_file())
        pairs[name] = [before, after]
    return pairs


def _review(root):
    directory = _safe_file(root / cm.STATE_DIR / "receipts")
    pending = []
    for path in directory.glob("*.json"):
        _require(not path.is_symlink() and path.stat().st_size <= 8 * 1024 * 1024)
        row = cm._read_receipt(root, path.stem)
        if row.get("state") not in ("committed", "deleted", "rolled_back"):
            pending.append(row)
    _require(len(pending) == 1)
    row = pending[0]
    source = row["source"]
    _require(row["state"] in ("intent", "incomplete") and row["kind"] in ("scene", "costume", "clone")
             and source.get("publication") == "staged-databases-v1")
    stage = _safe_file(Path(source["rollback_directory"]))
    _require(stage.parent == root / cm.STATE_DIR / "staging" and stage.resolve() == stage)
    pairs = source.get("database_hashes")
    if pairs is None:
        pairs = _legacy_pairs(row, root, stage)
    _require(isinstance(pairs, dict) and set(cm.MASTERS) <= pairs.keys()
             and all(item["db"] in pairs for item in row["owned_rows"]))
    databases, files, checks = [], [], {}
    for name, pair in sorted(pairs.items()):
        _db_name(name)
        _require(isinstance(pair, list) and len(pair) == 2 and all(cm._SHA.fullmatch(h) for h in pair))
        live, old = root / name, stage / "old" / name
        for path in (live, old):
            for suffix in ("-wal", "-shm", "-journal"):
                extra = _safe_file(Path(str(path) + suffix))
                _require(not extra.exists() or (extra.is_file() and not extra.stat().st_size))
        before, installed = pair
        current = checks[name] = _hash(live)
        if current == before:
            continue
        _require(current in (None, installed) and _hash(old) == before)
        databases.append((live, old, before, current))
    for index, spec in enumerate(row["owned_files"]):
        item = cm._owned_file(root, spec)
        path = _safe_file(Path(spec["path"]))
        _require(str(path) == item["path"] and str(path) not in checks)
        digest = _hash(path)
        checks[str(path)] = digest
        if digest is not None:
            cm._verify_file(item)
            files.append((path, stage / "withdrawn" / str(index), digest))
    # The confirmation covers the exact receipt and current state, including
    # missing live DBs between the installer's two atomic renames.
    return row, databases, files, dict(token=cm._digest([row, checks, pairs]), suits=row["suit_ids"],
                                       databases=len(databases), files=len(files))


def _copy(source, target, digest):
    _safe_file(target)
    target.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as output:
        temporary = Path(output.name)
        try:
            with source.open("rb") as stream:
                shutil.copyfileobj(stream, output, 1024 * 1024)
            output.flush()
            os.fsync(output.fileno())
            _require(_hash(temporary) == digest)
            return temporary
        except BaseException:
            temporary.unlink(missing_ok=True)
            raise


def recover(root, token=None):
    """Caller holds the native lifecycle reservation. Never launch or reset a server."""
    root = Path(root).resolve(strict=True)
    with guard(root):
        cm.assert_server_stopped()
        row, databases, files, review = _review(root)
        if token is None:
            return review
        _require(isinstance(token, str) and secrets.compare_digest(token, review["token"]))
        # Keep old/ untouched. After a second interruption, already restored
        # databases match the original digest and no longer require a write.
        for live, old, before, current in databases:
            tmp = _copy(old, live, before)
            try:
                _require(_hash(live) == current)
                os.replace(tmp, live)
                _sync_directory(live.parent)
            finally:
                tmp.unlink(missing_ok=True)
        for path, saved, digest in files:
            if _hash(saved) is None:
                tmp = _copy(path, saved, digest)
                try:
                    os.replace(tmp, saved)
                    _sync_directory(saved.parent)
                finally:
                    tmp.unlink(missing_ok=True)
            _require(_hash(saved) == digest and _hash(path) == digest)
            path.unlink()
            _sync_directory(path.parent)
        _require(not any(_review(root)[1:3]))
        cm.InstallReceipt(root, row).rolled_back()
        return {"rolled_back": True}
