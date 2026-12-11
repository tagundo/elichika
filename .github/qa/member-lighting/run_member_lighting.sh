#!/usr/bin/env bash
# Member-lighting MV QA in the GL client (QA only; disposable ARM64 runner, Redroid and host Go Elichika).
# Derived from .github/qa/same-member/run_same_member.sh: the same standalone GL route of the pinned
# standalone QA commit (OCR + Frida navigation, ordinary taps), extended by prepare_lighting.py.
# The server is the Elichika 2026.12.08.3 source. CLIENT_KIND is release (the published APK) or fixed
# (the same APK with this commit's libfovmod.so); CLIENTS_JSON is the build job's receipt.
# usage: run_member_lighting.sh CLIENT_KIND DECK CLIENT_APK CLIENT_SIGNER CLIENTS_JSON PACK CLONE_PACK|- OUT_DIR
#        SERVER_CHECKOUT STANDALONE_CHECKOUT
set -euo pipefail
umask 077

client_kind=$1
deck_name=$2
client=$(realpath -- "$3")
signer_sha=$4
clients_json=$(realpath -- "$5")
pack=$(realpath -- "$6")
clone_pack=$7
out=$(realpath -m -- "$8")
server=$(realpath -- "$9")
standalone=$(realpath -- "${10}")
here=$(cd -- "$(dirname -- "$0")" && pwd)
scenario_name="$client_kind-$deck_name"
test "$GITHUB_ACTIONS" = true
test "$(uname -m)" = aarch64
[[ "$out" == "$RUNNER_TEMP/"* && ! -e "$out" ]]
[[ "$server" == "$GITHUB_WORKSPACE/"* ]]
mkdir -m 700 "$out"

# Batch mode (song=batch): the workflow writes this job's pins file (same schema, server = batch head H, packs and
# client from the batch manifest and the batch client build) under RUNNER_TEMP and sets QA_BATCH=1.
scenarios="$here/scenarios.json"
if [[ "${QA_BATCH:-}" == 1 ]]; then
  scenarios=$(realpath -- "$QA_BATCH_PINS")
  [[ "$scenarios" == "$RUNNER_TEMP/"* && -f "$scenarios" ]]
fi
plan=$(jq -ec --arg name "$deck_name" '.decks[$name]' "$scenarios")
live=$(jq -er .pack.liveId "$scenarios")
deck_type=2
uses_clone=$(jq -r .clonePack <<<"$plan")
server_sha=$(jq -er .server.commit "$scenarios")
package=$(jq -er .client.package "$scenarios")
case "$client_kind" in
  release)
    client_sha=$(jq -er .client.sha256 "$scenarios")
    [[ "$signer_sha" == $(jq -er .client.signer "$scenarios") ]]
    [[ $(jq -er .release.apkSha256 "$clients_json") == "$client_sha" ]]
    pins=$(jq -c '.release.symbols | {status: .amv_game_get_status, bind: .amv_game_try_bind_loaded}' "$clients_json");;
  fixed)
    client_sha=$(jq -er .fixed.apkSha256 "$clients_json")
    [[ "$signer_sha" == $(jq -er .fixed.signer "$clients_json") ]]
    pins=$(jq -c '.fixed.symbols | {status: .amv_game_get_status, bind: .amv_game_try_bind_loaded}' "$clients_json");;
  *) exit 2;;
esac
[[ "$uses_clone" == true && "$clone_pack" != - || "$uses_clone" == false && "$clone_pack" == - ]]
expected=$(jq -c '.slots | map({key: (.[0] | tostring), value: [.[1], .[2]]}) | from_entries' <<<"$plan")
scenario_env=$(jq -cn --arg name "$scenario_name" --argjson live "$live" --argjson deck "$deck_type" \
  --argjson expected "$expected" '{name: $name, liveId: $live, deckType: $deck, expectedDeck: $expected}')

scratch=$(mktemp -d "$RUNNER_TEMP/member-lighting.XXXXXXXX")
container=member-lighting-gl
serial=127.0.0.1:5556
container_started=false
phase=tooling
evidence="$scratch/evidence"
startup_log="$scratch/startup.log"
device_log=/data/local/tmp/member-lighting-log
exit_code=

