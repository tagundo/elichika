"""Rebuild a DB-only receipt for an ordinary ZIP installed before receipts existed.

The old backup contains no inventory of loose files. Check their exact content,
but never grant permission to unlink them. Replay only the bundled installers.
"""
from contextlib import ExitStack, closing, nullcontext
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory

import addon_store as store
import addon_zip
from adminui import i18n
from adminui.tools import addon_history as history, addon_remove as removal, installers
from database_maintenance import guard

DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}_[0-9]{2}-[0-9]{2}-[0-9]{2}")
INVALID = "Choose the original ZIP and the database backup made immediately before installation."
MISMATCH = "Could not verify this installation against the backup and ZIP. No record was added."
EXISTS = "This add-on already has an installation record."
DONE = "Installation record recovered. You can now remove the database entries separately. Pack and chart files are kept."
GL = "assets/db/gl/masterdata.db"
JP = "assets/db/jp/masterdata.db"
CARD = "assets/db/jp/asset_a_ja.db"


def require(ok, message=MISMATCH):
    if not ok:
        raise ValueError(message)


def _root():
    import mv_studio_manage
    return mv_studio_manage._backup_root(Path.cwd()).resolve()


def options(kind, params):
    if (params or {}).get("snapshot"):
        return installers.options_for(kind)(params)
    return [{"label": p.name, "value": p.name} for p in sorted(_root().glob("*"), reverse=True)
            if DATE.fullmatch(p.name) and p.is_dir() and not p.is_symlink()]


def _one(db, sql, *args):
    rows = db.execute(sql, args).fetchmany(2)
    require(len(rows) == 1)
    return rows[0]


def _absent(kind, item):
    require(not removal.HISTORY.is_symlink() and not os.path.lexists(store.JOURNAL))
    for path in removal.HISTORY.glob("*.json"):
        prior = removal._read(path.stem)
        if prior["kind"] == kind or (kind == "live" and prior["kind"] == "clone"):
            require(int(prior["id"]) != item, EXISTS)


class _Finished(Exception):
    """Stop the top-level installer before its normal completion callbacks."""


