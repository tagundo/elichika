#!/usr/bin/env bash
set -euo pipefail

if [[ $# -lt 3 ]]; then
  printf 'Usage: %s ELICHIKA_SOURCE PINNED_GL_APK EMPTY_WORK_DIRECTORY [--stock-packs-only | --archive-fallback --prefetch-song-packages --prefetch-common-cutin --prefetch-loading-card --edited-replay]\n' "$0" >&2
  exit 2
fi
root=$(cd -- "$1" && pwd)
apk=$(realpath -- "$2")
work=$(realpath -- "$3")
shift 3
stock_packs_only=false
if [[ $# == 1 && "${1:-}" == --stock-packs-only ]]; then
  stock_packs_only=true
  shift
fi
edited_replay=false
for option in "$@"; do
  case "$option" in
    --archive-fallback|--prefetch-song-packages|--prefetch-common-cutin|--prefetch-loading-card) ;;
    --edited-replay) edited_replay=true ;;
    *) printf 'Unsupported fixture option: %s\n' "$option" >&2; exit 2 ;;
  esac
done
lab=$(cd -- "$(dirname -- "$0")/.." && pwd)
if "$edited_replay"; then
  editor_root=$(cd -- "$lab/../.." && pwd)
  export PYTHONPATH="$editor_root:$editor_root/modtools${PYTHONPATH:+:$PYTHONPATH}"
fi
expected_source=f67b48f93fe70ee90fa2605d020c84acdb693995
expected_assets=1b0154db2976ba345fb30f3516018bb04d408ce1
profile_size=16391747
profile_sha=ffe3108328bba399c2ec8cde57df170c84b3116e1831d1a3a5cdb343ac029b53
profile_url=https://archive.org/download/elichika-assets-20261115-e316340d-fa6f6031-b00/elichika-selective-five-v1/profiles/gl/android/en.json

if ! "$stock_packs_only"; then
  [[ "$(git -C "$root" rev-parse HEAD)" == "$expected_source" ]]
fi
[[ "$(git -C "$root/assets" rev-parse HEAD)" == "$expected_assets" ]]
[[ -z "$(git -C "$root" status --porcelain --untracked-files=no)" ]]
[[ -d "$work" && ! -e "$work/device-fixture" ]]
umask 077

python3 - "$lab/server" "$profile_url" "$profile_size" "$profile_sha" "$work/GL-Android-English.json" <<'PY'
import hashlib
from pathlib import Path
import sys

sys.path.insert(0, sys.argv[1])
from archive_https import PublicHTTP

manifest_url, size, expected, output = sys.argv[2:]
size = int(size)
with PublicHTTP().open(manifest_url, size) as response:
    payload = response.read(size + 1)
if len(payload) != size or hashlib.sha256(payload).hexdigest() != expected:
    raise SystemExit("The published GL Android English inventory does not match its pinned digest.")
with Path(output).open("xb") as inventory:
    inventory.write(payload)
PY

if "$stock_packs_only"; then
  exec python3 -B "$lab/server/stage_native_player_packs.py" \
    --session "$lab/inputs/fixtures/1203503-golden-session.json" \
    --inventory "$work/GL-Android-English.json" --catalog "$root/assets/db/gl/asset_a_en.db" \
    --physical-root "$work/packs" --output "$work/original-packs" --receipt "$work/stock-pack-receipt.json" \
    --zip "$work/private-mv-cache.zip" --fetch-missing --include-common-cutin --include-loading-card
fi

(cd -- "$root" && go build -o "$work/elichika-server" .)
protocol="$lab/server/probe_protocol.py"
expected_protocol=b33ebe671877997a3e0f7f05c74afd923bd18af63dbf58d4b403d8045b879295
printf '%s  %s\n' "$expected_protocol" "$protocol" | sha256sum --check --status

exec python3 -B "$lab/server/start_native_mv_fixture.py" \
  --binary "$work/elichika-server" --product "$root" --apk "$apk" \
  --session "$lab/inputs/fixtures/1203503-golden-session.json" \
  --archive-inventory "$work/GL-Android-English.json" \
  --protocol "$protocol" --private-root "$work/device-fixture" "$@"
