"""Self-test for the elichika admin panel.

Builds a synthetic install dir (dummy DBs + a minimal masterdata schema) so we can
exercise backup, restore, costume listing, clone adapter/database writes, and
the HTTP layer. Bundle isolation is covered by tests/test_costume_clone.py.
Run: python -m adminui.selftest
"""
import json
import os
import sqlite3
import tempfile
import threading
import urllib.request
from http.server import ThreadingHTTPServer

FAILS = []


def check(name, cond, detail=""):
    print(f"  [{'ok ' if cond else 'FAIL'}] {name}" + (f"  {detail}" if detail and not cond else ""))
    if not cond:
        FAILS.append(name)


def _make_fixture():
    root = tempfile.mkdtemp(prefix="adminui_selftest_")
    os.makedirs(os.path.join(root, "assets/db/gl"), exist_ok=True)
    os.makedirs(os.path.join(root, "assets/db/jp"), exist_ok=True)

    # dummy db files the backup list expects (content = their name, to verify restore).
    # NOTE: don't use a dictionary_*_k.db here - costume_clone writes into every existing
    # dictionary DB, so a non-sqlite dummy there would (correctly) make it fail.
    for rel in ("serverdata.db", "assets/db/gl/asset_a_en.db", "assets/db/gl/asset_i_en.db"):
        with open(os.path.join(root, rel), "w") as f:
            f.write(rel)

    # gl masterdata: m_suit + m_suit_view
    def make_masterdata(path):
        c = sqlite3.connect(path)
        c.execute("CREATE TABLE m_suit (id INTEGER PRIMARY KEY, member_m_id INTEGER, name TEXT, "
                  "thumbnail_image_asset_path TEXT, suit_release_route TEXT, suit_release_value TEXT, "
                  "model_asset_path TEXT, display_order INTEGER)")
        c.execute("INSERT INTO m_suit VALUES (5001, 101, 'k.costume_5001', 'thumb', 'route', 'val', 'model/path', 10)")
        c.execute("CREATE TABLE m_suit_view (suit_master_id INTEGER, model_asset_path TEXT)")
        c.commit()
        c.close()

    make_masterdata(os.path.join(root, "assets/db/gl/masterdata.db"))
    make_masterdata(os.path.join(root, "assets/db/jp/masterdata.db"))

    # gl english dictionary
    d = sqlite3.connect(os.path.join(root, "assets/db/gl/dictionary_en_k.db"))
    d.execute("CREATE TABLE m_dictionary (id TEXT PRIMARY KEY, message TEXT)")
    d.execute("INSERT INTO m_dictionary VALUES ('costume_5001', 'Test Costume')")
    d.commit()
    d.close()

    # userdata: one user
    u = sqlite3.connect(os.path.join(root, "userdata.db"))
    u.execute("CREATE TABLE u_status (user_id INTEGER)")
    u.execute("INSERT INTO u_status VALUES (1)")
    u.execute("CREATE TABLE u_suit (user_id INTEGER, suit_master_id INTEGER, is_new TEXT)")
    u.commit()
    u.close()
    return root


def test_backup_restore(root):
    print("backup / restore:")
    from adminui.tools.common import ensure_repo_on_path
    ensure_repo_on_path()
    import database_backup as bk
    import database_restore as rs

    ok = bk.backup_database_files()
    check("backup ran", ok)
    backups = rs.list_backup_folders()
    check("backup folder listed", len(backups) >= 1)

    # corrupt serverdata.db, then restore and verify it's recovered
    with open(os.path.join(root, "serverdata.db"), "w") as f:
        f.write("CORRUPTED")
    result = rs.restore_from_backup(backups[0])
    with open(os.path.join(root, "serverdata.db")) as f:
        restored = f.read()
    check("restore recovered serverdata.db", restored == "serverdata.db", f"got {restored!r}")
    check("restore reported files", len(result["restored"]) >= 1)


def test_costume(root):
    # This lightweight adapter smoke test also runs before optional model-editing
    # dependencies are installed. The dedicated clone tests exercise real native
    # bundles, asset catalogs, packages and rollback end-to-end.
    from unittest.mock import patch
    import costume_clone_assets

    class PreparedAssets:
        def __init__(self, models, new_id, source_ids, log):
            self.models = {(region, old): f"selftest/{new_id}/{region}/{old}"
                           for region, paths in models.items() for old in paths}
            from pathlib import Path
            self.packs = {}
            self.destination = Path("static")

        def registration_rows(self): return []
        def publish(self): pass
        def register(self): pass
        def commit(self): pass
        def rollback(self): pass
        def close(self): pass

    with patch.object(costume_clone_assets, "prepare_clone_assets", side_effect=PreparedAssets):
        _test_costume_metadata(root)


