"""Build the two GL clients of the member-lighting device check (QA only, disposable x86-64 runner).

- release: the published 2026.12.08.2 APK, unchanged. Its libfovmod.so must equal the helper built here from
  the pinned base commit, so "release" is exactly the unfixed source of this branch.
- fixed: the same APK with only lib/arm64-v8a/libfovmod.so replaced by the helper built from this commit.
  This commit may differ from the base commit only in the three lighting files (git diff is checked).

Batch mode (song=batch): --repo is a checkout of the batch head H (fetch depth 60), --base-commit is a lineage
commit whose sifas_mv_export tree reproduces the release helper (e7351c18: same tree 9d7a189c as d3e76f0f, which
is not an ancestor of the lineage), and the allow-list is a set of path prefixes and files (--allow-prefix
sifas-client/ci/sifas_mv_export/android/ --allow-file sifas-client/ci/sifas_mv_export/source-lock-MV.json).
The base must be in the checkout and at most --max-depth commits below H, and H must contain --lineage-base.

The helper is built with the repository's own build_android_mv.compile_helper() (NDK 28.2.13676358, the
sifas-client-build.yml recipe). Signing, alignment and signer checks are done by the workflow step.
The output also pins, for each helper, two local functions the device watcher calls (code bytes included):
amv_game_get_status (read-only status copy) and amv_game_try_bind_loaded (the bind that "Export MP4" runs).
"""

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import zipfile

SDK_ROOT = "sifas-client/ci/sifas_mv_export"
SYMBOLS = ("amv_game_get_status", "amv_game_try_bind_loaded")
CHUNK = 1 << 20


def require(condition, message):
    if not condition:
        raise SystemExit(message)


def sha(path):
    with Path(path).open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def git(repo, *args):
    return subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout


def compile_tree(tree, sdk, work):
    """Run compile_helper() of the given checkout in a fresh interpreter (its module ROOT is that tree)."""
    code = ("import json, sys\nfrom pathlib import Path\nsys.path.insert(0, sys.argv[1])\n"
            "import build_android_mv as b\nb.verify_source_lock()\n"
            "helper, proof = b.compile_helper(Path(sys.argv[2]), Path(sys.argv[3]))\nb.verify_source_lock()\n"
            "print(json.dumps({'helper': str(helper), 'sha256': proof['sha256'], 'bytes': proof['bytes']}))\n")
    work.mkdir(mode=0o700)
    done = subprocess.run([sys.executable, "-B", "-c", code, str(tree / SDK_ROOT), str(sdk), str(work)],
                          check=True, capture_output=True, text=True)
    result = json.loads(done.stdout.strip().splitlines()[-1])
    require(sha(result["helper"]) == result["sha256"], "compile_helper reported a different helper digest")
    return result


