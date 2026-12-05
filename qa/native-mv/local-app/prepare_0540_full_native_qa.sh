#!/usr/bin/env bash

set -euo pipefail
umask 077
work=$(realpath "$1")
archive=$(realpath "$2")
python=$(realpath --no-symlinks "$3")
device=$4
root=$(git rev-parse --show-toplevel)
server="$root/qa/native-mv/server"
local_app="$root/qa/native-mv/local-app"

mkdir "$work/full-0540"
private="$work/full-0540"
sudo apt-get install -y qemu-user-static squashfs-tools libarchive13t64
git submodule update --init --depth 1 modtools
git init -q "$private/noesis"
git -C "$private/noesis" fetch -q --depth 1 https://github.com/tagundo/noesis-llsifac.git cf61a39c0d194742e1a52fb0ac608b84c0828921
git -C "$private/noesis" checkout -q --detach FETCH_HEAD
git init -q "$private/stage-tools"
git -C "$private/stage-tools" fetch -q --depth 1 https://github.com/tagundo/SIFAS-MODDING-HELPING-TOOLS.git f7e665ded64b56b35f8282be912c3f5659de44eb
git -C "$private/stage-tools" checkout -q --detach FETCH_HEAD
curl -fsSL --retry 3 -o "$private/orbis.AppImage" \
  https://github.com/Antti/orbis/releases/download/v0.6.0/orbis-cli-0.6.0-linux-x86_64.AppImage
printf '698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd  %s\n' "$private/orbis.AppImage" | sha256sum -c
unsquashfs -quiet -o 944632 -d "$private/orbis" "$private/orbis.AppImage" usr/bin/orbis
cat > "$private/orbis-cli" <<'SH'
#!/usr/bin/env bash
exec qemu-x86_64-static "$(dirname "$0")/orbis/usr/bin/orbis" "$@"
SH
chmod 700 "$private/orbis-cli"

export SIFAC_TOOLS_DIR="$private/noesis/tools"
export PYTHONPATH="$root:$root/modtools:$server"
"$python" -B "$local_app/sifac_source_control.py" receive --repo "$GITHUB_REPOSITORY" \
  --run "$GITHUB_RUN_ID" --attempt "$GITHUB_RUN_ATTEMPT" --commit "$GITHUB_SHA" -- \
  "$python" -B "$private/stage-tools/tests/sifac_qa_source_job.py" "$private/source" \
    --tools-dir "$SIFAC_TOOLS_DIR" --orbis "$private/orbis-cli"

apk="$work/local.apk"
adb -s "$device" shell pm grant com.tagundo.elichika android.permission.POST_NOTIFICATIONS
adb -s "$device" shell appops set --uid com.tagundo.elichika MANAGE_EXTERNAL_STORAGE allow
"$python" -B "$local_app/replay_registered_mv_qa.py" capture --serial "$device" \
  --apk "$apk" --apk-sha256 "$(sha256sum "$apk" | cut -d ' ' -f 1)" --output "$private/initialized"
"$python" -B - "$private" <<'PY'
from contextlib import closing
from hashlib import sha256
from pathlib import Path
import sqlite3
import sys

from prepare_sifac_0540_body_audio import NICO_MODEL
from webtools.core import mv_studio_game as game

private = Path(sys.argv[1])
root = private / "initialized"
catalog_path = game._gl_android_catalog_path(root / "assets/db/gl")
with closing(sqlite3.connect((catalog_path / "asset_a_en.db").as_uri() + "?mode=ro", uri=True)) as catalog:
    model = game._resource(catalog, "member_model", NICO_MODEL[0], "nico")
    if not model or model["pack_name"] != NICO_MODEL[1]:
        raise RuntimeError("The Android stock Nico pack differs.")
    game._link_bundle_packs(catalog, [model])
data = game.load_asset(root, model, download=True)
if data is None or sha256(data).hexdigest() != NICO_MODEL[2]:
    raise RuntimeError("The Android stock Nico asset differs.")
(private / "nico-model.unity3d").write_bytes(data)
PY

"$python" -B "$server/patch_sifac_0540_stage_alignment.py" --package "$archive" \
  --motion "$private/source/mot_09_nico_0540_MTH.bmarc" --rest "$private/source/mod_09_nico.bmarc" \
  --stock-model "$private/nico-model.unity3d" --noesis-tools "$SIFAC_TOOLS_DIR" \
  --modtools "$root/modtools" --output "$private/body.unity3d"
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
