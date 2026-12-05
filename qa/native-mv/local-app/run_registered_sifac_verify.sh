#!/usr/bin/env bash
set -euo pipefail
umask 077

apk=$1
device=$2
metrics=$3
standalone_only=${VERIFY_SIFAC_STANDALONE_ONLY:-false}
if [[ "$standalone_only" == true ]]; then
  [[ $# == 5 ]]
fi
standalone_metrics=${5:-}
root=$(pwd)
private=$(mktemp -d "$RUNNER_TEMP/sifac-0540.XXXXXXXX")
phase=tooling
cleanup() {
  code=$?
  rm -rf -- "$private"
  if [[ "$code" != 0 && -n "$standalone_metrics" && ! -e "$standalone_metrics" ]]; then
    printf '{"schema":"elichika.registered-standalone-mv/1","status":"failed","phase":"%s"}\n' \
      "$phase" > "$standalone_metrics"
  fi
  if [[ "$code" != 0 && "$standalone_only" != true && ! -e "$metrics" ]]; then
    printf '{"schema":"elichika.registered-mv-metrics/1","status":"failed","phase":"%s","firstFrame":false}\n' \
      "$phase" > "$metrics"
  fi
}
trap cleanup EXIT

sudo apt-get update -qq
sudo apt-get install -y --no-install-recommends ffmpeg g++ libarchive13t64 \
  python3-dev python3-venv qemu-user-static squashfs-tools
docker build --platform linux/arm64 --tag elichika-sifac-blender:4.3.2 - <<'DOCKERFILE'
FROM debian:13-slim@sha256:8aa5a7bf5a1955bddbe7d74fcdd0b91ab30e74362a8b73af672b0481b35b44a0
RUN apt-get update -qq && apt-get install -y --no-install-recommends blender python3-numpy \
    && rm -rf /var/lib/apt/lists/*
DOCKERFILE
cat > "$private/blender" <<'SH'
#!/usr/bin/env bash
working=$(dirname "$0")
exec docker run --rm --network none --user "$(id -u):$(id -g)" \
  --volume "$working:$working" --workdir "$working" --env "BLENDER_USER_RESOURCES=$working/blender-data" \
  --entrypoint /usr/bin/blender elichika-sifac-blender:4.3.2 "$@"
SH
chmod 700 "$private/blender"
"$private/blender" --background --factory-startup --python-exit-code 1 --python-expr \
  'import bpy, numpy; assert bpy.app.version == (4, 3, 2); bpy.ops.export_scene.fbx(filepath="blender-smoke.fbx")'
test -s "$private/blender-smoke.fbx"
python3 -m venv "$private/venv"
python="$private/venv/bin/python"
"$python" -m pip install --disable-pip-version-check -q UnityPy==1.25.0 numpy==2.2.6 websockets==15.0.1
git submodule update --init --depth 1 modtools
git init -q "$private/noesis"
git -C "$private/noesis" fetch -q --depth 1 https://github.com/tagundo/noesis-llsifac.git cf61a39c0d194742e1a52fb0ac608b84c0828921
git -C "$private/noesis" checkout -q --detach FETCH_HEAD
stage_tools="$private/stage-tools"
stage_tools_ref=f7e665ded64b56b35f8282be912c3f5659de44eb
git init -q "$stage_tools"
git -C "$stage_tools" fetch -q --depth 1 https://github.com/tagundo/SIFAS-MODDING-HELPING-TOOLS.git "$stage_tools_ref"
git -C "$stage_tools" checkout -q --detach "$stage_tools_ref"

orbis_image="$private/orbis.AppImage"
curl -fsSL --retry 3 -o "$orbis_image" \
  https://github.com/Antti/orbis/releases/download/v0.6.0/orbis-cli-0.6.0-linux-x86_64.AppImage
printf '698328815d4ffc3395bb4364b65095598c06bef34d900ac4bfe5b30fd77efbdd  %s\n' "$orbis_image" | sha256sum --check --status
unsquashfs -quiet -o 944632 -d "$private/orbis" "$orbis_image" usr/bin/orbis
cat > "$private/orbis-cli" <<'SH'
#!/usr/bin/env bash
exec qemu-x86_64-static "$(dirname "$0")/orbis/usr/bin/orbis" "$@"
SH
chmod 700 "$private/orbis-cli"

export SIFAC_TOOLS_DIR="$private/noesis/tools"
export PYTHONPATH="$root/modtools:$root:$root/qa/native-mv/server"
source_root="$private/source"
local_app=qa/native-mv/local-app
server=qa/native-mv/server
phase=source
"$python" -B "$local_app/sifac_source_control.py" receive --repo "$GITHUB_REPOSITORY" \
  --run "$GITHUB_RUN_ID" --attempt "$GITHUB_RUN_ATTEMPT" --commit "$GITHUB_SHA" -- \
  "$python" -B "$stage_tools/tests/sifac_qa_source_job.py" "$source_root" --tools-dir "$SIFAC_TOOLS_DIR" --orbis "$private/orbis-cli" --include-stage-particles

apk_sha=$(sha256sum "$apk" | cut -d ' ' -f 1)
phase=catalog-initialization
adb -s "$device" shell pm clear com.tagundo.elichika | grep -Fx Success
adb -s "$device" shell pm grant com.tagundo.elichika android.permission.POST_NOTIFICATIONS
adb -s "$device" shell appops set --uid com.tagundo.elichika MANAGE_EXTERNAL_STORAGE allow
"$python" -B "$local_app/replay_registered_mv_qa.py" capture --serial "$device" \
  --apk "$apk" --apk-sha256 "$apk_sha" --output "$private/initialized"
"$python" -B "$server/sifac_0540_stock.py" --source "$private/initialized" --output "$private/stock"
phase=body-audio
"$python" -B "$server/prepare_sifac_0540_body_audio.py" --source "$private/initialized" \
  --motion "$source_root/mot_09_nico_0540_MTH.bmarc" --rest "$source_root/mod_09_nico.bmarc" \
  --awb "$source_root/MUSIC_0540.awb" --score "$source_root/score.pac" \
  --noesis-tools "$SIFAC_TOOLS_DIR" --modtools "$root/modtools" --blender "$private/blender" --output "$private/body-audio"
phase=stage-conversion
stage_options=(--include-spotlight-shafts --include-cracker-particles)
if [[ $# == 5 ]]; then
  stage_options+=(--standalone-output "$private/standalone-stage")
fi
if [[ "$standalone_only" == true ]]; then
  stage_options+=(--standalone-spotlight-shafts)
fi
PYTHONPATH="$stage_tools:$PYTHONPATH" "$python" -B "$server/sifac_0540_stage.py" --source "$source_root" --stock-stage "$private/stock/stage.unity3d" \
  --stage-shader "$private/stock/stage-shader.unity3d" --stock-cube "$private/stock/stage-cube.unity3d" \
  --laser-shader "$private/stock/laser-shader.unity3d" --output "$private/stage" \
  "${stage_options[@]}" > "$private/stage-receipt.json"
phase=registration
register_fixture() {
  local output=$1
  local stage=$2
  local stage_motion=$3
  shift 3
  "$python" -B "$server/sifac_0540_fixture.py" --source "$private/initialized" --output "$output" \
    --timeline "$private/body-audio/stock-timeline.unity3d" --stock-timeline "$private/body-audio/stock-timeline.unity3d" \
    --bscam "$source_root/camera_anim_0540_00_main.bscam" --body "$private/body-audio/body.unity3d" \
    --stage "$stage" --stock-stage "$private/stock/stage.unity3d" --audio "$private/body-audio/audio" \
    --lyrics "$source_root/score_0540_lyrics_mahoutukaihazime.btlb" --score "$source_root/score.pac" \
    --character-timeline "$source_root/scene_chara_0540_00.btlb" --common-face-pac "$source_root/common/common.pac" \
    --character-face-pac "$source_root/Nico/c09.pac" --stage-motion "$stage_motion" "$@" \
    > "$output-registration.log"
}

profile=qa/native-mv/inputs/fixtures/sifac-0540-prop-input.json
accessory="$source_root/Nico/accessory/acc_003"
phase=prop-registration
"$python" -B "$server/prepare_member_prop.py" prepare --profile "$profile" \
  --stock-prop "$private/stock/member-prop.unity3d" --stock-member "$private/body-audio/nico-model.unity3d" \
  --source-root "$source_root" --source "$accessory/acc_09_nico_003_mic.bmarc" \
  --dynamics "$accessory/dynamics_data_c09_nico_a003" --output-dir "$private/prop"
register_prop() {
  "$python" -B "$server/register_android_member_prop.py" --root "$1" --prepared "$private/prop" \
    --profile "$profile" --stock-prop-asset-id 1202803 --stock-member-key zd > "$1-prop-registration.log"
}
editor_status=0
if [[ "$standalone_only" != true ]]; then
  phase=registration
  register_fixture "$private/fixture" "$private/stage/stage.unity3d" "$private/stage/motion.json"
  register_prop "$private/fixture"
  jq -e '{camera:true,stageGeometry:{vertices,draws},stageShaft:{draws:.shaftMeshes,start:.shaftStart},
    stageCracker:{starts:.crackerCueSeconds}}' \
    "$private/stage-receipt.json" > "$private/witnesses.json"
  phase=playback
  "$python" -B "$local_app/replay_registered_mv_qa.py" verify --serial "$device" --apk "$apk" \
    --apk-sha256 "$apk_sha" --fixture "$private/fixture" --metrics "$metrics" \
    --witnesses "$private/witnesses.json" --full-playthrough || editor_status=$?
fi
standalone_status=0
if [[ $# == 5 ]]; then
  phase=standalone-registration
  docker stop elichika-original-mv-qa >/dev/null
  adb disconnect "$device" >/dev/null
  register_fixture "$private/standalone-fixture" "$private/standalone-stage/stage.unity3d" \
    "$private/standalone-stage/motion.json" \
    --standalone-transform-animator "$private/body-audio/body.unity3d" \
    --standalone-material-targets "$private/standalone-stage/material-targets.json" \
    --standalone-laser-skin-template "$private/body-audio/nico-model.unity3d"
  register_prop "$private/standalone-fixture"
  bash qa/native-mv/standalone/run_registered_standalone.sh \
    "$private/standalone-fixture" "$4" "$5" "$python" || standalone_status=$?
fi
if [[ "$editor_status" != 0 ]]; then
  exit "$editor_status"
fi
exit "$standalone_status"
