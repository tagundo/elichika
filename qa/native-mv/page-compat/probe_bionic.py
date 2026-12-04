#!/usr/bin/env python3
"""Test exact Unity plug-ins with Android's linker on real 4K and 16K ARM kernels."""

import argparse
from collections import deque
import gzip
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import urllib.request
from zipfile import ZipFile


REPO = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(REPO / "tests"))
sys.path.insert(0, str(REPO / "android" / "ci"))
from android_16k_native import command, extract_filesystem, four_k_kernel
from audit_native import elf_layout
from relayout import PAGE_PLANS, relayout


KERNEL_16K = "9be489e37c3966878c3c34fc3a910d34fa3c3d7c1ae4f7262907c69291121935"
BUSYBOX_PATH = "pool/main/b/busybox/busybox-static_1.36.1-6ubuntu3_arm64.deb"
BUSYBOX_SHA = "1a8c03948f99dfbb90efd93d9214418b416ac0737ed4c90938ebbcd645f10682"
LIBRARIES = {
    "libKLab.NativeInput.Native.so": "NativeInputPollTouches",
    "libNativeUtility.so": "AbortApplication",
    "libPenguin.so": "_Penguin_Decrypt",
    "libSmartBeatNdk.so": "JNI_OnLoad",
    "libTouchSenseSDK.so": "touchsensesdk_getPlayerInfo",
    "libcri_ware_unity.so": "criAtomExPlayer_Prepare",
    "libjackpot-core.so": "_KJACore_AssetStateLogAvailable",
}
SONAME = re.compile(r"[A-Za-z0-9_.+@-]+\.so")

PROBE_C = r'''
#define _GNU_SOURCE
#include <dlfcn.h>
#include <link.h>
#include <stdio.h>
#include <string.h>
#include <unistd.h>

struct layout_check {
    const char *path;
    unsigned long page;
    int verified;
};

static int read_only_pages(unsigned long first, unsigned long end) {
    FILE *maps = fopen("/proc/self/maps", "r");
    if (!maps) return 0;
    char line[1024], permissions[5];
    while (first < end && fgets(line, sizeof(line), maps)) {
        unsigned long low, high;
        if (sscanf(line, "%lx-%lx %4s", &low, &high, permissions) != 3 || low > first || high <= first) continue;
        if (permissions[0] != 'r' || permissions[1] == 'w') break;
        first = high;
    }
    fclose(maps);
    return first >= end;
}

static int verify_layout(struct dl_phdr_info *info, size_t size, void *state) {
    (void)size;
    struct layout_check *check = state;
    if (strcmp(info->dlpi_name, check->path)) return 0;
    int relro = 0;
    for (ElfW(Half) i = 0; i < info->dlpi_phnum; i++) {
        const ElfW(Phdr) *segment = &info->dlpi_phdr[i];
        if (segment->p_type == PT_LOAD && (segment->p_flags & (PF_W | PF_X)) == (PF_W | PF_X)) return 1;
        if (segment->p_type != PT_GNU_RELRO) continue;
        unsigned long mask = check->page - 1;
        unsigned long start = info->dlpi_addr + segment->p_vaddr;
        unsigned long end = (start + segment->p_memsz + mask) & ~mask;
        if (!read_only_pages(start & ~mask, end)) return 1;
        relro = 1;
    }
    check->verified = relro;
    return 1;
}

int main(int argc, char **argv) {
    if (argc != 3) return 2;
    long page = sysconf(_SC_PAGESIZE);
    printf("PAGE=%ld\n", page);
    fflush(stdout);
    void *library = dlopen(argv[1], RTLD_NOW | RTLD_LOCAL);
    if (!library) {
        printf("DLOPEN_FAIL %s %s\n", argv[1], dlerror());
        return 3;
    }
    void *symbol = dlsym(library, argv[2]);
    Dl_info info;
    if (!symbol || !dladdr(symbol, &info) || strcmp(info.dli_fname, argv[1])) {
        printf("SYMBOL_FAIL %s %s\n", argv[1], argv[2]);
        return 4;
    }
    if (!strcmp(argv[2], "probe_page_size")) {
        if (((long (*)(void))symbol)() != page) return 5;
    } else {
        struct layout_check check = {argv[1], (unsigned long)page, 0};
        dl_iterate_phdr(verify_layout, &check);
        if (!check.verified) {
            printf("MAPPING_FAIL %s\n", argv[1]);
            return 7;
        }
        printf("RELRO_OK %s\n", argv[1]);
    }
    if (dlclose(library)) return 6;
    printf("DLOPEN_OK %s %s\n", argv[1], argv[2]);
    return 0;
}
'''


