#!/bin/bash
set -euo pipefail

if [[ $(uname -s) != Darwin || $(uname -m) != arm64 || $(sysctl -n hw.optional.arm64) != 1 ]]; then
    printf '%s\n' 'MAC_HOST {"check":"platform","status":"requires_arm64_darwin"}'
    exit 2
fi

version=$(sw_vers -productVersion)
if [[ ! "$version" =~ ^[0-9]+([.][0-9]+){1,2}$ ]]; then
    printf '%s\n' 'MAC_HOST {"check":"platform","status":"unexpected_platform_metadata"}'
    exit 2
fi
if /usr/bin/pgrep -x WindowServer >/dev/null; then window_server=true; else window_server=false; fi
printf 'MAC_HOST {"check":"platform","arch":"arm64","macos":"%s","windowserver":%s}\n' "$version" "$window_server"

source_dir=$(cd -- "$(dirname -- "$0")" && pwd -P)
work=$(mktemp -d "$(/usr/bin/getconf DARWIN_USER_TEMP_DIR)mac-host-meta.XXXXXXXX")
child=''
cleanup() {
    if [[ -n "$child" ]]; then kill "$child" 2>/dev/null || true; fi
    rm -rf -- "$work"
}
trap cleanup EXIT

swiftc=$(xcrun -f swiftc 2>/dev/null) || {
    printf '%s\n' 'MAC_HOST {"check":"swift","status":"unavailable"}'
    exit 2
}
sdk_path=$(xcrun --sdk macosx --show-sdk-path 2>/dev/null) || {
    printf '%s\n' 'MAC_HOST {"check":"swift","status":"sdk_unavailable"}'
    exit 2
}
compile_start=$SECONDS
compile_status=0
/usr/bin/perl -e 'alarm shift; exec @ARGV' 40 "$swiftc" -sdk "$sdk_path" -swift-version 5 -target arm64-apple-macosx15.0 \
    "$source_dir/MacHost.swift" \
    -framework AppKit -framework ApplicationServices -framework Metal -o "$work/mac-host-probe" >"$work/compile.log" 2>&1 || compile_status=$?
if ((compile_status)); then
    compile_elapsed=$((SECONDS-compile_start))
    sdk_version=$(xcrun --sdk macosx --show-sdk-version 2>/dev/null) || sdk_version=unknown
    swift_version=$(/usr/bin/perl -e 'alarm shift; exec @ARGV' 5 "$swiftc" --version 2>/dev/null |
        sed -nE '1s/^(Apple )?Swift version ([0-9.]+).*/\2/p') || swift_version=unknown
    if ! python3 -B "$source_dir/compile-report.py" "$compile_status" "$compile_elapsed" \
          "$sdk_version" "$swift_version" "$source_dir" "$work" 2>/dev/null; then
        printf 'MAC_HOST {"check":"swift","status":"compile_failed","exit_code":%s}\n' "$compile_status"
    fi
    exit 2
fi

graphics=0
/usr/bin/perl -e 'alarm shift; exec @ARGV' 15 "$work/mac-host-probe" >"$work/graphics.log" 2>&1 || graphics=$?
if ! grep '^MAC_HOST {' "$work/graphics.log"; then
    printf '%s\n' 'MAC_HOST {"check":"graphics","status":"no_probe_result"}'
fi

lldb=$(xcrun -f lldb 2>/dev/null) || {
    printf '%s\n' 'MAC_HOST {"check":"debugger","status":"unavailable"}'
    exit 2
}
"$work/mac-host-probe" --attach-target >"$work/child.log" 2>&1 &
child=$!
for ((attempt=0; attempt<40; attempt++)); do
    if grep -qxF 'MAC_HOST_ATTACH_TARGET_READY' "$work/child.log"; then break; fi
    if ! kill -0 "$child" 2>/dev/null; then break; fi
    sleep 0.1
done
if ! grep -qxF 'MAC_HOST_ATTACH_TARGET_READY' "$work/child.log"; then
    printf '%s\n' 'MAC_HOST {"check":"debugger","status":"owned_child_start_failed"}'
    exit 2
fi

# Read the owned executable's mapped Mach-O header. Emit only an allowlisted result.
probe="script import lldb; t = lldb.debugger.GetSelectedTarget(); p = t.GetProcess(); m = t.FindModule(t.GetExecutable()); s = m.FindSection('__TEXT'); e = lldb.SBError(); h = p.ReadMemory(s.GetLoadAddress(t), 4, e); assert p.GetProcessID() == $child and m.IsValid() and s.IsValid() and e.Success() and h == bytes.fromhex('cffaedfe'); print('MAC_HOST_LLDB_ATTACH_READ_OK', flush=True)"
if /usr/bin/perl -e 'alarm shift; exec @ARGV' 12 "$lldb" --no-lldbinit --batch -p "$child" \
       -o "$probe" -o 'process detach' -o 'quit' >"$work/lldb.log" 2>&1 &&
       grep -qxF 'MAC_HOST_LLDB_ATTACH_READ_OK' "$work/lldb.log" &&
       kill -0 "$child" 2>/dev/null; then
    before=$(grep -xcF 'MAC_HOST_ATTACH_TARGET_PROGRESS' "$work/child.log" || true)
    resumed=false
    for ((attempt=0; attempt<16; attempt++)); do
        after=$(grep -xcF 'MAC_HOST_ATTACH_TARGET_PROGRESS' "$work/child.log" || true)
        if ((after > before)); then resumed=true; break; fi
        sleep 0.1
    done
    if [[ "$resumed" != true ]]; then
        printf '%s\n' 'MAC_HOST {"check":"debugger","status":"target_resume_unverified"}'
        exit 2
    fi
    printf '%s\n' 'MAC_HOST {"check":"debugger","status":"attached_read_detached","mach_magic_verified":true}'
else
    if grep -Eiq 'not allowed to attach|operation not permitted|attach failed|task_for_pid|permission denied' "$work/lldb.log"; then
        printf '%s\n' 'MAC_HOST {"check":"debugger","status":"attach_failed_or_denied"}'
    else
        printf '%s\n' 'MAC_HOST {"check":"debugger","status":"attach_read_or_detach_unverified"}'
    fi
    exit 2
fi

exit "$graphics"
