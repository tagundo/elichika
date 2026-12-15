"""Add a reversible stage for a verified base, without publishing the alternate full pack."""
import json
import zipfile
from hashlib import sha256
from pathlib import Path


def add_offer(active, data, path, output=None):
    from adminui.tools import sifac_archive as archive
    import sifac_stage_links as links
    stage = data["pair"]["stage"]
    row, = data["files"]
    song = row["song"]
    binding, = stage["link"]["songs"]
    assert row["fresh"] and song["sha256"] == data["pair"]["pack"]
    assert binding["live_id"] == song["live_id"] and binding["live_id"] != 94900
    assert not any(s["id"] == stage["id"] for s in active["stages"])
    base, = [s for s in active["songs"] if s["song"]["live_id"] == binding["live_id"]
             and s["song"]["catalogs"] == [binding["base"]]]
    assert base["fresh"] and binding["base"] not in song["catalogs"]
    actual = archive.trial.describe(path, "", True)
    del actual["path"]
    assert actual == row
    candidate = dict(active, stages=active["stages"] + [stage])
    _, _, offers = archive.parse(json.dumps(candidate).encode())
    key = stage["id"] + "-" + str(song["live_id"])
    assert offers[key][:2] == (base, stage)
    with zipfile.ZipFile(path) as z:
        assert z.testzip() is None
        files = json.loads(z.read("manifest.json"))["targets"]["standalone"]["files"]
        refs = [stage, *links.link_files(archive.stages.library([stage]))]
        for ref in refs:
            assert any(k.startswith("static/") and v["sha256"] == ref["sha256"]
                       and v["bytes"] == ref["size"] for k, v in files.items())
            raw = z.read("payload/" + ref["sha256"])
            assert len(raw) == ref["size"] and sha256(raw).hexdigest() == ref["sha256"]
            if output is not None:
                dst = output / ref["file"]
                assert dst.parent == output
                with dst.open("xb") as fp:
                    fp.write(raw)
    return candidate
