#!/usr/bin/env bash
# Disposable Linux ARM64 runner only. No remote ADB and no uploaded files.
set -euo pipefail
test "$(uname -m)" = aarch64
work=$(mktemp -d /tmp/frame-probe.XXXXXXXX)
image=redroid/redroid@sha256:0a611199ba2e0b5d60af39b3327a517f6407231f4352114ed3bd3cbfe2be69aa
port=127.0.0.1:5555
pkg=org.example.frameprobe
device() { adb -s "$port" "$@"; }
cleanup() {
  if [ "$?" -ne 0 ]; then
    timeout 5 adb -s "$port" logcat -d -t 300 FrameProbe:E '*:S' 2>/dev/null | tail -20 || true
  fi
  if mountpoint -q "$work/view"; then sudo umount "$work/view" || return; fi
  adb disconnect "$port" >/dev/null || true
  docker rm -f frame-probe >/dev/null || true
  sudo rm -rf --one-file-system "$work"
}
trap cleanup EXIT
chmod 755 "$work"
mkdir "$work/view" "$work/data"
cp qa/{check,frame_host}.py "$work/"
chmod 644 "$work/"*.py
if ! sudo modprobe binder_linux devices=binder,hwbinder,vndbinder; then
  sudo apt-get install -y "linux-modules-extra-$(uname -r)"
  sudo modprobe binder_linux devices=binder,hwbinder,vndbinder
fi
docker pull --platform linux/arm64 "$image"
docker run --detach --privileged --name frame-probe --publish "$port:5555" \
  --volume "$work/data:/data" "$image" androidboot.use_memfd=true androidboot.redroid_gpu_mode=guest \
  androidboot.redroid_width=1280 androidboot.redroid_height=720 androidboot.redroid_fps=15 ro.secure=0
ready=0
for attempt in $(seq 1 120); do
  adb connect "$port" >/dev/null || true
  if [ "$(device shell getprop sys.boot_completed 2>/dev/null | tr -d '\r')" = 1 ]; then ready=1; break; fi
  sleep 2
done
test "$ready" = 1
test "$(device shell getprop ro.product.cpu.abi | tr -d '\r')" = arm64-v8a
echo "ARM64 Android SDK $(device shell getprop ro.build.version.sdk | tr -d '\r')"
sleep 5
device install --no-streaming "$1"
for mode in 1 2; do
  device shell am start -S -W --user 0 -n "$pkg/.MainActivity" --ei mode "$mode"
  found=
  for attempt in $(seq 1 80); do
    for parent in data user/0; do
      candidate="$work/data/$parent/$pkg/files/case$mode"
      if sudo test -f "$candidate/.sifac-local-qa/config"; then
        found=$(sudo realpath -e "$candidate")
        break 2
      fi
    done
    sleep 0.15
  done
  [[ "$found" == "$work/data/data/$pkg/files/case$mode" || "$found" == "$work/data/user/0/$pkg/files/case$mode" ]]
  owner=$(sudo stat -c %u "$found")
  group=$(sudo stat -c %g "$found")
  test "$owner" -ge 10000
  sudo mount --bind "$found" "$work/view"
  # Only the synthetic app's private case directory is visible through the bind mount.
  (cd "$work" && sudo setpriv --reuid="$owner" --regid="$group" --clear-groups \
    env -i PATH=/usr/bin:/bin HOME=/tmp OPENBLAS_NUM_THREADS=1 \
    /usr/bin/python3 -B check.py view "$mode" android) | tee "$work/metrics-$mode"
  sudo umount "$work/view"
  cat "$work/metrics-$mode" >> "$GITHUB_STEP_SUMMARY"
  echo >> "$GITHUB_STEP_SUMMARY"
done
