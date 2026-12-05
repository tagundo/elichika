#!/usr/bin/env bash

set -euo pipefail
umask 077
work=$(realpath "$1")
archive=$(realpath "$2")
python=$(realpath --no-symlinks "$3")
root=$(git rev-parse --show-toplevel)
server="$root/qa/native-mv/server"
local_app="$root/qa/native-mv/local-app"

mkdir "$work/full-0540"
private="$work/full-0540"
git submodule update --init --depth 1 modtools
export PYTHONPATH="$root:$root/modtools:$server"
"$python" -B "$local_app/sifac_compact_source_control.py" receive --repo "$GITHUB_REPOSITORY" \
  --run "$GITHUB_RUN_ID" --attempt "$GITHUB_RUN_ATTEMPT" --commit "$GITHUB_SHA" \
  --output "$private/body-correction" --sha256 4f00699e1880a78f8b3b5abdf9c61a55efa072ecfe34e77a03486dc6f726d1a5
"$python" -B "$server/patch_sifac_0540_body_from_compact_lanes.py" apply --package "$archive" \
  --patch "$private/body-correction" --output "$private/body.unity3d"
printf '6499e20d7568af49dc57a8e5bce30a48c38717734ddbf2647a3f2b40886e1a29  %s\n' "$private/body.unity3d" | sha256sum -c
unlink "$private/body-correction"
"$python" -B "$server/patch_sifac_0540_lip_timeline.py" --archive "$archive" \
  --modtools "$root/modtools" --output "$private/lips"
"$python" -B "$server/patch_sifac_0540_prop_bind_poses.py" --package "$archive" \
  --plain "$private/prop.unity3d" --encrypted "$private/prop.pack"
"$python" -B "$server/revise_sifac_0540_pack.py" --archive "$archive" \
  --body "$private/body.unity3d" --prop "$private/prop.unity3d" \
  --editor-timeline "$private/lips/editor.timeline.enc" --standalone-timeline "$private/lips/standalone.timeline.enc" \
  --output "$private/SIFAC-0540-Revision-2-Model-Fix.sifasmv"
"$python" -B - "$archive" "$private" <<'PY'
import json
from pathlib import Path
import sys
from zipfile import ZipFile

from make_0540_prop_only_qa import compose_for_clean_install
from mv_song_pack import describe

archive, private = (Path(x) for x in sys.argv[1:])
final = private / "SIFAC-0540-Revision-2-Model-Fix.sifasmv"
clean = private / "SIFAC-0540.sifasmv"
expected = {"editor": "ccd92b84339f47632ae1b339c6f019e1fb565019cc912e1a470303999812e486",
            "standalone": "bfe65cdd047693798faefcadd059ea4ea37f9f4d0819b4377e78a503a30f7295"}
body = "3dd87a1359660a6cbc9a3468a921f9a65b5ecb185bb5e6a3f9209566848bdd3e"
prop = "f0d840fde16229d37ae2f74705a85f4424d7a89d1ecdef3a4a80ca406d362278"
timeline = {"editor": "6e3da3b42b987f0046a9d5f18e086b7a569a11d7013bc286102b067fdb7900d3",
            "standalone": "38ef1abbda63031ffe369fdeefa4249682d07912bc3f0108c1535edadff2551a"}
with ZipFile(archive) as base, ZipFile(final) as new:
    previous = json.loads(base.read("manifest.json"))["targets"]
    profiles = json.loads(new.read("manifest.json"))["targets"]
    for target, profile in profiles.items():
        old_hashes = {row["sha256"] for row in previous[target]["files"].values()}
        new_hashes = {row["sha256"] for row in profile["files"].values()}
        if profile["catalog"]["sha256"] != expected[target] or new_hashes - old_hashes != {body, prop, timeline[target]}:
            raise RuntimeError("The final rebuilt 0540 package differs from its verified inner payloads.")
    for name in ("editor-prop", "stage"):
        (private / f"{name}-receipt.json").write_bytes(base.read(f"receipts/{name}.json"))
compose_for_clean_install(final, clean)
describe(clean)
print("Verified full revised 0540 catalogs and exact body, prop, lip timeline payloads")
PY
