#!/bin/sh
# Run the macOS checks of .github/workflows/macos.yml on an app archive that was built on Linux.
#
#   sh macos/build/linux/check_on_mac.sh Elichika-VERSION-AppleSilicon-linux-cross-build.app.zip NEW_FOLDER
#
# Apple Silicon, a checkout of the app's commit with its submodules and python3 (3.12) are needed, and Xcode for the
# Swift unit tests. Results go to NEW_FOLDER/evidence. The last line names what could not run.
set -eu
[ "$(uname -s)" = Darwin ] && [ "$(uname -m)" = arm64 ] || { echo "Run this on an Apple Silicon Mac." >&2; exit 1; }
[ $# = 2 ] || { sed -n 2,7p "$0" >&2; exit 1; }
archive=$(cd "$(dirname "$1")" && pwd)/$(basename "$1")
repo=$(cd "$(dirname "$0")/../../.." && pwd)
mkdir "$2" "$2/evidence"
work=$(cd "$2" && pwd)
export PYTHONDONTWRITEBYTECODE=1
cd "$repo"
python3 -m unittest discover -s macos/ci -p 'test_*.py'
python3 -m unittest discover -s tests -p test_sukusta_paths.py
python3 -m unittest discover -s tests -p 'test_macos_runtime*.py'
missing=
if xcrun --find xctest >/dev/null 2>&1; then
  swift test --package-path macos --scratch-path "$work/swift-tests"
else
  missing="the Swift unit tests, which need Xcode"
fi
/usr/bin/ditto -x -k "$archive" "$work"
app=$work/Elichika.app
python3 macos/ci/audit_bundle.py --app "$app" --arch arm64 --report "$work/evidence/bundle-before-launch.json"
python3 macos/ci/verify_runtime.py --app "$app" --network --report "$work/evidence/private-runtime.json"
# With the app's own Python nothing may be skipped, and the texture tests must have run.
python3 - "$app/Contents/Resources" "$work/evidence/bundled-runtime-tests.txt" <<'PY'
import pathlib, subprocess, sys
sys.path.insert(0, 'macos/ci')
from verify_runtime import private_environment
resources, log = map(pathlib.Path, sys.argv[1:])
result = subprocess.run([str(resources / 'runtime/arm64/python/bin/python3'), '-I', '-B', '-m', 'unittest', 'discover',
                         '-s', 'tests', '-p', 'test_macos_runtime*.py', '-v'],
                        env=private_environment(resources), text=True, capture_output=True)
# What the tests print goes to stdout; mixed in, it would break the result lines.
log.write_text(result.stdout + result.stderr)
lines = result.stderr.splitlines()
print(*lines[-3:], sep='\n')
if result.returncode or any('skipped=' in line or '... skipped ' in line for line in lines):
    sys.exit(f'The runtime tests must pass without a skipped one: {log}')
for name in ('test_large_png_and_layer_project_roundtrip_preserves_every_pixel',
             'test_large_texture_state_exports_packages_and_restores_exact_pixels',
             'test_texture_envelopes_remain_bounded_and_same_origin_authenticated'):
    if lines.count(f'{name} (test_macos_runtime_texture_io.MacTextureIOTests.{name}) ... ok') != 1:
        sys.exit(f'This texture test did not run: {name}')
PY
python3 macos/ci/verify_workbench.py --repo . --app "$app" --report "$work/evidence/workbench-tests.json"
ELICHIKA_NATIVE_PCM_GAME_QA=1 python3 macos/ci/diagnose_app_smoke.py --repo . --app "$app" \
  --evidence "$work/evidence" --relocation "$work/이동한 Elichika 앱/Elichika.app"
python3 macos/ci/audit_bundle.py --app "$work/이동한 Elichika 앱/Elichika.app" --arch arm64 \
  --report "$work/evidence/bundle-after-relaunch.json"
echo "Evidence: $work/evidence"
[ -z "$missing" ] && echo "All macOS checks passed." || echo "Passed, but NOT run: $missing."
