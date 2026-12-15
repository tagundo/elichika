"""Exercise the signed trial's own embedded server modules using a temporary GL installation."""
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
        state = sha(root/"userdata.db")
        perform("st005-93230", "new", True)
        assert stage.current(root) == [expected["pair"]["stage"]]
        assert delta.installed_catalog_digest(root, 93230) == base["song"]["catalogs"][0]
        perform(update["song"]["sha256"], "update")
        assert delta.installed_catalog_digest(root, 93230) == update["song"]["catalogs"][0]
        assert delta.installed_catalog_digest(root, 94320) == other["song"]["catalogs"][0]
        assert sha(root/"userdata.db") == state
        assert controller.operations == ["stop","restart"]*4, controller.operations
    print(json.dumps(dict(apk=sha(apk), checks=results, userDatabasePreserved=True,
                          controller="simulated", host="CPython 3.13", device=False)))


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as work:
        exercise(Path(sys.argv[1]), Path(work))