def digest(path):
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def dynamic_info(path):
    description = subprocess.check_output(["readelf", "-dW", path], text=True, env={**os.environ, "LC_ALL": "C"})
    dependencies = re.findall(r"\(NEEDED\)\s+Shared library: \[([^\]]+)\]", description)
    assert all(SONAME.fullmatch(name) for name in dependencies), (path, dependencies)
    soname = re.search(r"\(SONAME\)\s+Library soname: \[([^\]]+)\]", description)
    return dependencies, soname[1] if soname else None


def needed(path):
    dependencies, _ = dynamic_info(path)
    return dependencies


def validate_image(args, report):
    properties = (args.image / "source.properties").read_text()
    settings = dict(line.split("=", 1) for line in properties.splitlines() if "=" in line)
    assert settings["AndroidVersion.ApiLevel"] == "35" and settings["Pkg.Revision"] == "5"
    assert settings["SystemImage.Abi"] == "arm64-v8a" and "page_size_16kb" in properties
    (args.evidence / "system-image.properties").write_text(properties)
    kernel = (args.image / "kernel-ranchu").read_bytes()
    if kernel.startswith(b"\x1f\x8b"):
        kernel = gzip.decompress(kernel)
    assert kernel[56:60] == b"ARMd" and (struct.unpack_from("<Q", kernel, 24)[0] >> 1) & 3 == 2
    assert hashlib.sha256(kernel).hexdigest() == KERNEL_16K
    kernel_path = args.work / "kernel-16384"
    kernel_path.write_bytes(kernel)
    report["kernel_16k"] = {"sha256": KERNEL_16K, "page_size": 16384}
    return kernel_path


def stage_busybox(args, root):
    mirror = os.environ.get("ELICHIKA_UBUNTU_PORTS_BASE", "https://ports.ubuntu.com/ubuntu-ports")
    request = urllib.request.Request(f"{mirror.rstrip('/')}/{BUSYBOX_PATH}",
                                     headers={"User-Agent": "elichika-ci/1.0"})
    package = args.work / "busybox.deb"
    with urllib.request.urlopen(request, timeout=60) as source, package.open("wb") as target:
        shutil.copyfileobj(source, target)
    assert digest(package) == BUSYBOX_SHA, "Ubuntu ARM64 BusyBox archive digest differs"
    unpacked = args.work / "busybox"
    command(["dpkg-deb", "--extract", package, unpacked])
    binary, = (path for path in unpacked.rglob("busybox") if path.is_file())
    assert min(segment["alignment"] for segment in elf_layout(binary.read_bytes())) >= 16384
    (root / "bin").mkdir()
    shutil.copy2(binary, root / "bin/busybox")


def extract_apex(apex, args):
    name = apex.name.removesuffix(".capex").removesuffix(".apex")
    work = args.work / "apex" / name
    work.mkdir(parents=True)
    if apex.suffix == ".capex":
        with ZipFile(apex) as archive, archive.open("original_apex") as entry, (work / "original.apex").open("wb") as out:
            shutil.copyfileobj(entry, out)
        apex = work / "original.apex"
    image = work / "apex_payload.img"
    with ZipFile(apex) as archive, archive.open("apex_payload.img") as entry, image.open("wb") as out:
        shutil.copyfileobj(entry, out)
    extracted = work / "unpacked"
    extract_filesystem(image, extracted, args.evidence, name)
    return extracted