collect() {
  set +e
  printf '%s\n' "$phase" > "$out/phase.txt"
  printf '%s\n' "${exit_code:-not-run}" > "$out/navigation-exit-code.txt"
  if "$container_started"; then
    timeout 30 adb -s "$serial" shell "kill \$(cat $device_log/pid) 2>/dev/null; sleep 1" >/dev/null 2>&1
    timeout 300 adb -s "$serial" pull "$device_log" "$out/device-logcat" >/dev/null 2>&1
    timeout 30 adb -s "$serial" shell "cat /data/user/0/$package/files/fovmod_status.txt 2>&1" > "$out/fovmod_status.txt" 2>&1
    timeout 30 adb -s "$serial" shell 'ls -l /data/tombstones /data/anr 2>&1' > "$out/tombstones.txt" 2>&1
    timeout 30 adb -s "$serial" exec-out screencap -p > "$out/final-screen.png" 2>/dev/null
    timeout 30 adb -s "$serial" shell "pidof $package" > "$out/final-pid.txt" 2>&1
  fi
  if [[ -d "$evidence" ]]; then cp -a "$evidence" "$out/navigation-evidence"; fi
  if [[ -d "$scratch/watch" ]]; then cp -a "$scratch/watch" "$out/watch"; fi
  for name in control.log startup.log seed-deck.txt install-pack.json install-clone-pack.json client-check.txt aliases.json; do
    if [[ -f "$scratch/$name" ]]; then cp "$scratch/$name" "$out/$name"; fi
  done
  if [[ -d "$scratch/host" ]]; then
    mkdir -p "$out/host-build"
    for name in host-go-fixture.json go-build.log server-data-init.log; do
      if [[ -f "$scratch/host/$name" ]]; then cp "$scratch/host/$name" "$out/host-build/$name"; fi
    done
  fi
  # The synthetic account password never leaves the runner: drop any collected file that holds it.
  private="$scratch/host/synthetic-account.private.json"
  if [[ -f "$private" ]]; then
    secret=$(jq -r .password "$private")
    if [[ -n "$secret" ]]; then
      grep -rlF -e "$secret" "$out" 2>/dev/null | while IFS= read -r leaked; do
        printf '%s\n' "${leaked#"$out"/}" >> "$out/dropped-files.txt"
        rm -f -- "$leaked"
      done
    fi
    unset secret
  fi
  find "$out" -name '*private*' -type f -delete
  if [[ -d "$out/device-logcat" ]]; then
    "$python" -I -B "$here/filter_logcat.py" --logcat "$out/device-logcat" --result "$out/watch/same-member-result.json" \
      --package "$package" --output "$out" > "$out/filter-logcat.txt" 2>&1
    tar -C "$out" -czf "$out/device-logcat.tar.gz" device-logcat && rm -rf "$out/device-logcat"
  fi
}
cleanup() {
  code=$?
  collect
  if "$container_started"; then
    adb disconnect "$serial" >/dev/null 2>&1 || true
    docker rm -f -v "$container" >/dev/null 2>&1 || true
  fi
  rm -rf -- "$scratch"
  printf 'Member-lighting QA %s ended in phase %s with code %s\n' "$scenario_name" "$phase" "$code" >&3
  exit "$code"
}
python=python3
exec 3>&1 >> "$scratch/control.log" 2>&1
trap cleanup EXIT
progress() {
  phase=$1
  printf 'Member-lighting QA %s phase %s\n' "$scenario_name" "$phase" >&3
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
"$qa_python" -I -B "$here/prepare_lighting.py" --toolkit "$toolkit" --standalone-root "$standalone"
if command -v node >/dev/null; then node --check "$toolkit/qa/unity_ui.registered.bundle.js"; fi
"$qa_python" -B "$toolkit/qa/prepare_ocr_languages.py" --destination "$scratch/tessdata" --evidence "$evidence"

progress client
printf '%s  %s\n' "$client_sha" "$client" | sha256sum --check --status
signer=$(apksigner verify --print-certs "$client" | awk '/^Signer #[0-9]+ certificate SHA-256 digest:/ {print tolower($NF)}' | sort -u)
[[ "$signer" == "$signer_sha" ]]
helper_sha=$(unzip -p "$client" lib/arm64-v8a/libfovmod.so | sha256sum | cut -d' ' -f1)
[[ "$helper_sha" == $(jq -er ".$client_kind.helperSha256" "$clients_json") ]]
printf 'kind %s\napk %s\nsigner %s\nlibfovmod.so %s\npins %s\n' "$client_kind" "$client_sha" "$signer" "$helper_sha" "$pins" \
  > "$scratch/client-check.txt"
cat "$scratch/client-check.txt" >&3
aapt dump badging "$client" > "$scratch/client-badging.txt"
grep -q "^package: name='$package' " "$scratch/client-badging.txt"
curl -fsSLo "$scratch/frida.xz" --retry 3 --max-filesize 20000000 \
  https://github.com/frida/frida/releases/download/16.6.6/frida-server-16.6.6-android-arm64.xz
observer_sha=$(jq -er '.frida.sha256' "$toolkit/qa/frozen-fixtures.json")
printf '%s  %s\n' "$observer_sha" "$scratch/frida.xz" | sha256sum --check --status
xz -dc "$scratch/frida.xz" > "$scratch/frida-server"
jq --arg source "$server_sha" --arg sha "$client_sha" --argjson bytes "$(stat -c %s "$client")" \
  --arg name "$(basename -- "$client")" --slurpfile pins "$scenarios" \
  '.server.source_commit = $source | .clients.GL += {release_id: $pins[0].client.releaseId,
    asset_id: $pins[0].client.assetId, name: $name, bytes: $bytes, sha256: $sha}' \
  "$toolkit/qa/frozen-fixtures.json" > "$scratch/fixtures.json"

