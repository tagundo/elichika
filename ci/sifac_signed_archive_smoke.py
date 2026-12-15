"""Exercise the signed trial's own embedded server modules using a temporary GL installation."""
import concurrent.futures
import http.client
import time
import urllib.request
import hashlib
import io
import json
import os
from pathlib import Path
import sys
import tempfile
from unittest.mock import patch
import zipfile


def sha(path):
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


def prime(arc, root, selections):
    """Separate transport latency from the signed module's install/cache checks."""
    folder = root / "sifac-archive-trial"
    folder.mkdir()
    lib = arc.mv._library()

    def one(pair):
        kind, entry = pair
        address = "https://archive.org/download/" + arc.HOSTS[kind] + "/" + entry["file"]
        path = folder / entry["file"]
        assert path.parent == folder and not lib.url_refusal(address)
        size = entry["size"]
        opener = lib.default_opener()
        with path.open("xb") as out:
            for start in range(0, size, 4 << 20):
                end = min(size, start + (4 << 20)) - 1
                request = urllib.request.Request(address, headers={
                    "Range": f"bytes={start}-{end}", "Accept-Encoding": "identity"})
                for attempt in range(3):
                    try:
                        with opener.open(request, timeout=50) as response:
                            assert response.status == 206 and not lib.url_refusal(response.geturl())
                            assert response.headers["Content-Range"] == f"bytes {start}-{end}/{size}"
                            data = response.read(end-start+2)
                            if len(data) != end-start+1:
                                raise OSError("incomplete range")
                        break
                    except (OSError, http.client.HTTPException):
                        if attempt == 2:
                            raise
                        time.sleep(2 + 2 * attempt)
                out.write(data)
        assert path.stat().st_size == size and sha(path) == entry["sha256"]
        print("Verified cache", path.name, size, flush=True)

    with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(one, selections))


def exercise(apk, scratch):
    root, modules = scratch/"runtime", scratch/"app"
    with zipfile.ZipFile(apk) as package:
        with zipfile.ZipFile(io.BytesIO(package.read("assets/chaquopy/app.imy"))) as code:
            code.extractall(modules)
        for name in package.namelist():
            if name.startswith("assets/payload/assets/db/gl/") and not name.endswith("/"):
                dest = root/name.removeprefix("assets/payload/")
                dest.parent.mkdir(exist_ok=True, parents=True)
                dest.write_bytes(package.read(name))
    (root/"static").mkdir()
    sys.path[:0] = [str(modules), str(Path(__file__).resolve().parents[1]/"tests")]
    from adminui import serverctl
    from adminui.jobs import Job
    from adminui.tools import sifac_archive as arc, sifac_github as trials, sifac_stage_download as stage
    import mv_song_catalog_delta as delta
    import mv_song_pack
    from mv_pack_fixture import make_userdata
    from test_sifac_song_packs import Controller
    for m in (arc, trials, stage, arc.mv, mv_song_pack, delta, arc.mv._library()):
        p = Path(m.__file__)
        assert p.is_relative_to(modules) and p.suffix == ".pyc", p
    make_userdata(root)
    controller = Controller()
    expected = json.loads(Path("trial/input.json").read_bytes())
    base, update, other = expected["files"][1:]
    _, listed, offers = arc.read()
    current, = [row for row in listed.values() if row["fresh"] and row["song"]["live_id"] == 93230]
    assert current["song"]["catalogs"] == base["song"]["catalogs"]
    assert listed[update["song"]["sha256"]] == update
    base = current
    added, = [row for row in listed.values() if row["song"]["live_id"] == 94240]
    other, = [row for row in listed.values() if row["song"]["live_id"] == 94320]
    assert other["song"]["catalogs"] == expected["files"][3]["song"]["catalogs"]
    extra = [row for row in listed.values() if row["fresh"] and
             row["song"]["live_id"] not in (93230, 94320, 94240)]
    items = [("songs", row["song"]) for row in (base, update, other, added, *extra)]
    items.extend(("stages", entry) for offer in offers.values() for entry in offer[2]["assets"])
    prime(arc, root, items)
    results = []
    def perform(key, action, alternate=False):
        index = arc.options(alternate, "ko")
        choice, = (x for x in index["choices"] if x["value"] == key)
        assert choice["state"] == action, choice
        with serverctl.whole_job_server(print) as lifecycle:
            print("Checking", choice["label"], flush=True)
            result = trials.run(Job("verification", trials.TOOL), dict(archive=True, lang="ko",
                revision=index["revision"], pack=key, stages=alternate))
            lifecycle.successful = True
        print(result, flush=True)
        assert any(x["state"] == "installed" and x["value"] == key for x in arc.options(alternate, "ko")["choices"])
        results.append({"key": key, "action": action, "stage": alternate})

    with patch.dict(os.environ, {"SUKUSTA_BACKUP_ROOT": str(scratch/"backups"), "SUKUSTA_DIR": str(scratch/"library")}), \
            patch.object(serverctl, "_controller", controller), patch.object(arc.mv, "_root", return_value=root), \
            patch.object(trials, "Reader", side_effect=AssertionError("Private channel access")):
        assert any(x["state"] == "incompatible" and x["value"] == update["song"]["sha256"]
                   for x in arc.options(False, "ko")["choices"])
        perform(base["song"]["sha256"], "new")
        perform(other["song"]["sha256"], "new")
        perform(added["song"]["sha256"], "new")
        for row in extra:
            perform(row["song"]["sha256"], "new")
        state = sha(root/"userdata.db")
        perform("st005-93230", "new", True)
        assert stage.current(root) == [expected["pair"]["stage"]]
        assert delta.installed_catalog_digest(root, 93230) == base["song"]["catalogs"][0]
        for key, (source, stage_doc, link) in offers.items():
            if key == "st005-93230":
                continue
            perform(key, "new", True)
            assert stage_doc in stage.current(root)
            assert delta.installed_catalog_digest(root, link["live_id"]) == link["base"]
        assert len(stage.current(root)) == len(offers)
        perform(update["song"]["sha256"], "update")
        assert delta.installed_catalog_digest(root, 93230) == update["song"]["catalogs"][0]
        assert delta.installed_catalog_digest(root, 94320) == other["song"]["catalogs"][0]
        assert delta.installed_catalog_digest(root, 94240) == added["song"]["catalogs"][0]
        assert sha(root/"userdata.db") == state
        for row in extra:
            song = row["song"]
            assert delta.installed_catalog_digest(root, song["live_id"]) == song["catalogs"][0]
        assert controller.operations == ["stop","restart"]*(4+len(extra)+len(offers)), controller.operations
    print(json.dumps(dict(apk=sha(apk), checks=results, userDatabasePreserved=True,
                          transport="verified range cache", controller="simulated", host="CPython 3.13", device=False)))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(sys.argv[1]), Path(work))
