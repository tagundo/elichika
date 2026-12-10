#!/usr/bin/env python3
"""Compose an Elichika APK with locally supplied, pinned Unity inputs."""

import argparse
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import stat
import struct
import sys
from zipfile import ZipFile


HOST_SHA = "8908a27b1ffe18c366687863e2605243cc08fd2e69b404eb8fec7cf2c3cca617"
RUNTIME_SHA = "cbb589db6c0cad6680c7c1b86d4d423ffa12218a625be480bbcced5d832f0924"
IL2CPP_SHA = "8e27a43fb725dac65879d4e586f056f3d3a8ff02292a13efd321d23b28b767f1"
EDITOR_IL2CPP_SHA = "3027f4633fe1b853c79b1b96ca1068f0d99526b97d01a3f029ccbb79aacdfff2"
HOST_PACKAGE = "com.tagundo.elichika"
ACTIVITY = HOST_PACKAGE + ".mv.NativeMvActivity"
WORKER_ACTIVITY = HOST_PACKAGE + ".mv.OriginalMvWorkerActivity"
ANDROID = "http://schemas.android.com/apk/res/android"
NONE = 0xFFFFFFFF
NATIVE_PREFIX = "lib/arm64-v8a/"
FOV_HELPER = NATIVE_PREFIX + "libfovmod.so"
RUNTIME_ASSETS = ("assets/bin/Data/", "assets/Sound/", "assets/HapticEffects/")
RUNTIME_NETWORK_RESOURCES = {"okhttp3/internal/publicsuffix/publicsuffixes.gz"}
RUNTIME_LIBRARIES = frozenset({
    "libjackpot-core.so", "libcri_atom_haptix_android.so", "libmain.so", "libPenguin.so",
    "libklbvfs.so", "libil2cpp.so", "libKLab.NativeInput.Native.so", "libSmartBeatNdk.so",
    "libunity.so", "libTouchSenseSDK.so", "libsqlite3.so", "libcri_ware_unity.so",
    "libfovmod.so", "libNativeUtility.so",
})
DEX_NAME = re.compile(r"classes(?:[2-9]\d*|1\d+)?\.dex")
SIGNATURE = re.compile(r"META-INF/(?:MANIFEST\.MF|[^/]+\.(?:SF|RSA|DSA|EC))", re.I)


def check(condition, message):
    if not condition:
        raise ValueError(message)


