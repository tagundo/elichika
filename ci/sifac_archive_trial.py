"""Prepare and publish only hash-pinned trial downloads. No release or APK changes."""
import json
import os
from pathlib import Path
import shutil
import sys
import zipfile

sys.path.append(str(Path(__file__).resolve().parent))
import sifac_stage_upload as ia
import sifac_song_packs as songs
import sifac_stage_library as stages
import sifac_stage_links as links

TEMP = Path(os.environ["RUNNER_TEMP"])
ROOT = TEMP / "sifac-publish"
DATA = json.loads(Path("trial/input.json").read_bytes())
KINDS = ("songs", "stages")


def manifest(kind, entries):
    doc = {"schema": 1, "archive_item": DATA["items"][kind],
           "archive_session": DATA["sessions"][kind], "github_release_tag": "", kind: entries}
    lib = songs if kind == "songs" else stages
    lib.validate(doc)
    return doc


def save(doc, name, kind):
    lib = songs if kind == "songs" else stages
    path = ROOT / name
    path.write_bytes(lib.dump_manifest(doc))
    errors = lib.check(path, ROOT/kind)
    if kind == "stages":
        errors += links.check(path, ROOT/kind)
    if errors:
        raise ValueError(errors)


def prepare():
    for kind in KINDS:
        (ROOT/kind).mkdir(parents=True)
    pair, base, upgrade, second = DATA["files"]
    stage = DATA["pair"]["stage"]
    assert pair["song"]["sha256"] == DATA["pair"]["pack"]
    assert not upgrade["fresh"] and base["fresh"] and second["fresh"]
    assert upgrade["replaces"] == base["song"]["catalogs"]
    link, = stage["link"]["songs"]
    assert link["base"] == base["song"]["catalogs"][0]
    stage_doc = manifest("stages", [stage])
    for row in DATA["files"]:
        s = row["song"]
        src = TEMP / s["sha256"]
        assert songs.read_pack(src) == s
        with zipfile.ZipFile(src) as z:
            assert z.testzip() is None
            files = json.loads(z.read("manifest.json"))["targets"]["standalone"]["files"]
            old = sorted(ia._sha256_hex(z.read(k)) for k in z.namelist()
                         if k.startswith("catalog/standalone.previous"))
            assert old == row["replaces"]
            if row == pair:
                for ref in [stage, *links.link_files(stage_doc)]:
                    assert any(k.startswith("static/") and v["sha256"] == ref["sha256"]
                               for k, v in files.items())
                    dst = ROOT/"stages"/ref["file"]
                    with dst.open("xb") as dest, z.open("payload/"+ref["sha256"]) as inp:
                        shutil.copyfileobj(inp, dest)
                    assert stages.sha256_file(dst) == (ref["size"], ref["sha256"])
            else:
                shutil.copyfile(src, ROOT/"songs"/s["file"])
    save(stage_doc, "stages.json", "stages")
    save(manifest("songs", [base["song"], second["song"]]), "fresh.json", "songs")
    save(manifest("songs", [upgrade["song"]]), "upgrade.json", "songs")


def plans():
    for kind in KINDS:
        ia.select(kind)
        lib = ia.library
        if kind == "songs":
            doc = lib.load_manifest(ROOT/"fresh.json")
            entries = doc["songs"] + lib.load_manifest(ROOT/"upgrade.json")["songs"]
        else:
            doc = lib.load_manifest(ROOT/"stages.json")
            entries = doc["stages"] + links.link_files(doc)
        session = doc["archive_session"]
        meta = lib.archive_metadata(session)
        meta["title"] += " (trial)"
        meta["description"] = ("Trial downloads for the Elichika server. This collection is in development. "
            "Install only a compatible version. Default song packs contain their own stages. "
            "0230 B41 is for upgrading B35 st011 only. No new license is asserted.")
        rows = []
        for entry in entries:
            row = {k: entry[k] for k in ("file", "size", "sha256", "md5") if k in entry}
            row["archive_url"] = dict(lib.source_urls(doc, entry))["archive.org"]
            rows.append(row)
        yield kind, {"item": doc["archive_item"], "session": session, "metadata": meta, "stages": rows}


def main(mode):
    if mode == "plan":
        prepare()
    for kind, plan in plans():
        folder, actions = ROOT/kind, TEMP/(kind + ".json")
        account = TEMP/(kind + "-account.json")
        if mode in ("plan", "publish"):
            ia.reconcile(plan, folder, actions, ia.default_opener())
        if mode == "publish":
            ia.upload(plan, folder, actions, TEMP/"ia/bin/ia", os.environ, account)
        if mode == "confirm":
            ia.confirm(plan, folder, ia.default_opener(), ia.load_account(account))
    if mode == "confirm":
        print("Every trial file was read from its public URL and verified.")


if __name__ == "__main__":
    main(sys.argv[1])