class Review:
    def __init__(self, kind, folder, scratch, stack, cancelled):
        self.kind, self.folder, self.scratch = kind, folder, scratch
        self.stack, self.cancelled = stack, cancelled
        self.inbox = scratch / "input"
        self.inbox.mkdir()
        self.extract = str(scratch / "extract") + os.sep
        self.answer = installers._Answers(False)
        self.copies = {}
        self.current = {}
        self.files = {}
        self.receipt = None

    @staticmethod
    def quiet(*args, **kwargs):
        pass

    def check(self):
        require(not self.cancelled(), history.STOPPED)

    def copy(self, path):
        self.check()
        removal._tables(path)
        current = Path.cwd() / path
        snapshot = self.folder / path
        require(current.resolve() == current and snapshot.resolve() == snapshot)
        dest = self.scratch / path
        if not dest.exists():
            history._copy_database(snapshot, current, dest)
        return str(dest)

    def read(self, path):
        if path not in self.current:
            removal._tables(path)
            source = Path.cwd() / path
            require(source.resolve() == source and source.is_file())
            db = self.stack.enter_context(closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)))
            db.execute("PRAGMA trusted_schema=OFF")
            self.current[path] = db
        return self.current[path]

    def database(self, path):
        if path not in self.copies:
            db = sqlite3.connect(self.copy(path), factory=store._Database)
            self.stack.callback(db.close)
            db.verifying = True
            db.execute("PRAGMA trusted_schema=OFF")
            db.execute("BEGIN")
            self.copies[path] = db
        return nullcontext(self.copies[path])

    def reading(self):
        def query(path, sql, *values):
            with self.database(path) as db:
                return db.execute(sql, values).fetchall()
        return nullcontext(query)

    def models(self):
        import costume_prepare
        import unity_platforms
        session = costume_prepare.Session(str(self.scratch))
        session.find = unity_platforms.originals(os.getcwd(), download=False)
        return nullcontext(session)

    def check_new_packs(self, names):
        paths = sorted(Path("assets/db").glob("*/asset_?_*.db"))
        catalogs = [self.copy(p.as_posix()) for p in paths if self.kind == "live" or p.parent.name == "jp"]
        require(catalogs)
        addon_zip.check_new_packs(names, catalogs)

    def check_known(self, field, value, paths, *args):
        return addon_zip.check_known(field, value, [self.copy(p) for p in paths], *args)

    def check_free(self, field, value, paths, *args):
        return addon_zip.check_free(field, value, [self.copy(p) for p in paths], *args)

    def pack(self, name, data=None, source=None):
        require(re.fullmatch(r"[a-zA-Z0-9_-]+", name))
        digest = store.digest(source) if source is not None else hashlib.sha256(data).hexdigest()
        self._file(False, name, digest)

    def chart(self, target, data):
        path = Path(target)
        require(path.parent == Path("assets/stages") and re.fullmatch(r"[0-9]+\.json", path.name))
        self._file(True, path.name, hashlib.sha256(data).hexdigest())

    def _file(self, stage, name, digest):
        self.check()
        folder = Path("assets/stages" if stage else store.pack_folder())
        path = folder / name
        require(not folder.is_symlink() and history._regular(path) and store.digest(path) == digest)
        require(self.files.setdefault((stage, name), digest) == digest)

    def live_choices(self, sheet, chorus, movie, presets):
        db = self.read(GL)
        live, music, jacket, title = _one(db, "SELECT live_id,music_id,jacket_asset_path,name FROM m_live "
                                          "WHERE bgm_path=? AND chorus_bgm_path=?", sheet, chorus)
        self.item = int(live)
        _absent("live", self.item)
        emblem, picture = _one(db, "SELECT id,emblem_asset_path FROM m_emblem WHERE name=?", title)
        diffs = db.execute("SELECT live_difficulty_id FROM m_live_difficulty WHERE live_id=? "
                           "ORDER BY live_difficulty_type", (live,)).fetchmany(4)
        missions = db.execute("SELECT id FROM m_mission WHERE CAST(mission_clear_condition_type AS INTEGER)=14 "
                              "AND mission_clear_condition_param1=? ORDER BY CAST(mission_clear_condition_count AS INTEGER)",
                              (live,)).fetchmany(4)
        require(len(diffs) == len(missions) == 3)
        self.numbers = {"m_live": iter((live, music)), "m_live_difficulty": iter(row[0] for row in diffs),
                        "m_emblem": iter((emblem,)),
                        "m_mission": iter(row[0] for row, fixed in zip(missions, presets) if fixed is None)}
        paths = [jacket, picture]
        if movie:
            paths.append(_one(db, "SELECT movie_asset_path FROM m_live_movie WHERE live_id=?", live)[0])
        self.paths = iter(paths)

    def card_choices(self, voice, member, passive, ability, images):
        db = self.read(JP)
        card, = _one(db, "SELECT id FROM m_card WHERE active_skill_voice_path=?", voice)
        self.item = int(card)
        _absent("card", self.item)
        model, = _one(db, "SELECT model_asset_path FROM m_suit WHERE id=?", card)
        unmasked = None
        if member == 209:
            unmasked, = _one(db, "SELECT model_asset_path FROM m_suit_view WHERE suit_master_id=? AND CAST(view_status AS INTEGER)=2", card)
        pictures = [_one(self.read(CARD), "SELECT asset_path FROM texture WHERE pack_name=?", name)[0] for name in images]
        self.paths = iter([model, unmasked, *pictures])
        active = db.execute("SELECT active_skill_master_id FROM m_card_active_skill WHERE card_master_id=? "
                            "ORDER BY skill_level", (card,)).fetchmany(6)
        levels = db.execute("SELECT passive_skill_master_id FROM m_card_passive_skill_original WHERE card_master_id=? "
                            "ORDER BY position,skill_level", (card,)).fetchmany(9)
        require(len(active) == 5 and len(levels) in (6, 8))
        # The installer allocates the second slot before PARTY levels 6 and 7.
        first = levels[:5] if passive is None else []
        second = levels[-1:] if ability is None else []
        extra = levels[5:-1] if passive is None else []
        self.numbers = {"m_card": iter((card,)), "m_active_skill": iter(row[0] for row in active),
                        "m_passive_skill": iter(row[0] for row in first + second + extra)}

    def number(self, cursor, sql, upper, lower=0):
        table = sql.split("FROM main.")[1].split()[0]
        if table in ("m_trade_product", "m_trade_product_content"):
            return 0  # unused by the card installer
        value = int(next(self.numbers[table]))
        require(lower <= value <= upper and cursor.execute(sql, (value,)).fetchone()[0] == 0)
        return value

    def live_path(self, cursor, sql):
        value = next(self.paths)
        require(re.fullmatch("[0-9a-f]{1,8}", value) and cursor.execute(sql, (value,)).fetchone()[0] == 0)
        return value

    def card_path(self, table):
        value = next(self.paths)
        if value is None:
            return None  # no second model for this member
        require(re.fullmatch("[0-9a-f]{1,8}", value))
        for platform in ("a", "i"):
            with self.database(f"assets/db/jp/asset_{platform}_ja.db") as db:
                require(not db.execute(f"SELECT 1 FROM {table} WHERE asset_path=?", (value,)).fetchone())
        return value

    def finish(self, path, kind, title, item_id, gacha=None):
        require(kind == self.kind and int(item_id) == self.item)
        _, raw = removal.receipt(kind, title, item_id, store.digest(path), self.copies, [], gacha)
        record = json.loads(raw)
        for path, tables in record["databases"].items():
            self.check()
            db = self.read(path)
            if "m_asset_package" in tables:
                # Version tokens are random on every installation. The package key,
                # rowid, pack count and every mapping must match the replay.
                columns, rows = tables["m_asset_package"]
                for row in rows:
                    version, = _one(db, "SELECT version FROM m_asset_package WHERE rowid=?", row[0])
                    require(re.fullmatch("[0-9a-f]{40}", version))
                    row[1 + columns.index("version")] = version
            require(removal._check_rows(db, path, tables, False))
        if kind == "card":
            # Missing banner data in the backup must not turn a banner update
            # into an apparent no-op. Refuse stale card inventories too.
            for name, sql in (("serverdata.db", "SELECT gacha_master_id,client_gacha FROM s_gacha "
                               "WHERE gacha_master_id BETWEEN 2230615 AND 2230617 ORDER BY gacha_master_id"),
                              (JP, "SELECT id FROM m_card ORDER BY id")):
                require(self.copies[name].execute(sql).fetchall() == self.read(name).execute(sql).fetchall())
            removal.check_previous_banner(self.read(JP), record)
        record["preserved"] = [[stage, name, digest] for (stage, name), digest in self.files.items()]
        data = json.dumps(record, ensure_ascii=False, allow_nan=False).encode()
        self.receipt = self.scratch / (hashlib.sha256(data).hexdigest() + ".json")
        self.receipt.write_bytes(data)
        raise _Finished


