"""Transport immutable, independent song or stage inputs. No activation or releases."""
import json
import os
from pathlib import Path
import re
import zipfile
import sifac_stage_upload as ia


def plan(data, temp, root, prepare):
    original = json.loads(Path("trial/input.json").read_bytes())
    if data["items"] != original["items"] or data["sessions"] != original["sessions"]:
        raise ValueError("Unexpected destination")
    kind = data["kind"]
    if kind not in ("songs", "stages") or not 1 <= len(data["files"]) <= (65 if kind == "songs" else 30):
        raise ValueError("Unexpected batch")
    ia.select(kind)
    item = data["items"][kind]
    folder = root / kind
    if prepare:
        folder.mkdir(parents=True)
    rows = []
    codes = set()
    for source in data["files"]:
        code, spec = source["code"], source["song"]
        pattern = r"st(?:0(?:0[1-9]|1[1-9])|1(?:0[1-9]|1[0-2]))" if kind == "stages" else r"[0-9]{4}"
        if code in codes or not re.fullmatch(pattern, code):
            raise ValueError("Invalid independent input ID")
        codes.add(code)
        h = spec["sha256"]
        ext = ".bin" if kind == "stages" else ".zip"
        name = "sfb_" + code + "_" + h[:24] + ext
        if not re.fullmatch(r"[0-9a-f]{64}", h) or spec["file"] != name or not 0 < spec["size"] < 100 << 20:
            raise ValueError("Invalid independent input")
        row = dict(file=name, size=spec["size"], sha256=h,
                   archive_url="https://archive.org/download/" + item + "/" + name)
        if prepare:
            path = temp / h
            if kind == "songs":
                with zipfile.ZipFile(path) as z:
                    members = z.namelist()
                    if not 2 <= len(members) <= 64 or len(members) != len(set(members)):
                        raise ValueError("Unexpected song archive")
                    if not all(re.fullmatch(r"(?:static/[A-Za-z0-9_]+|assets/stages/[0-9]+\.json)", p) for p in members):
                        raise ValueError("Invalid song entry")
                    if any(m.compress_type != zipfile.ZIP_STORED for m in z.infolist()) or z.testzip():
                        raise ValueError("Corrupt song data")
            os.link(path, folder / name)
        rows.append(row)
    if prepare:
        (root / "verified-inputs.json").write_text(json.dumps(rows, indent=2))
    # This job only appends files to the existing collections.
    result = dict(item=item, session=data["sessions"][kind], metadata={}, stages=rows)
    return kind, result
