#!/usr/bin/env bash
set -euo pipefail
umask 077

probe=()
toolkit_options=()
draft_package=
draft_playback=()
case "$1" in
  --stock-download) probe=(--probe download) ;;
  --stock-home) probe=(--probe home); toolkit_options=(--stop-at-home) ;;
  --stock-deck) probe=(--probe deck); toolkit_options=(--stop-at-deck) ;;
  --draft-deck) probe=(--probe deck); toolkit_options=(--stop-at-deck); draft_package=$(realpath -- "$2"); shift ;;
  --draft-playback) draft_playback=(--playback); draft_package=$(realpath -- "$2"); shift ;;
  *) fixture=$(realpath -- "$1") ;;
esac
client=$(realpath -- "$2")
metrics=$(realpath -m -- "$3")
python=$4
root=$(cd -- "$(dirname -- "$0")/../../.." && pwd)
test "$GITHUB_ACTIONS" = true
test "$(uname -m)" = aarch64
[[ "$metrics" == "$RUNNER_TEMP/"* && ! -e "$metrics" ]]

scratch=$(mktemp -d "$RUNNER_TEMP/standalone-0540.XXXXXXXX")
server=$(mktemp -d "$GITHUB_WORKSPACE/.standalone-0540.XXXXXXXX")
container=original-client-qa
serial=127.0.0.1:5556
container_started=false
source_created=false
phase=tooling
evidence="$scratch/evidence"
startup_log="$scratch/startup.log"
write_startup_metrics() {
  "$python" -B "$root/qa/native-mv/standalone/startup_metrics.py" --evidence "$evidence" \
    --log "$startup_log" --metrics "$metrics" --exit-code "$1" "${probe[@]}"
}
cleanup() {
  code=$?
  if [[ "$code" != 0 && "$phase" == playback && ( ${#probe[@]} == 0 || ! -e "$metrics" ) ]]; then
    write_startup_metrics "$code" || true
  fi
  if "$container_started"; then
    adb disconnect "$serial" >/dev/null 2>&1 || true
    docker rm -f -v "$container" >/dev/null 2>&1 || true
  fi
  if "$source_created"; then
    git -C "$root" worktree remove --force "$server" >/dev/null 2>&1 || true
  else
    rmdir -- "$server" 2>/dev/null || true
  fi
  rm -rf -- "$scratch"
  if [[ "$code" != 0 && ! -e "$metrics" ]]; then
    schema=elichika.registered-standalone-mv/1
    if [[ ${#probe[@]} != 0 ]]; then schema=elichika.standalone-native-startup/1; fi
    printf '{"schema":"%s","status":"failed","phase":"%s"}\n' "$schema" "$phase" > "$metrics"
  fi
}
trap cleanup EXIT
exec 3>&1 >> "$scratch/control.log" 2>&1
progress() {
  phase=$1
  printf 'Standalone 0540 QA phase %s\n' "$phase" >&3
}

progress tooling
sudo apt-get install -y --no-install-recommends tesseract-ocr tesseract-ocr-eng
python3 -m venv "$scratch/venv"
qa_python="$scratch/venv/bin/python"
"$qa_python" -m pip install --disable-pip-version-check -q 'Pillow==11.0.0' 'frida==16.6.6'
toolkit="$scratch/toolkit"
toolkit_ref=c04501f6ad25184dd63deadd9e976e835756ad2c
git init -q "$toolkit"
git -C "$toolkit" fetch -q --depth 1 https://github.com/tagundo/elichika.git "$toolkit_ref"
git -C "$toolkit" checkout -q --detach "$toolkit_ref"
"$qa_python" -B "$root/qa/native-mv/standalone/prepare_toolkit.py" --toolkit "$toolkit" "${toolkit_options[@]}"
"$qa_python" -B "$toolkit/qa/prepare_ocr_languages.py" --destination "$scratch/tessdata" --evidence "$evidence"

progress package
client_sha=cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924
signer_sha=fed020601692d2e759286831ad229f0c8e4562a8e90f9067d7472fa5fc99f930
printf '%s  %s\n' "$client_sha" "$client" | sha256sum --check --status
signer=$(apksigner verify --print-certs "$client" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {print tolower($NF)}')
[[ "$signer" == "$signer_sha" ]]
aapt dump badging "$client" > "$scratch/client-badging.txt"
grep -q "^package: name='com.klab.lovelive.allstars.global' " "$scratch/client-badging.txt"
curl -fsSLo "$scratch/frida.xz" --retry 3 --max-filesize 20000000 \
  https://github.com/frida/frida/releases/download/16.6.6/frida-server-16.6.6-android-arm64.xz
observer_sha=$(jq -er '.frida.sha256' "$toolkit/qa/frozen-fixtures.json")
printf '%s  %s\n' "$observer_sha" "$scratch/frida.xz" | sha256sum --check --status
xz -dc "$scratch/frida.xz" > "$scratch/frida-server"
source_sha=$(git -C "$root" rev-parse HEAD)
jq --arg source "$source_sha" --arg sha "$client_sha" --argjson bytes "$(stat -c %s "$client")" \
  '.server.source_commit = $source | .clients.GL += {release_id:467621731,asset_id:826843106,
    name:"LLAS_GL_FOVMOD_2026.11.27.1.apk",bytes:$bytes,sha256:$sha}' \
  "$toolkit/qa/frozen-fixtures.json" > "$scratch/fixtures.json"

progress server
git -C "$root" worktree add --detach "$server" "$source_sha"
source_created=true
git -C "$server" submodule update --init --recursive --depth 1 assets modtools
"$qa_python" -B "$toolkit/qa/build_host_go_fixture.py" --source-root "$server" \
  --source-sha "$source_sha" --output "$scratch/host"
if [[ -n "$draft_package" ]]; then
  progress package-install
  if ! live=$(PYTHONPATH="$root/qa/native-mv/server:$root/modtools:$root" "$python" -B \
      "$root/qa/native-mv/standalone/prepare_server.py" --draft-package "$draft_package" --destination "$server" \
      "${draft_playback[@]}" 2>"$scratch/package-error.log"); then
    # Only known Python exception classes and our own source locations leave this worker.
    sed -nE 's@.*(mv_song_pack\.py|mv_song_catalog_delta\.py|prepare_server\.py)", line ([0-9]+).*@\1:\2@p
      s@^((PackError|CatalogError|ImportError|ValueError|KeyError|FileNotFoundError|sqlite3\.OperationalError))[:].*@\1@p' \
      "$scratch/package-error.log" >&3
    exit 1
  fi
  [[ "$live" == 93000 ]]
  fixture=$server
elif [[ ${#probe[@]} == 0 ]]; then
  live=$(PYTHONPATH="$root/qa/native-mv/server:$root/modtools:$root" "$python" -B \
    "$root/qa/native-mv/standalone/prepare_server.py" --fixture "$fixture" --destination "$server")
  [[ "$live" =~ ^[1-9][0-9]*$ ]]
fi
if [[ ${#probe[@]} == 0 ]]; then
  export REGISTERED_STANDALONE_FIXTURE="$fixture" REGISTERED_STANDALONE_METRICS="$metrics" MV_EXPORT_LIVE="$live"
  export REGISTERED_STANDALONE_OBSERVE_DEPTH=1
  export MV_PRESEED_QUALITY=10
fi
if (( ${#draft_playback[@]} != 0 )); then export REGISTERED_EXPECT_NATIVE_PICKER=1; fi
if [[ ${probe[1]:-} == deck ]]; then
  export MV_EXPORT_LIVE="${live:-12035}" MV_PRESEED_QUALITY=10
fi

progress android
docker run --detach --privileged --name "$container" --publish "$serial:5555" --volume /data "$REDROID_IMAGE" \
  androidboot.use_memfd=true androidboot.redroid_gpu_mode=guest androidboot.redroid_width=1280 \
  androidboot.redroid_height=720 androidboot.redroid_fps=15 ro.secure=0
container_started=true
ready=0
for attempt in $(seq 1 120); do
  adb connect "$serial" >/dev/null 2>&1 || true
  if [[ $(adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then
    ready=1
    break
  fi
  sleep 2
done
test "$ready" = 1
test "$(adb -s "$serial" shell getprop ro.product.cpu.abi | tr -d '\r')" = arm64-v8a
adb -s "$serial" shell 'echo disposable-private-client-qa > /data/local/tmp/CODEX_DISPOSABLE_CLIENT_QA'
printf '%s\n' '_ --use-gl=angle --use-angle=vulkan' > "$scratch/webview-command-line"
adb -s "$serial" push "$scratch/webview-command-line" /data/local/tmp/webview-command-line
adb -s "$serial" shell chmod 644 /data/local/tmp/webview-command-line
adb -s "$serial" shell settings --user 0 put secure immersive_mode_confirmations confirmed

progress playback
export MV_EXPORT_FALLBACK_LIVE= MV_FOV_ORIENTATION=portrait MV_EXPORT_LANDSCAPE=1
export TESSDATA_PREFIX="$scratch/tessdata" OMP_THREAD_LIMIT=1 PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN
ocr_args=(--mv-focus --unity-agent "$toolkit/qa/unity_ui.registered.bundle.js"
  --frida-server "$scratch/frida-server" --max-seconds 2400 --one-native-download-retry)
if [[ ${probe[1]:-} == download ]]; then ocr_args=(--download-start-diagnostic --max-seconds 600); fi
exit_code=0
(
  cd "$toolkit"
  timeout --signal=TERM --kill-after=30s 3000s "$qa_python" -Bu "$toolkit/qa/native_ocr_control.py" \
    --serial "$serial" --fixtures "$scratch/fixtures.json" --host-server-root "$server" \
    --host-server-receipt "$scratch/host/host-go-fixture.json" --server-source "$server" \
    --client-apk "$client" --evidence "$evidence" "${ocr_args[@]}"
) > "$startup_log" 2>&1 || exit_code=$?
if [[ ${#probe[@]} == 0 ]]; then
  [[ "$exit_code" == 0 ]] || exit "$exit_code"
  if (( ${#draft_playback[@]} != 0 )); then
    "$python" -B "$root/qa/native-mv/standalone/startup_metrics.py" --evidence "$evidence" \
      --log "$startup_log" --metrics "$metrics" --exit-code 0 --record-playback
  fi
  jq -e '.status == "verified" and .naturalFinish == true' "$metrics" >/dev/null
else
  write_startup_metrics "$exit_code"
  jq -e '.status == "verified"' "$metrics" >/dev/null
fi
progress finished
