#!/usr/bin/env bash
set -euo pipefail

: "${ANDROID_SDK_ROOT:?set Android SDK root}"
: "${JAVA_HOME:?set JDK home}"
: "${MV_NDK_SYSROOT:?set Android NDK sysroot}"
: "${MV_CLANG:?set clang++}"
[[ $# == 2 || $# == 3 ]] || { printf 'Usage: %s OUTPUT_DIR FOV_SHIM_SOURCE [BOOTSTRAP_SOURCE]\n' "$0" >&2; exit 2; }
dest=$(realpath -m "$1")
fov_shim=$(realpath "$2")
adapter=()
flags=()
if [[ $# == 3 ]]; then
    adapter=("$(realpath "$3")")
    flags=(-DELICHIKA_MV_LINK_ADAPTER -I../managed/runtime-adapter)
fi
observer=()
if [[ ${MV_EDITED_TIMELINE_OBSERVER:-false} == true ]]; then
    observer=(-DELICHIKA_NATIVE_MV_EDITED_REPLAY_OBSERVER)
fi
camera_proof=()
if [[ ${MV_CAMERA_CLIP_PROOF:-false} == true ]]; then
    camera_proof=(-DELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF)
fi
camera_preview=()
if [[ ${MV_LIVE_CAMERA_FOV:-false} == true ]]; then
    camera_preview=(-DELICHIKA_NATIVE_MV_LIVE_CAMERA_FOV)
fi
floor_proof=()
comparison_proof=()
if [[ ${MV_BEFORE_MOD_PROOF:-false} == true ]]; then
    comparison_proof=(-DELICHIKA_NATIVE_MV_BEFORE_MOD_PROOF)
fi
member_ribbon_proof=()
if [[ ${MV_MEMBER_RIBBON_PROOF:-false} == true ]]; then
    [[ ${MV_BEFORE_MOD_PROOF:-false} == true ]]
    member_ribbon_proof=(-DELICHIKA_NATIVE_MV_MEMBER_RIBBON_PROOF)
fi
private_profile=()
if [[ ${MV_PRIVATE_PROFILE:-false} == true ]]; then
    private_profile=(-DELICHIKA_NATIVE_MV_PRIVATE_PROFILE)
fi
if [[ ${MV_DIRECT_ORIGINAL_BOOT:-false} == true ]]; then
    [[ ${MV_PRIVATE_PROFILE:-false} == true ]] || { printf 'Direct MV startup requires the private preview profile\n' >&2; exit 2; }
    private_profile+=(-DELICHIKA_NATIVE_MV_DIRECT_BOOT)
fi
if [[ ${MV_FLOOR_RENDER_PROOF:-false} == true ]]; then
    floor_proof=(-DELICHIKA_NATIVE_MV_FLOOR_RENDER_PROOF)
fi
if [[ ${MV_FLOOR_PARTICLE_REPLAY:-false} == true ]]; then
    floor_proof+=(-DELICHIKA_NATIVE_MV_FLOOR_PARTICLE_REPLAY)
fi
if [[ ${MV_FLOOR_HIGH_QUALITY:-false} == true ]]; then
    floor_proof+=(-DELICHIKA_NATIVE_MV_FLOOR_HIGH_QUALITY)
fi
if [[ ${MV_PAUSED_RENDER_PROOF:-false} == true ]]; then
    floor_proof+=(-DELICHIKA_NATIVE_MV_PAUSED_RENDER_PROOF)
fi
preview_quality=()
if [[ ${MV_PREVIEW_QUALITY_OVERRIDE:-false} == true ]]; then
    preview_quality=(-DELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
fi
cd "$(dirname "$0")"
mkdir -p "$dest"
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
sdk="$ANDROID_SDK_ROOT/platforms/android-34/android.jar"
tools="$ANDROID_SDK_ROOT/build-tools/34.0.0"
mkdir -p "$work/stub" "$work/classes"

"$JAVA_HOME/bin/javac" --release 17 -classpath "$sdk" -d "$work/stub" \
    ../java/tests/com/unity3d/player/UnityPlayer.java
editor_sources=()
editor_classpath=""
dex_classpath=(--classpath "$work/stub")
if [[ -n "${MV_WEBKIT_JAR:-}" ]]; then
    : "${MV_ANDROIDX_ANNOTATION_JAR:?set AndroidX annotation-jvm jar}"
    : "${MV_KOTLIN_STDLIB_JAR:?set Kotlin stdlib jar}"
    editor_sources=(NativeMvPreviewServer.java OriginalMvEditorBridge.java OriginalMvEditorSession.java OriginalMvEditorTransport.java
                    OriginalMvWorkerActivity.java OriginalMvWorkerTransport.java OriginalMvWorkerMessages.java)
    editor_classpath=":$MV_WEBKIT_JAR:$MV_ANDROIDX_ANNOTATION_JAR:$MV_KOTLIN_STDLIB_JAR"
    dex_classpath+=(--classpath "$MV_WEBKIT_JAR" --classpath "$MV_ANDROIDX_ANNOTATION_JAR"
                    --classpath "$MV_KOTLIN_STDLIB_JAR")
fi
"$JAVA_HOME/bin/javac" --release 17 -Xlint:all,-classfile -Werror -classpath "$sdk:$work/stub$editor_classpath" -d "$work/classes" \
    NativeMvActivity.java StockMvFixtureCache.java OfflineBilling.java ../java/src/dev/elichika/native_mv/UnityMvHost.java "$fov_shim" "${editor_sources[@]}"
"$JAVA_HOME/bin/jar" -cf "$work/classes.jar" -C "$work/classes" .
JAVA_HOME="$JAVA_HOME" PATH="$JAVA_HOME/bin:$PATH" "$tools/d8" --min-api 29 --lib "$sdk" \
    "${dex_classpath[@]}" --output "$dest" "$work/classes.jar"

clang=("$MV_CLANG" --target=aarch64-linux-android29 --sysroot="$MV_NDK_SYSROOT" -std=c++17
    -isystem "$MV_NDK_SYSROOT/usr/include/c++/v1" -fPIC -O2 -mno-outline-atomics -Wall -Wextra -Werror)
"${clang[@]}" "${flags[@]}" "${camera_proof[@]}" "${private_profile[@]}" "${preview_quality[@]}" -c native_host.cc -o "$work/host.o"
target_libs="$MV_NDK_SYSROOT/usr/lib/aarch64-linux-android"
libraries="$target_libs/29"
link_extra=()
if [[ ${#adapter[@]} == 1 ]]; then
    "${clang[@]}" "${observer[@]}" "${camera_proof[@]}" "${floor_proof[@]}" "${private_profile[@]}" "${preview_quality[@]}" "${camera_preview[@]}" "${comparison_proof[@]}" "${member_ribbon_proof[@]}" -c "${adapter[0]}" -o "$work/adapter.o"
    unwind=${MV_NDK_LIBUNWIND:-$MV_NDK_SYSROOT/../lib/clang/18/lib/linux/aarch64/libunwind.a}
    link_extra=("$work/adapter.o" "$target_libs/libc++_shared.so" "$unwind")
    cp "$target_libs/libc++_shared.so" "$dest/"
fi
"$tools/lld" -flavor gnu -m aarch64linux -shared --eh-frame-hdr -z max-page-size=16384 -z noexecstack \
    --no-undefined -soname libelichika_mv_host.so -L"$libraries" "$libraries/crtbegin_so.o" \
    "$work/host.o" "${link_extra[@]}" -lc -ldl -llog -lm "$libraries/crtend_so.o" -o "$dest/libelichika_mv_host.so"
