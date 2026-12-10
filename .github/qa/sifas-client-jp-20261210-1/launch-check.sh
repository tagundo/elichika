#!/usr/bin/env bash
# Launch smoke test for the JP FOVMOD client update.
# usage: launch-check.sh SERIAL PKG OLD_APK NEW_APK NEW_CODE OLD_HELPER_SHA NEW_HELPER_SHA EVIDENCE_DIR GAME_ACTIVITY SETTINGS_ACTIVITY
# Exit 0: the update and the fresh install both launched, stayed alive and run the new helper.
# Exit 1: the new APK failed where the public APK did not.
# Exit 2: inconclusive, because the public APK did not stay alive on this device either.
set -euo pipefail
S=$1 PKG=$2 OLD_APK=$3 NEW_APK=$4 NEW_CODE=$5 OLD_HELPER=$6 NEW_HELPER=$7 EV=$8 GAME=$9 SETTINGS=${10}
SAMPLES=(10 20 30 45 60 75 90)
mkdir -p "$EV"
results="$EV/results.jsonl"; : > "$results"

a() { adb -s "$S" "$@"; }
sh_() { a shell "$@" | tr -d '\r'; }

package_field() { # name
  sh_ dumpsys package "$PKG" | sed -n "s/^ *$1=\([^ ]*\).*/\1/p" | head -1
}

installed_helper_sha() {
  local base dir
  base=$(sh_ pm path "$PKG" | sed -n 's/^package://p' | head -1)
  dir=${base%/base.apk}
  if [[ -n "$dir" ]] && sh_ ls "$dir/lib/arm64/libfovmod.so" >/dev/null 2>&1; then
    sh_ sha256sum "$dir/lib/arm64/libfovmod.so" | cut -d ' ' -f 1
  else
    echo "not-extracted"
  fi
}

launch_check() { # label expected_helper
  local label=$1 expected=$2 start pid first_pid="" alive=1 mapped=0 samples=() helper code name
  a shell am force-stop "$PKG" || true
  a logcat -c || true
  a logcat -b crash -c || true
  a shell 'rm -f /data/tombstones/*' >/dev/null 2>&1 || true
  helper=$(installed_helper_sha)
  code=$(package_field versionCode)
  name=$(package_field versionName)
  # The launcher entry is the FoV settings screen; open it briefly, then start the game itself.
  local settings_alive=0
  a shell am start -W -n "$PKG/$SETTINGS" > "$EV/$label-settings-start.txt" 2>&1 || true
  sleep 5
  # Capture first: grep -q closing a pipe early would fail the pipeline under pipefail.
  local activities
  activities=$(sh_ dumpsys activity activities || true)
  if [[ -n "$(sh_ pidof "$PKG" || true)" && "$activities" == *"$PKG/$SETTINGS"* ]]; then settings_alive=1; fi
  a exec-out screencap -p > "$EV/$label-settings.png" || true
  a shell am force-stop "$PKG" || true
  sleep 1
  a shell am start -W -n "$PKG/$GAME" > "$EV/$label-game-start.txt" 2>&1 || true
  start=$(date +%s)
  for t in "${SAMPLES[@]}"; do
    while (( $(date +%s) - start < t )); do sleep 1; done
    pid=$(sh_ pidof "$PKG" || true)
    samples+=("$t:${pid:-none}")
    if [[ -z "$pid" ]]; then
      alive=0
    else
      [[ -z "$first_pid" ]] && first_pid=$pid
      [[ "$pid" == "$first_pid" ]] || alive=0
      local maps
      maps=$(a shell cat "/proc/$pid/maps" 2>/dev/null || true)
      if [[ "$maps" == *libfovmod.so* ]]; then
        mapped=1
        grep 'libfovmod\.so' <<<"$maps" | awk '{print $6}' | sort -u > "$EV/$label-helper-maps.txt"
      fi
    fi
    if [[ $t == 30 || $t == 90 ]]; then a exec-out screencap -p > "$EV/$label-$t.png" || true; fi
  done
  local windows focus
  windows=$(sh_ dumpsys window || true)
  focus=$(grep -m1 'mCurrentFocus' <<<"$windows" | sed 's/^ *//' || true)
  a logcat -d -v threadtime > "$EV/$label-logcat.txt" || true
  a logcat -b crash -d > "$EV/$label-crash.txt" || true
  local crashes fatal tombs fov
  crashes=$(grep -c -F "$PKG" "$EV/$label-crash.txt" || true)
  fatal=$(grep -c -E 'Fatal signal|FATAL EXCEPTION|ANR in '"$PKG" "$EV/$label-logcat.txt" || true)
  tombs=$(sh_ 'ls /data/tombstones 2>/dev/null | wc -l' || echo 0)
  fov=$(grep -c -i 'fovmod' "$EV/$label-logcat.txt" || true)
  a shell am force-stop "$PKG" || true
  jq -n --arg label "$label" --arg code "$code" --arg name "$name" --arg helper "$helper" \
    --arg expected "$expected" --argjson alive "$alive" --argjson mapped "$mapped" \
    --argjson crashes "${crashes:-0}" --argjson fatal "${fatal:-0}" --argjson tombs "${tombs:-0}" \
    --argjson fov "${fov:-0}" --arg samples "${samples[*]}" --argjson settings "$settings_alive" --arg focus "$focus" \
    '{label: $label, versionCode: $code, versionName: $name, helperSha256: $helper,
      helperMatches: ($helper == $expected), aliveAllSamples: ($alive == 1), helperMapped: ($mapped == 1),
      crashBufferLines: $crashes, fatalLogLines: $fatal, tombstones: $tombs, fovmodLogLines: $fov,
      settingsScreenOpened: ($settings == 1), focusAt90s: $focus, pidSamples: $samples}' >> "$results"
}