def file_sha(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def configure_editor_scenes(library):
    check(hashlib.sha256(library).hexdigest() == IL2CPP_SHA, "Original MV launcher input differs")
    # GL 3.12.0 Launcher.Initialize.MoveNext has finished CommonInitialize and
    # set isInitialized. Skip only its call to MoveForward, which opens the
    # first game frontend scene. The adapter now owns the first transition.
    call = 0x2789214
    check(struct.unpack_from("<I", library, call - 16)[0] == 0x39002109 and
          struct.unpack_from("<3I", library, call) == (0x97fffaf8, 0x2a1f03e0, 0x14000010),
          "Original MV launcher transition no longer matches the reviewed call site")
    # The MV TransitionData method normally returns
    # GuardedFullScreenMusicInformation. Guard keeps the transition's input
    # guard and original asset loading without constructing the music panel.
    loading_type = 0x224034c
    check(struct.unpack_from("<2I", library, loading_type) == (0x32000fe0, 0xd65f03c0),
          "Original MV loading type no longer matches the reviewed method")
    output = bytearray(library)
    struct.pack_into("<I", output, call, 0xd503201f)
    struct.pack_into("<I", output, loading_type, 0x2a1f03e0)
    check(hashlib.sha256(output).hexdigest() == EDITOR_IL2CPP_SHA, "Original MV editor runtime differs from the verified build")
    return output


def unique_safe_files(archive):
    rows = {}
    for row in archive.infolist():
        name = row.filename
        path = PurePosixPath(name)
        check(name and not path.is_absolute() and "\\" not in name and
              all(part not in ("", ".", "..") for part in name.rstrip("/").split("/")) and
              not stat.S_ISLNK(row.external_attr >> 16) and not row.flag_bits & 1 and name not in rows,
              f"Unsupported APK member {name!r}")
        rows[name] = row
    return rows


def annotate_manifest(blob, metadata, isolated_editor=False, production=False):
    # Reuse the repo's tested binary XML chunks, string-pool and attribute reader.
    chunks = metadata.xml_chunks(blob)
    sections = [part[3] for part in chunks]
    pool_index, = [i for i, part in enumerate(chunks) if part[1] == 1]
    map_index, = [i for i, part in enumerate(chunks) if part[1] == 0x180]
    pool = metadata.StringPool.parse(sections[pool_index])
    resource_map = list(struct.unpack_from(f"<{(len(sections[map_index]) - 8) // 4}I", sections[map_index], 8))
    additions = []

    def string_index(value):
        if value in pool.values:
            return pool.values.index(value)
        if value not in additions:
            additions.append(value)
        return pool.count + additions.index(value)

    def android_attribute(resource_id, name, kind, value):
        if resource_id in resource_map:
            key = resource_map.index(resource_id)
            existing = pool.values[key] if key < pool.count else additions[key - pool.count]
            check(existing == name, f"Unexpected Android attribute {name}")
        else:
            key = string_index(name)
            if key >= len(resource_map):
                resource_map.extend([0] * (key + 1 - len(resource_map)))
            check(resource_map[key] == 0, f"Conflicting Android attribute {name}")
            resource_map[key] = resource_id
        raw = string_index(value) if kind == 3 else NONE
        data = raw if kind == 3 else value
        return struct.pack("<IIIHBBI", string_index(ANDROID), key, raw, 8, 0, kind, data)

    app_start, app_end, app_debuggable, stack = None, None, None, []
    for i, (_, kind, header, section) in enumerate(chunks):
        if kind not in (0x102, 0x103):
            continue
        check(header == 16, "Unexpected XML node header")
        namespace, key = struct.unpack_from("<II", section, 16)
        name = pool.values[key]
        if kind == 0x102:
            attrs = metadata._element_attributes(section, pool)
            if not stack:
                check(name == "manifest" and pool.values[attrs[(None, "package")][3]] == HOST_PACKAGE,
                      "Elichika base manifest is required")
            elif len(stack) == 1 and name == "application":
                check(app_start is None, "Unexpected app declaration")
                app_debuggable = attrs.get((ANDROID, "debuggable"))
                if app_debuggable is not None:
                    check(app_debuggable[2] == 0x12 and bool(app_debuggable[3]) != production,
                          "Host debuggability is incompatible with the requested APK mode")
                realm = attrs[(ANDROID, "extractNativeLibs")]
                check(realm[2] == 0x12 and realm[3] != 0, "Host must extract native libraries")
                app_start = i
            declared = attrs.get((ANDROID, "name"))
            if name == "activity" and declared is not None and declared[2] == 3:
                check(pool.values[declared[3]] not in {ACTIVITY, WORKER_ACTIVITY}, "Elichika MV Activity already exists")
            stack.append((namespace, key))
        else:
            check(stack and stack.pop() == (namespace, key), "Mismatched XML elements")
            if len(stack) == 1 and name == "application":
                app_end = i
    check(not stack and app_start is not None and app_end is not None, "Missing host application")

    # Allow shell startup only on the disposable application. Existing launcher,
    # components, namespaces and resource references all retain their original IDs.
    line = struct.unpack_from("<I", sections[app_start], 8)[0]
    node = string_index("activity")

    def activity_node(attrs):
        return (struct.pack("<HHIII", 0x102, 16, 36 + 20 * len(attrs), line, NONE)
                + struct.pack("<II6H", NONE, node, 20, 20, len(attrs), 0, 0, 0)
                + b"".join(attrs)
                + struct.pack("<HH5I", 0x103, 16, 24, line, NONE, NONE, node))

    nodes = b""
    if not production:
        nodes += activity_node([
            android_attribute(0x01010000, "theme", 1, 0x0103022E),  # Theme.Material.NoActionBar
            android_attribute(0x01010001, "label", 3, "Elichika Original MV"),
            android_attribute(0x01010003, "name", 3, ACTIVITY),
            android_attribute(0x01010010, "exported", 0x12, NONE),
            android_attribute(0x0101001F, "configChanges", 0x11, 0x4DA0),
        ])
    if isolated_editor:
        nodes += activity_node([
            android_attribute(0x01010000, "theme", 1, 0x01030010),  # Theme.Translucent.NoTitleBar
            android_attribute(0x01010003, "name", 3, WORKER_ACTIVITY),
            android_attribute(0x01010010, "exported", 0x12, 0),
            android_attribute(0x01010011, "process", 3, ":original_mv"),
            android_attribute(0x0101001F, "configChanges", 0x11, 0x4DA0),
        ])
    sections[app_end] = nodes + sections[app_end]
    if app_debuggable is None and not production:
        debuggable = android_attribute(0x0101000F, "debuggable", 0x12, NONE)
        app = bytearray(sections[app_start])
        start, stride, count = struct.unpack_from("<HHH", app, 24)
        check(start == 20 and stride == 20 and len(app) == 36 + stride * count and app[30:36] == bytes(6),
              "Unknown application attribute format")
        existing = [bytes(app[i:i + stride]) for i in range(36, len(app), stride)]
        existing.append(debuggable)
        existing.sort(key=lambda row: resource_map[struct.unpack_from("<I", row, 4)[0]])
        app[36:] = b"".join(existing)
        struct.pack_into("<I", app, 4, len(app))
        struct.pack_into("<H", app, 28, len(existing))
        sections[app_start] = bytes(app)
    sections[pool_index] = pool.append(additions)
    sections[map_index] = struct.pack(f"<HHI{len(resource_map)}I", 0x180, 8, 8 + 4 * len(resource_map), *resource_map)
    output = struct.pack("<HHI", 3, 8, 8 + sum(map(len, sections))) + b"".join(sections)
    metadata.xml_chunks(output)
    return output


def copy_entry(source, target, info, replacement=None):
    # Preserve stored assets that Unity accesses via file descriptor and offset.
    # zipalign recalculates offsets for the new container.
    from zipfile import ZipInfo
    row = ZipInfo(info.filename, info.date_time)
    row.compress_type = info.compress_type
    row.external_attr = info.external_attr
    row.create_system = info.create_system
    with target.open(row, "w") as out:
        if replacement is not None:
            out.write(replacement)
        else:
            with source.open(info) as inp:
                shutil.copyfileobj(inp, out, 1024 * 1024)


def read_runtime_helper(args):
    helper = None
    if args.runtime_helper is not None or args.runtime_helper_sha256:
        check(args.isolated_editor and args.runtime_helper is not None and
              re.fullmatch(r"[a-f0-9]{64}", args.runtime_helper_sha256 or ""),
              "Isolated Original runtime helper and its SHA-256 are required together")
        check(args.runtime_helper.is_file() and not args.runtime_helper.is_symlink() and
              args.runtime_helper.stat().st_size <= 2 * 1024 * 1024, "Invalid Original runtime helper input")
        helper = args.runtime_helper.read_bytes()
        check(len(helper) >= 64 and helper[:7] == b"\x7fELF\x02\x01\x01" and
              struct.unpack_from("<HH", helper, 16) == (3, 183) and
              hashlib.sha256(helper).hexdigest() == args.runtime_helper_sha256,
              "Original runtime helper is not the expected Android ARM64 ELF")
    return helper


def compose(args, metadata):
    check(re.fullmatch(r"[a-f0-9]{64}", args.host_sha256) and file_sha(args.host) == args.host_sha256,
          "The Elichika host APK does not match its expected SHA-256")
    check(file_sha(args.runtime) == RUNTIME_SHA, "Expected pinned GL 2026.11.27.1 runtime input")
    check(not args.output.exists(), "Output APK already exists")
    check(not args.direct_original_boot or args.isolated_editor, "Direct MV startup requires the isolated editor")
    check(not args.production or args.isolated_editor, "Production MV requires the isolated editor")
    host_dex = args.host_dex.read_bytes()
    runtime_dex = args.runtime_dex.read_bytes()
    for dex in (host_dex, runtime_dex):
        check(dex.startswith(b"dex\n") and len(dex) >= 112, "Expected a compiled DEX input")
    check(ACTIVITY.replace(".", "/").encode() in host_dex, "Elichika MV Activity is absent from host DEX")
    if args.isolated_editor:
        check(WORKER_ACTIVITY.replace(".", "/").encode() in host_dex, "Elichika MV worker is absent from host DEX")
    check(b"Lcom/unity3d/player/UnityPlayer;" in runtime_dex, "UnityPlayer is absent from runtime DEX")
    bridge = args.bridge.read_bytes()
    check(bridge[:7] == b"\x7fELF\x02\x01\x01" and struct.unpack_from("<H", bridge, 18)[0] == 183,
          "Expected an Android ARM64 bridge ELF")
    cxx = args.cxx_runtime.read_bytes() if args.cxx_runtime else None
    if cxx:
        check(cxx[:7] == b"\x7fELF\x02\x01\x01" and struct.unpack_from("<H", cxx, 18)[0] == 183,
              "Expected an Android ARM64 libc++ runtime")

    helper = read_runtime_helper(args)

    output_started = False
    try:
        with ZipFile(args.host) as host, ZipFile(args.runtime) as runtime:
            host_files, runtime_files = unique_safe_files(host), unique_safe_files(runtime)
            host_dex_names = {name for name in host_files if DEX_NAME.fullmatch(name)}
            next_dex = len(host_dex_names) + 1
            check(host_dex_names == {"classes.dex", *(f"classes{i}.dex" for i in range(2, next_dex))},
                  "Host DEX files must be consecutively numbered")
            runtime_names = {name for name in runtime_files if name.startswith(RUNTIME_ASSETS) and
                             not runtime_files[name].is_dir()} | {NATIVE_PREFIX + name for name in RUNTIME_LIBRARIES}
            runtime_names.update(RUNTIME_NETWORK_RESOURCES)
            check(runtime_names <= runtime_files.keys(), "Pinned source missing runtime components")
            check(not host_files.keys() & runtime_names, "Runtime component collides with Elichika content")
            check(NATIVE_PREFIX + "libelichika_mv_host.so" not in host_files and
                  (not cxx or NATIVE_PREFIX + "libc++_shared.so" not in host_files),
                  "The original MV adapter collides with a host library")
            for required in ("boot.config", "globalgamemanagers", "Managed/Metadata/global-metadata.dat"):
                check("assets/bin/Data/" + required in runtime_names, f"Required Unity asset is absent: {required}")
            manifest = annotate_manifest(host.read("AndroidManifest.xml"), metadata, args.isolated_editor, args.production)
            replacements = {}
            if args.repage_original:
                sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "page-compat"))
                from relayout import PAGE_PLANS, repage

                check(PAGE_PLANS.keys() <= RUNTIME_LIBRARIES, "Unexpected original runtime layout candidate")
                replacements = {NATIVE_PREFIX + name: repage(name, runtime.read(NATIVE_PREFIX + name))
                                for name in PAGE_PLANS}
            if helper is not None:
                check(FOV_HELPER not in replacements, "Original helper unexpectedly needs native layout changes")
                replacements[FOV_HELPER] = helper
            if args.direct_original_boot:
                name = NATIVE_PREFIX + "libil2cpp.so"
                check(name not in replacements, "Original MV launcher unexpectedly needs native layout changes")
                replacements[name] = configure_editor_scenes(runtime.read(name))
            with ZipFile(args.output, "x", allowZip64=False) as output:
                output_started = True
                for name, member in host_files.items():
                    if not member.is_dir() and name != "AndroidManifest.xml" and not SIGNATURE.fullmatch(name):
                        copy_entry(host, output, member)
                output.writestr("AndroidManifest.xml", manifest)
                output.writestr(f"classes{next_dex}.dex", host_dex)
                output.writestr(f"classes{next_dex + 1}.dex", runtime_dex)
                output.writestr(NATIVE_PREFIX + "libelichika_mv_host.so", bridge)
                if cxx:
                    output.writestr(NATIVE_PREFIX + "libc++_shared.so", cxx)
                for name in sorted(runtime_names):
                    copy_entry(runtime, output, runtime_files[name], replacements.get(name))
        print(f"Composed host, original MV bridge, Unity DEX and {len(runtime_names)} runtime members")
    except BaseException:
        if output_started:
            args.output.unlink()
        raise


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("host", "runtime", "host-dex", "runtime-dex", "bridge", "metadata-tools", "output"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--cxx-runtime", type=Path)
    parser.add_argument("--runtime-helper", type=Path, help="Verified Original MV camera helper ELF")
    parser.add_argument("--runtime-helper-sha256", help="Expected SHA-256 of the exact replacement helper")
    parser.add_argument("--repage-original", action="store_true", help="Test the pinned GL native-library layout candidate")
    parser.add_argument("--isolated-editor", action="store_true", help="Use a private preview process for editor QA")
    parser.add_argument("--production", action="store_true", help="Keep the nondebuggable host and install only the private worker")
    parser.add_argument("--direct-original-boot", action="store_true", help="Start the original services without the game frontend")
    parser.add_argument("--host-sha256", default=HOST_SHA,
                        help="Expected same-build host digest when composing a source-built Elichika APK")
    args = parser.parse_args()
    sys.path.insert(0, os.fspath(args.metadata_tools.resolve()))
    import client_metadata
    compose(args, client_metadata)


if __name__ == "__main__":
    main()