def android_libraries(args, root, inputs, report):
    system = args.work / "system"
    extract_filesystem(args.image / "system.img", system, args.evidence, "system")
    apices = sorted(path for path in system.rglob("*") if path.suffix in (".apex", ".capex") and path.is_file())
    runtime_candidates = list(system.glob("**/lib64/bionic/libc.so"))
    if runtime_candidates:
        runtime = system
    else:
        runtime_apex, = [path for path in apices if path.name.startswith("com.android.runtime.")]
        apices.remove(runtime_apex)
        runtime = extract_apex(runtime_apex, args)
    linker, = [path for path in runtime.rglob("linker64") if path.is_file() and not path.is_symlink()]
    libc, = [path for path in runtime.glob("**/lib64/bionic/libc.so") if not path.is_symlink()]
    assert all(segment["compatible"] for segment in elf_layout(linker.read_bytes()))
    actual_bin = root / "apex/com.android.runtime/bin"
    actual_bin.mkdir(parents=True)
    shutil.copy2(linker, actual_bin / "linker64")
    (actual_bin / "linker64").chmod(0o755)
    (root / "system/bin").mkdir(parents=True)
    (root / "system/bin/linker64").symlink_to("/apex/com.android.runtime/bin/linker64")
    (root / "system/lib64").mkdir()
    bionic = root / "apex/com.android.runtime/lib64/bionic"
    bionic.mkdir(parents=True)
    report["bionic_linker_sha256"] = digest(linker)
    # Bionic's running linker provides ld-android.so itself. The Android SDK
    # linker stub with that name is only for linking and must not be staged.
    linker_dependencies, linker_soname = dynamic_info(linker)
    assert linker_soname == "ld-android.so", "Unexpected official Bionic linker SONAME"
    report["platform_dependencies"] = {
        linker_soname: {"sha256": report["bionic_linker_sha256"], "image_path": str(linker.relative_to(args.work)),
                        "needed": linker_dependencies, "provided_by_linker": True},
    }

    paths = {}

    def index(directory):
        for path in sorted(directory.rglob("*.so")):
            if "lib64" in path.parts and path.is_file() and not path.is_symlink():
                paths.setdefault(path.name, path)

    index(runtime)
    if system != runtime:
        index(system)
    paths.update({path.name: path for path in libc.parent.glob("*.so") if path.is_file() and not path.is_symlink()})
    queue = deque(linker_dependencies)
    queue.extend(name for path in inputs for name in needed(path))
    installed = report["platform_dependencies"]
    while queue:
        name = queue.popleft()
        if name in installed:
            continue
        while name not in paths and apices:
            index(extract_apex(apices.pop(0), args))
        assert name in paths, f"Official system image lacks required Android dependency {name}"
        source = paths[name]
        load_segments = elf_layout(source.read_bytes())
        assert all(segment["compatible"] for segment in load_segments), f"Android image dependency has an incompatible ELF layout: {name}"
        destination = bionic if source.parent == libc.parent else root / "system/lib64"
        shutil.copyfile(source, destination / name)
        direct_dependencies = needed(source)
        installed[name] = {"sha256": digest(source), "image_path": str(source.relative_to(args.work)),
                           "needed": direct_dependencies}
        queue.extend(direct_dependencies)


def stage_probe(args, root, report):
    probe = root / "probe"
    probe.mkdir()
    compiler = args.ndk / "toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android29-clang"
    source = args.work / "page-probe.c"
    source.write_text(PROBE_C)
    command([compiler, "-Werror", "-Wall", "-Wextra", source, "-Wl,-z,max-page-size=16384", "-ldl", "-o", probe / "elfcheck"],
            args.evidence / "probe-build.log")
    control = args.work / "control.c"
    control.write_text("#include <unistd.h>\nlong probe_page_size(void) {return sysconf(_SC_PAGESIZE);}\n")
    for page in (4096, 16384):
        output = probe / f"control-{page}.so"
        command([compiler, control, "-shared", "-fPIC", f"-Wl,-z,max-page-size={page}", f"-Wl,-z,common-page-size={page}", "-o", output],
                args.evidence / f"control-{page}-build.log")
        assert min(segment["alignment"] for segment in elf_layout(output.read_bytes())) == page

    assert LIBRARIES.keys() == PAGE_PLANS.keys()
    report["plugins"] = {}
    for mode in ("original", "repaired"):
        (probe / mode).mkdir()
    for name, (expected, shift, relro_begin) in PAGE_PLANS.items():
        original = args.original / name
        repaired = args.repaired / name
        assert digest(original) == expected, f"Original SIFAS GL input differs for {name}"
        assert repaired.read_bytes() == relayout(original.read_bytes(), shift, relro_begin), f"Unexpected patched {name}"
        assert all(segment["compatible"] for segment in elf_layout(repaired.read_bytes())), name
        dependencies = needed(original)
        assert dependencies == needed(repaired), f"Relayout changed native dependencies for {name}"
        for mode, plugin in (("original", original), ("repaired", repaired)):
            shutil.copyfile(plugin, probe / mode / name)
        report["plugins"][name] = {"original_sha256": expected, "repaired_sha256": digest(repaired),
                                   "needed": dependencies, "verified_symbol": LIBRARIES[name]}
    return [probe / "elfcheck", *(args.original / name for name in LIBRARIES)]