def recover(kind, job, params):
    snapshot = params.get("snapshot")
    require(kind in ("live", "card") and isinstance(snapshot, str) and DATE.fullmatch(snapshot), INVALID)
    folder = _root() / snapshot
    require(folder.is_dir() and not folder.is_symlink(), INVALID)
    names = installers._addon_list(params.get("addon"))
    require(len(names) == 1 and names[0].lower().endswith(".zip"), INVALID)
    source = installers._locate(kind, names[0])
    require(source and history._regular(Path(source)) and 0 < os.stat(source).st_size <= 512 << 20, INVALID)
    with guard("."), TemporaryDirectory(prefix="zip-record-") as work, ExitStack() as stack:
        require(not os.path.lexists(store.JOURNAL) and not removal.HISTORY.is_symlink())
        review = Review(kind, folder, Path(work).resolve(), stack, job.should_stop)
        review.check()
        archive = review.inbox / "source.zip"
        shutil.copyfile(source, archive)
        token = store.verification.set(review)
        try:
            installers._reload(installers.INSTALLERS[kind]["module"])
        except _Finished:
            pass
        except SystemExit as exc:
            raise ValueError(MISMATCH) from exc
        finally:
            store.verification.reset(token)
        require(review.receipt and store.digest(archive) == store.digest(source))
        _absent(kind, review.item)
        history.publish(review.receipt, job.should_stop)
        return review.item


def run(kind, job, params):
    lang = getattr(job, "lang", None)
    try:
        item = recover(kind, job, params)
    except (OSError, sqlite3.Error, ValueError, TypeError, KeyError, IndexError, StopIteration,
            RuntimeError, RecursionError, EOFError) as exc:
        message = str(exc) if str(exc) in (INVALID, EXISTS, history.STOPPED) else MISMATCH
        if message == history.STOPPED:
            return i18n.tr(message, lang)
        raise ValueError(i18n.tr(message, lang)) from exc
    return f"{i18n.tr(removal.KINDS[kind], lang)} · {item} · {i18n.tr(DONE, lang)}"