progress server
[[ $(git -C "$server" rev-parse HEAD) == "$server_sha" ]]
"$qa_python" -B "$toolkit/qa/build_host_go_fixture.py" --source-root "$server" \
  --source-sha "$server_sha" --output "$scratch/host"
if [[ "$uses_clone" == true ]]; then
  python3 -I -B "$here/install_pack.py" --server "$server" --pack "$(realpath -- "$clone_pack")" \
    --sha256 "$(jq -er .clonePack.sha256 "$scenarios")" --live "$(jq -er .clonePack.liveId "$scenarios")" \
    --asset "$(jq -er .clonePack.assetId "$scenarios")" > "$scratch/install-clone-pack.json"
  jq -c '{memberMapping, formation, pickerSlots, asset}' "$scratch/install-clone-pack.json" >&3
fi
python3 -I -B "$here/install_pack.py" --server "$server" --pack "$pack" \
  --sha256 "$(jq -er .pack.sha256 "$scenarios")" --live "$live" --asset "$(jq -er .pack.assetId "$scenarios")" \
  > "$scratch/install-pack.json"
jq -c '{memberMapping, formation, pickerSlots, asset}' "$scratch/install-pack.json" >&3
if [[ "${QA_BATCH:-}" == 1 ]]; then
  {
    python3 -I -B "$here/../batch/assert_aliases.py" --server "$server" --live "$live"
    if [[ "$uses_clone" == true ]]; then
      python3 -I -B "$here/../batch/assert_aliases.py" --server "$server" --live "$(jq -er .clonePack.liveId "$scenarios")"
    fi
  } > "$scratch/aliases.json"
  jq -c . "$scratch/aliases.json" >&3
fi
(cd "$server" && CGO_ENABLED=0 go build -trimpath -o "$scratch/seed-deck" "$here/seed_lighting_deck.go")
deck=$(jq -c --argjson live "$live" '{liveId: $live, slots: (.slots | map({position: .[0], memberId: .[1], suitId: .[2]}))}' \
  <<<"$plan")
(cd "$server" && env -u GH_TOKEN -u GITHUB_TOKEN ELICHIKA_TEST_RUNTIME="$server" SAME_MEMBER_DECK="$deck" \
  "$scratch/seed-deck") > "$scratch/seed-deck.txt" 2>&1
grep '^custom MV deck stored: \|^scoped MV costumes granted' "$scratch/seed-deck.txt" >&3