def archive_guest(args, root):
    lines = ["#!/bin/busybox sh", "set -u", "/bin/busybox mount -t proc proc /proc || exit 81",
             "export LD_LIBRARY_PATH=/apex/com.android.runtime/lib64/bionic:/system/lib64",
             "page=$(/bin/busybox getconf PAGE_SIZE 2>/dev/null || true)",
             # BusyBox builds without getconf can use the probe's known 16K-compatible control.
             'if [ -z "$page" ]; then',
             "  page=$(/probe/elfcheck /probe/control-16384.so probe_page_size | /bin/busybox sed -n 's/^PAGE=//p')",
             "fi", 'echo "PAGE_SIZE=$page"', "echo BEGIN_ORIGINAL_MV_ELF_PROBE",
             'probe() { /probe/elfcheck "$1" "$2"; echo "PROBE_EXIT $1 $?"; }',
             "probe /probe/control-16384.so probe_page_size", "probe /probe/control-4096.so probe_page_size",
             'if [ "$page" = 4096 ]; then']
    lines.extend(f"  probe /probe/original/{name} {symbol}" for name, symbol in LIBRARIES.items())
    lines.append("fi")
    lines.extend(f"probe /probe/repaired/{name} {symbol}" for name, symbol in LIBRARIES.items())
    lines.extend(["echo END_ORIGINAL_MV_ELF_PROBE", "/bin/busybox poweroff -f"])
    init = root / "init"
    init.write_text("\n".join(lines) + "\n")
    init.chmod(0o755)
    (root / "proc").mkdir()
    (root / "dev").mkdir()
    archive = args.work / "guest.cpio.gz"
    with archive.open("wb") as target:
        subprocess.run(["bash", "-o", "pipefail", "-c", "find . -print0 | cpio --null -o --format=newc --owner=0:0 | gzip -1"],
                       stdout=target, cwd=root, check=True, timeout=120)
    return archive


def verify_guest(args, page, kernel, archive):
    log = args.evidence / f"guest-{page}.log"
    command([args.qemu, "-machine", "virt", "-accel", "tcg", "-cpu", "max", "-m", "4096", "-smp", "2",
             "-nographic", "-no-reboot", "-kernel", kernel, "-initrd", archive,
             "-append", "console=ttyAMA0 rdinit=/init nokaslr selinux=0"], log, timeout=900)
    output = log.read_text(errors="replace")
    assert f"PAGE_SIZE={page}" in output and f"PAGE={page}" in output, f"Wrong guest page size in {log}"
    assert "BEGIN_ORIGINAL_MV_ELF_PROBE" in output and "END_ORIGINAL_MV_ELF_PROBE" in output, log
    assert "PROBE_EXIT /probe/control-16384.so 0" in output, log
    expected_control = 0 if page == 4096 else 3
    assert f"PROBE_EXIT /probe/control-4096.so {expected_control}" in output, f"Incorrect negative control in {log}"
    modes = ("original", "repaired") if page == 4096 else ("repaired",)
    for mode in modes:
        for name, symbol in LIBRARIES.items():
            plugin = f"/probe/{mode}/{name}"
            assert f"DLOPEN_OK {plugin} {symbol}" in output and f"PROBE_EXIT {plugin} 0" in output, (plugin, log)
            assert f"RELRO_OK {plugin}" in output, (plugin, log)
    return {"page_size": page, "positive_control": True,
            "4k_control_loaded": page == 4096, "validated_modes": list(modes), "log_sha256": digest(log)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("original", "repaired", "image", "ndk", "work", "evidence"):
        parser.add_argument("--" + name, type=Path, required=True)
    parser.add_argument("--qemu", default="qemu-system-aarch64")
    args = parser.parse_args()
    args.work.mkdir(parents=True, exist_ok=True)
    args.evidence.mkdir(parents=True, exist_ok=True)
    report = {"scope": "Android linker, ELF constructors, live RELRO, symbol resolution and dlclose; no ART/JNI or full Unity runtime",
              "status": "FAIL", "busybox_deb_sha256": BUSYBOX_SHA, "guests": {}}
    try:
        root = args.work / "root"
        root.mkdir()
        kernel_16k = validate_image(args, report)
        kernel_4k = four_k_kernel(args, report)
        inputs = stage_probe(args, root, report)
        stage_busybox(args, root)
        android_libraries(args, root, inputs, report)
        archive = archive_guest(args, root)
        for page, kernel in ((4096, kernel_4k), (16384, kernel_16k)):
            report["guests"][str(page)] = verify_guest(args, page, kernel, archive)
        report["status"] = "PASS"
    except Exception as error:
        report["error"] = f"{type(error).__name__}: {error}"
        raise
    finally:
        (args.evidence / "bionic-loader.json").write_text(json.dumps(report, indent=2) + "\n")
    print("Stock ARM64 plug-ins loaded on 4KB Bionic; relaid plug-ins loaded on 4KB and 16KB Bionic.")


if __name__ == "__main__":
    main()
