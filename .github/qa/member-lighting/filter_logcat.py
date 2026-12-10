"""Reduce the whole-run device log (logcat -v epoch, rotated files) to the game's lines and highlights (QA only).

Copy of .github/qa/same-member/filter_logcat.py that also keeps every SIFAS-MV line (the stage performer lighting).
"""

import argparse
from collections import Counter
import json
from pathlib import Path
import re

EPOCH_LINE = re.compile(r"^\s*(\d+\.\d+)\s+(\d+)\s+(\d+)\s+([VDIWEFS])\s+(.*?)\s*:\s?(.*)$")
START_PROC = re.compile(r"Start proc (\d+):([\w.]+)")
TAGS = {"Unity", "IL2CPP", "il2cpp", "SIFAS-Material", "SIFAS-MV", "SIFAS-FoV", "SIFAS-FOV", "AndroidRuntime", "DEBUG",
        "libc", "CRIWARE", "CRIW", "FovMod", "crash_dump64", "tombstoned", "lowmemorykiller", "lmkd"}
MARKERS = ("Exception", "exception", "ANR in", "Fatal signal", "FATAL", "backtrace", "Material isolation")


def ordered(directory):
    """logcat -f rotation keeps logcat.txt newest and logcat.txt.N older; read oldest first."""
    files = list(Path(directory).glob("logcat.txt*"))
    def age(path):
        suffix = path.name[len("logcat.txt"):].lstrip(".")
        return -(int(suffix) if suffix.isdigit() else 0)
    return sorted(files, key=age)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--logcat", type=Path, required=True)
    parser.add_argument("--result", type=Path, required=True)
    parser.add_argument("--package", required=True)
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    pids = set()
    try:
        pids |= {int(pid) for pid in json.loads(args.result.read_text(encoding="utf-8")).get("pids") or ()}
    except (OSError, ValueError):
        pass
    files = ordered(args.logcat)
    lines = [line for path in files for line in path.read_text(encoding="utf-8", errors="replace").splitlines()]
    for line in lines:
        found = START_PROC.search(line)
        if found and found.group(2) == args.package:
            pids.add(int(found.group(1)))
    game, highlights, tags = [], [], Counter()
    for line in lines:
        match = EPOCH_LINE.match(line)
        if not match:
            continue
        _, pid, _, level, tag, body = match.groups()
        mine = int(pid) in pids
        if not (mine or tag in TAGS or args.package in body):
            continue
        game.append(line)
        tags[tag] += 1
        if tag in TAGS or any(marker in body for marker in MARKERS) or (mine and level in "EF"):
            highlights.append(line)
    (args.output / "logcat-game.txt").write_text("\n".join(game) + "\n", encoding="utf-8")
    (args.output / "logcat-highlights.txt").write_text("\n".join(highlights) + "\n", encoding="utf-8")
    summary = {"files": [path.name for path in files], "lines": len(lines), "gamePids": sorted(pids),
               "gameLines": len(game), "highlightLines": len(highlights), "tags": dict(tags.most_common(60)),
               "materialLines": [line for line in highlights if "SIFAS-Material" in line or "Material isolation" in line][-200:],
               "exceptionLines": [line for line in highlights if "xception" in line][:200],
               "lightingLines": [line for line in game if (EPOCH_LINE.match(line) or [None] * 5)[4] == "SIFAS-MV"
                                 or "performer lighting" in line or "performer shaders" in line][-600:]}
    (args.output / "logcat-summary.json").write_text(json.dumps(summary, indent=1, ensure_ascii=False) + "\n",
                                                     encoding="utf-8")
    print(json.dumps({key: summary[key] for key in ("files", "lines", "gamePids", "gameLines", "highlightLines")}))


if __name__ == "__main__":
    main()