# 1. Public JP 2026.12.03.2 as the baseline a current player has installed.
a install "$OLD_APK" > "$EV/install-old.txt" 2>&1
first_install=$(package_field firstInstallTime)
launch_check baseline-2026.12.03.2 "$OLD_HELPER"

# 2. In-place update, keeping the installed app's data, exactly like a player updating.
a install -r "$NEW_APK" > "$EV/install-update.txt" 2>&1
update_ok=0
if grep -q '^Success' "$EV/install-update.txt" && [[ "$(package_field versionCode)" == "$NEW_CODE" &&
   "$(package_field firstInstallTime)" == "$first_install" ]]; then update_ok=1; fi
launch_check update-2026.12.10.1 "$NEW_HELPER"

# 3. Fresh install for new players.
a uninstall "$PKG" > "$EV/uninstall.txt" 2>&1
a install "$NEW_APK" > "$EV/install-fresh.txt" 2>&1
launch_check fresh-2026.12.10.1 "$NEW_HELPER"

jq -s --argjson update_ok "$update_ok" '
  def ok: .settingsScreenOpened and .aliveAllSamples and .helperMatches and .crashBufferLines == 0 and .fatalLogLines == 0 and .tombstones == 0;
  (.[0]) as $base | (.[1]) as $upd | (.[2]) as $fresh |
  {inPlaceUpdateAccepted: ($update_ok == 1), runs: .,
   baselineHealthy: ($base | ok),
   helperLoadMatchesBaseline: (($base.helperMapped | not) or ($upd.helperMapped and $fresh.helperMapped)),
   verdict: (if ($base | ok) | not then "INCONCLUSIVE_BASELINE_DID_NOT_STAY_ALIVE"
             elif ($update_ok == 1) and ($upd | ok) and ($fresh | ok) and
                  (($base.helperMapped | not) or ($upd.helperMapped and $fresh.helperMapped))
             then "PASS" else "FAIL" end)}' "$results" > "$EV/summary.json"
cat "$EV/summary.json"
case $(jq -r .verdict "$EV/summary.json") in
  PASS) exit 0 ;;
  FAIL) exit 1 ;;
  *) exit 2 ;;
esac