def _test_costume_metadata(root):
    print("costume clone:")
    from adminui.jobs import Job
    from adminui.tools.common import ensure_repo_on_path
    from adminui.tools.costume_clone import costume_options, run_costume_clone

    ensure_repo_on_path()
    import costume_clone

    opts = costume_options({"src_id": "101"})
    check("costume listing finds the suit", any(o["value"] == "5001" for o in opts),
          str(opts))

    job = Job("t", "costume_clone")
    run_costume_clone(job, {"src_id": "101", "costume": "5001", "tgt_id": "101",
                            "mask": "1", "stop_server": False, "backup": False})
    # verify a cloned suit + a user grant were inserted (in BOTH masterdata DBs)
    md = sqlite3.connect(os.path.join(root, "assets/db/gl/masterdata.db"))
    n_clone = md.execute("SELECT COUNT(*) FROM m_suit WHERE name LIKE '%_cloned'").fetchone()[0]
    md.close()
    jp = sqlite3.connect(os.path.join(root, "assets/db/jp/masterdata.db"))
    n_clone_jp = jp.execute("SELECT COUNT(*) FROM m_suit WHERE name LIKE '%_cloned'").fetchone()[0]
    jp.close()
    u = sqlite3.connect(os.path.join(root, "userdata.db"))
    n_grant = u.execute("SELECT COUNT(*) FROM u_suit").fetchone()[0]
    u.close()
    check("clone inserted a cloned suit (GL)", n_clone == 1, f"n={n_clone}")
    check("clone inserted a cloned suit (JP)", n_clone_jp == 1, f"n={n_clone_jp}")
    check("clone granted suit to user", n_grant == 1, f"n={n_grant}")
    d = sqlite3.connect(os.path.join(root, "assets/db/gl/dictionary_en_k.db"))
    n_dict = d.execute("SELECT COUNT(*) FROM m_dictionary WHERE id LIKE '%_cloned'").fetchone()[0]
    d.close()
    check("clone added a dictionary entry", n_dict == 1, f"n={n_dict}")

    # empty-target path: character 102 has no suits, so MIN(display_order) is NULL.
    # the old code crashed here (None - 1); now it must place the suit at order 0.
    job2 = Job("t2", "costume_clone")
    run_costume_clone(job2, {"src_id": "101", "costume": "5001", "tgt_id": "102",
                             "mask": "1", "stop_server": False, "backup": False})
    md = sqlite3.connect(os.path.join(root, "assets/db/gl/masterdata.db"))
    row = md.execute("SELECT display_order FROM m_suit WHERE member_m_id = 102").fetchone()
    md.close()
    check("clone onto a costume-less character succeeds", row is not None and row[0] == 0,
          f"row={row}")

    # validation: an unknown character id is rejected before any write
    try:
        costume_clone.clone_costume("101", "5001", "999", do_backup=False)
        check("invalid target id rejected", False, "no error raised")
    except ValueError:
        check("invalid target id rejected", True)

    # a costume that doesn't belong to the source character is rejected
    try:
        costume_clone.clone_costume("102", "5001", "101", do_backup=False)
        check("mismatched costume/source rejected", False, "no error raised")
    except ValueError:
        check("mismatched costume/source rejected", True)


def test_http():
    print("http routes:")
    from adminui.server import Handler
    httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    httpd.daemon_threads = True
    port = httpd.server_address[1]
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{port}"
    try:
        with urllib.request.urlopen(base + "/", timeout=5) as r:
            body = r.read()
        check("GET / 200 + html", r.status == 200 and "Elichika · Server content".encode("utf-8") in body)
        with urllib.request.urlopen(base + "/ui/app.js", timeout=5) as r:
            js = r.read()
        check("GET /ui/app.js 200", r.status == 200 and b"EventSource" in js)
        with urllib.request.urlopen(base + "/ui/style.css", timeout=5) as r:
            check("GET /ui/style.css 200", r.status == 200)
        with urllib.request.urlopen(base + "/api/tools", timeout=5) as r:
            tools = json.loads(r.read())["tools"]
        ids = {t["id"] for t in tools}
        expected = {"backup", "restore", "costume_clone", "install_costume", "install_live",
                    "install_card", "install_tower", "install_mv_timeline_pack", "install_db",
                    "dictionary_swap"}
        check("GET /api/tools has all tools", expected <= ids, str(sorted(ids)))
        # localised labels: ?lang=ko should translate the English source labels
        with urllib.request.urlopen(base + "/api/tools?lang=ko", timeout=5) as r:
            ko = {t["id"]: t for t in json.loads(r.read())["tools"]}
        check("GET /api/tools?lang=ko translates", ko["backup"]["label"] == "데이터베이스 백업",
              ko["backup"]["label"])
        with urllib.request.urlopen(base + "/api/options/restore", timeout=5) as r:
            opts = json.loads(r.read())
        check("GET /api/options/restore", "options" in opts)
    finally:
        httpd.shutdown()


def test_character_names():
    print("character-name table parity:")
    import sys
    repo = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))  # elichika/
    for p in (repo, os.path.join(repo, "modtools")):
        if p not in sys.path:
            sys.path.insert(0, p)
    import character_names
    try:
        import llas_asset_extractor as x
    except Exception as e:  # UnityPy/other dep absent locally — don't fail the suite
        check("extractor table present (skipped if absent)", True, f"skipped: {e}")
        return
    a, b = set(character_names.CHARACTERS), set(x.CHARACTERS)
    check("character id set matches extractor", a == b,
          f"shared-only={sorted(a - b)} extractor-only={sorted(b - a)}")


def main():
    root = _make_fixture()
    os.chdir(root)
    test_character_names()
    test_backup_restore(root)
    test_costume(root)
    test_http()
    print()
    if FAILS:
        print(f"FAILED: {len(FAILS)} -> {FAILS}")
        raise SystemExit(1)
    print("ALL PASSED")


if __name__ == "__main__":
    main()