def elf_symbols(path, names):
    """Local or global FUNC symbols from .symtab: value, size and the code bytes at the value."""
    data = Path(path).read_bytes()
    require(data[:4] == b"\x7fELF" and data[4] == 2 and data[5] == 1, "64-bit little-endian ELF expected")
    shoff, = struct.unpack_from("<Q", data, 0x28)
    shentsize, shnum, shstrndx = struct.unpack_from("<HHH", data, 0x3a)
    sections = [struct.unpack_from("<IIQQQQIIQQ", data, shoff + i * shentsize) for i in range(shnum)]
    symtab = [s for s in sections if s[1] == 2]
    require(len(symtab) == 1, "the helper has no single .symtab")
    _, _, _, _, offset, size, link, _, _, entsize = symtab[0]
    strtab = sections[link]
    found = {}
    for index in range(size // entsize):
        name_offset, info, _, shndx, value, symbol_size = struct.unpack_from("<IBBHQQ", data, offset + index * entsize)
        start = strtab[4] + name_offset
        name = data[start:data.index(b"\0", start)].decode("ascii", "replace")
        if name in names and info & 0xf == 2:
            require(name not in found, f"duplicate symbol {name}")
            section = sections[shndx]
            file_offset = value - section[3] + section[4]
            found[name] = {"offset": hex(value), "size": symbol_size,
                           "bytes": data[file_offset:file_offset + min(symbol_size, 16)].hex()}
    require(set(found) == set(names), f"helper symbols missing: {sorted(set(names) - set(found))}")
    return found


def swap_helper(source, destination, helper_name, helper):
    """Copy every member except the v1 signature files; replace only the helper's bytes."""
    replaced = 0
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(destination, "x", allowZip64=True) as after:
        after.comment = before.comment
        for row in before.infolist():
            upper = row.filename.upper()
            if upper == "META-INF/MANIFEST.MF" or re.fullmatch(r"META-INF/[^/]+\.(SF|RSA|DSA|EC)", upper):
                continue
            info = copy.copy(row)
            with after.open(info, "w") as output:
                if row.filename == helper_name:
                    replaced += 1
                    with Path(helper).open("rb") as incoming:
                        shutil.copyfileobj(incoming, output, CHUNK)
                else:
                    with before.open(row) as incoming:
                        shutil.copyfileobj(incoming, output, CHUNK)
    require(replaced == 1, "the APK does not hold exactly one helper member")
    with zipfile.ZipFile(source) as before, zipfile.ZipFile(destination) as after:
        old = [r for r in before.infolist() if not re.fullmatch(r"META-INF/(MANIFEST\.MF|[^/]+\.(SF|RSA|DSA|EC))",
                                                                 r.filename.upper())]
        new = after.infolist()
        require([r.filename for r in old] == [r.filename for r in new], "member order or names changed")
        changed = []
        for a, b in zip(old, new):
            require((a.compress_type, a.date_time, a.external_attr) == (b.compress_type, b.date_time, b.external_attr),
                    f"member attributes changed: {a.filename}")
            if a.CRC != b.CRC or a.file_size != b.file_size:
                changed.append(a.filename)
        require(changed == [helper_name], f"members other than the helper changed: {changed}")


def allowed(changed, files, prefixes):
    """Changed sifas-client paths outside the allow-list (exact files, or paths under a prefix ending in '/')."""
    require(all(prefix.endswith("/") for prefix in prefixes), "allow prefixes must end with '/'")
    return [path for path in changed if path not in files and not any(path.startswith(p) for p in prefixes)]


def check_base(repo, base, head, max_depth, lineage_base=None):
    """The base commit is in the (shallow) checkout, an ancestor of head and within max_depth commits."""
    require(re.fullmatch(r"[0-9a-f]{40}", base or "") is not None, "the base commit must be a full sha")
    present = subprocess.run(["git", "-C", str(repo), "cat-file", "-e", f"{base}^{{commit}}"],
                             capture_output=True).returncode == 0
    require(present, f"the base commit {base} is not in the checkout (fetch depth too small, or not on this lineage)")
    require(subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", base, head],
                           capture_output=True).returncode == 0, f"the base commit {base} is not an ancestor of {head}")
    depth = int(git(repo, "rev-list", "--count", f"{base}..{head}").strip())
    require(depth <= max_depth, f"the base commit is {depth} commits below {head} (limit {max_depth})")
    if lineage_base:
        require(subprocess.run(["git", "-C", str(repo), "merge-base", "--is-ancestor", lineage_base, head],
                               capture_output=True).returncode == 0,
                f"{head} does not contain the lineage base {lineage_base}")
    return depth


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", type=Path, required=True, help="Full checkout of this commit (with history).")
    parser.add_argument("--sdk", type=Path, required=True)
    parser.add_argument("--release-apk", type=Path, required=True)
    parser.add_argument("--scenarios", type=Path, required=True)
    parser.add_argument("--work", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--base-commit", help="batch: base commit instead of the scenarios' baseCommit")
    parser.add_argument("--allow-prefix", action="append", default=[], help="batch: allowed sifas-client prefix")
    parser.add_argument("--allow-file", action="append", default=[], help="batch: allowed sifas-client file")
    parser.add_argument("--max-depth", type=int, default=59, help="batch: base at most this many commits below head")
    parser.add_argument("--lineage-base", help="batch: head must contain this commit")
    parser.add_argument("--expect-head", help="batch: the checkout must be exactly this commit")
    args = parser.parse_args()
    pins = json.loads(args.scenarios.read_text(encoding="utf-8"))["client"]
    repo, work, out = args.repo.resolve(strict=True), args.work, args.out
    require(not work.exists() and not out.exists(), "fresh --work and --out are required")
    work.mkdir(mode=0o700)
    out.mkdir(mode=0o700)
    require(sha(args.release_apk) == pins["sha256"], "the release APK differs from its pin")
    head = git(repo, "rev-parse", "HEAD").strip()
    batch = bool(args.base_commit)
    require(batch == bool(args.allow_prefix or args.allow_file) == bool(args.expect_head),
            "batch mode needs --base-commit, an allow-list and --expect-head together")
    base = args.base_commit or pins["baseCommit"]
    if batch:
        require(head == args.expect_head, f"the checkout {head} is not the batch head {args.expect_head}")
        depth = check_base(repo, base, head, args.max_depth, args.lineage_base)
    else:
        git(repo, "merge-base", "--is-ancestor", base, head)
    changed = sorted(git(repo, "diff", "--name-only", base, head, "--", "sifas-client").split())
    if batch:
        outside = allowed(changed, set(args.allow_file), args.allow_prefix)
        require(not outside, f"sifas-client differs from the base commit outside the allow-list: {outside}")
    else:
        require(changed == sorted(pins["lightingFiles"]),
                f"sifas-client differs from the base commit in more than the lighting files: {changed}")

    base_tree = work / "base-tree"
    git(repo, "worktree", "add", "--detach", str(base_tree), base)
    try:
        base_build = compile_tree(base_tree, args.sdk, work / "base-build")
    finally:
        git(repo, "worktree", "remove", "--force", str(base_tree))
    fixed_build = compile_tree(repo, args.sdk, work / "fixed-build")
    with zipfile.ZipFile(args.release_apk) as apk:
        release_helper = hashlib.sha256(apk.read(pins["helper"])).hexdigest()
    require(release_helper == pins["helperSha256"], "the release APK's helper differs from its pin")
    require(base_build["sha256"] == release_helper,
            f"the base commit's helper {base_build['sha256']} is not the release helper {release_helper}")
    require(fixed_build["sha256"] != release_helper, "the lighting change did not change the helper")

    unaligned = out / "fixed-unaligned.apk"
    swap_helper(args.release_apk, unaligned, pins["helper"], fixed_build["helper"])
    shutil.copyfile(fixed_build["helper"], out / "libfovmod-fixed.so")
    shutil.copyfile(base_build["helper"], out / "libfovmod-base.so")
    receipt = {
        "schema": "elichika.member-lighting-clients/1",
        "commit": head, "baseCommit": base, "changedFiles": changed,
        "release": {"apk": pins["name"], "apkSha256": pins["sha256"], "helperSha256": release_helper,
                    "symbols": elf_symbols(base_build["helper"], SYMBOLS)},
        "fixed": {"helperSha256": fixed_build["sha256"], "helperBytes": fixed_build["bytes"],
                  "symbols": elf_symbols(fixed_build["helper"], SYMBOLS)},
        "baseHelperSha256": base_build["sha256"],
    }
    if batch:
        receipt["batch"] = {"allowPrefixes": args.allow_prefix, "allowFiles": args.allow_file, "baseDepth": depth,
                            "lineageBase": args.lineage_base}
    (out / "clients.json").write_text(json.dumps(receipt, indent=1) + "\n", encoding="utf-8")
    print(json.dumps(receipt, indent=1))


if __name__ == "__main__":
    os.umask(0o077)
    main()