progress android
docker run --detach --privileged --name "$container" --publish "$serial:5555" --volume /data "$REDROID_IMAGE" \
  androidboot.use_memfd=true androidboot.redroid_gpu_mode=guest androidboot.redroid_width=1280 \
  androidboot.redroid_height=720 androidboot.redroid_fps=15 ro.secure=0
container_started=true
ready=0
for attempt in $(seq 1 120); do
  timeout 10 adb connect "$serial" >/dev/null 2>&1 || true
  if [[ $(timeout 10 adb -s "$serial" shell getprop sys.boot_completed 2>/dev/null | tr -d '\r') == 1 ]]; then
    ready=1
    break
  fi
  sleep 2
done
test "$ready" = 1
test "$(timeout 10 adb -s "$serial" shell getprop ro.product.cpu.abi | tr -d '\r')" = arm64-v8a
timeout 60 adb -s "$serial" shell 'echo disposable-private-client-qa > /data/local/tmp/CODEX_DISPOSABLE_CLIENT_QA'
printf '%s\n' '_ --use-gl=angle --use-angle=vulkan' > "$scratch/webview-command-line"
timeout 60 adb -s "$serial" push "$scratch/webview-command-line" /data/local/tmp/webview-command-line
timeout 60 adb -s "$serial" shell chmod 644 /data/local/tmp/webview-command-line
timeout 60 adb -s "$serial" shell settings --user 0 put secure immersive_mode_confirmations confirmed
# Whole-run device log (rotated files, 256 MiB at most), independent of the navigation's own log readers.
# Only logcat itself goes to the background, with no adb stream left open (the same fix as 37d3a5c1 made
# for the same-member route: a backgrounded "mkdir && logcat" list kept adb's output open forever).
timeout 30 adb -s "$serial" shell "mkdir -p $device_log"
timeout 30 adb -s "$serial" shell "nohup logcat -v epoch -b main,system,crash -f $device_log/logcat.txt -r 16384 -n 16 \
  >/dev/null 2>&1 </dev/null & echo \$! > $device_log/pid" || echo "device log start returned $?"
timeout 10 adb -s "$serial" shell "kill -0 \$(cat $device_log/pid)" || echo "device log is not running"

progress playback
export MV_EXPORT_LIVE="$live" REGISTERED_STANDALONE_FIXTURE="$server" REGISTERED_STANDALONE_METRICS="$scratch/metrics.json"
export MV_PRESEED_QUALITY=10 MV_EXPORT_FALLBACK_LIVE= MV_FOV_ORIENTATION=portrait MV_EXPORT_LANDSCAPE=1
export SAME_MEMBER_SCENARIO="$scenario_env" SAME_MEMBER_OUT="$scratch/watch" MEMBER_LIGHTING_PINS="$pins"
export TESSDATA_PREFIX="$scratch/tessdata" OMP_THREAD_LIMIT=1 PYTHONDONTWRITEBYTECODE=1
unset GH_TOKEN GITHUB_TOKEN REGISTERED_EXPECT_NATIVE_PICKER
exit_code=0
(
  cd "$toolkit"
  timeout --signal=TERM --kill-after=30s 3000s "$qa_python" -Bu "$toolkit/qa/native_ocr_control.py" \
    --serial "$serial" --fixtures "$scratch/fixtures.json" --host-server-root "$server" \
    --host-server-receipt "$scratch/host/host-go-fixture.json" --server-source "$server" \
    --client-apk "$client" --evidence "$evidence" --mv-focus \
    --unity-agent "$toolkit/qa/unity_ui.registered.bundle.js" --frida-server "$scratch/frida-server" \
    --max-seconds 2400 --one-native-download-retry
) > "$startup_log" 2>&1 || exit_code=$?
progress collected
outcome=$(jq -r '.outcome // "NO_WATCH_RESULT"' "$scratch/watch/same-member-result.json" 2>/dev/null || echo NO_WATCH_RESULT)
printf 'Member-lighting QA %s: navigation exit %s, outcome %s\n' "$scenario_name" "$exit_code" "$outcome" >&3
[[ "$outcome" == LOADED_AND_PLAYING ]]
progress finished
