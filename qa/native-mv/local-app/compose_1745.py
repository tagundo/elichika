"""Package the original 3D editor for a local unsigned Elichika build.

Inputs are supplied locally. Use only the production editor components of the
verified 17.45 APK. Never import its server, test provider, settings or UI.
"""
import argparse
import hashlib
import io
from pathlib import Path
import struct
import subprocess
import sys
import tempfile
from zipfile import ZipFile

import compose as mv

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "metadata"))
import client_metadata

DONOR = "67516cabdf09b01eb5845968df42eba2bed5d6795554021f866b75a3710f64a6"
MANIFEST = "AndroidManifest.xml"
DEX = {"classes2.dex", "classes3.dex"}
WORKER = b"Lcom/tagundo/elichika/mv/OriginalMvWorkerActivity;"
EDITOR = b"Lcom/tagundo/elichika/mv/OriginalMvEditorBridge;"


def classes(dex):
    def word(offset):
        return struct.unpack_from("<I", dex, offset)[0]

    mv.check(dex.startswith(b"dex\n") and len(dex) == word(32), "Invalid DEX")
    result = set()
    for i in range(word(96)):
        index = word(word(100) + i * 32)
        item = word(word(60) + 4 * word(word(68) + index * 4))
        while dex[item] >= 128:
            item += 1
        result.add(dex[item+1:dex.index(b"\0", item+1)])
    mv.check(len(result) == word(96), "Duplicate class")
    return result


def editor_members(donor):
    names = set(mv.unique_safe_files(donor))
    extra = {k for k in names if k.startswith(mv.RUNTIME_ASSETS) and not k.endswith("/")}
    extra.update(mv.RUNTIME_NETWORK_RESOURCES, DEX)
    extra.update(mv.NATIVE_PREFIX + n for n in mv.RUNTIME_LIBRARIES | {"libelichika_mv_host.so"})
    mv.check(extra <= names, "Original MV runtime incomplete")
    for name in ("boot.config", "globalgamemanagers", "Managed/Metadata/global-metadata.dat"):
        mv.check("assets/bin/Data/" + name in extra, "Missing Unity data")
    mv.check(hashlib.sha256(donor.read(mv.NATIVE_PREFIX + "libil2cpp.so")).hexdigest()
             == mv.EDITOR_IL2CPP_SHA, "Unexpected original engine")
    return extra


def check_default(apk):
    names = set(mv.unique_safe_files(apk))
    mv.check({n for n in names if mv.DEX_NAME.fullmatch(n)} == DEX | {"classes.dex"}, "Unexpected DEX set")
    required = {mv.NATIVE_PREFIX + lib for lib in mv.RUNTIME_LIBRARIES | {"libelichika_mv_host.so"}}
    mv.check(required <= names, "Missing Unity or editor native libraries")
    with ZipFile(io.BytesIO(apk.read("assets/chaquopy/app.imy"))) as web:
        script = web.read("webtools/web/static/mv-studio-native.js")
        mv.check(all(tag in script for tag in (b"chooseDefaultRenderer();", b'preferredRenderer === "original"',
                                                b"selectOriginalRenderer();", b"rendererChoiceKey()")),
                 "Missing automatic original renderer selection")
    host, editor, unity = (apk.read(n) for n in ("classes.dex", "classes2.dex", "classes3.dex"))
    a, b, c = map(classes, (host, editor, unity))
    mv.check(not (a & b or b & c or a & c), "Duplicate host, editor or Unity classes")
    mv.check(b"com.tagundo.elichika.mv.OriginalMvEditorBridge" in host and
             b"Landroidx/webkit/WebViewCompat;" in a, "Missing WebView host")
    mv.check({EDITOR, WORKER, b"Lcom/tagundo/elichika/mv/SifacPanels;"} <= b and
             b"Lcom/unity3d/player/UnityPlayer;" in c, "Incomplete original editor")
    for tag in (b"preferredRenderer", b"original", b"ElichikaOriginalMvNative",
                b"viewportComposited", b"sifac-runtime", b":original_mv"):
        mv.check(tag in editor, "Missing original editor feature " + tag.decode())
    mv.check(not any(n.startswith(b"Lcom/tagundo/elichika/proof/") for n in a | b | c),
             "Unexpected diagnostic component")
    mv.check(not any(n.lower().endswith(("sifac-charts.zip", "/charts.json")) for n in names),
             "User charts must stay outside the app")
    return len(b), len(c)


def same(left, right, names):
    for name in names:
        with left.open(name) as source, right.open(name) as actual:
            mv.check(hashlib.file_digest(source, "sha256").digest() ==
                     hashlib.file_digest(actual, "sha256").digest(), "Mismatch " + name)


def build(host, donor, output, align, scratch):
    mv.check(mv.file_sha(donor) == DONOR, "Use the pinned 17.45 editor APK")
    mv.check(not output.exists() and not output.is_symlink(), "Choose a new output")
    with ZipFile(host) as app, ZipFile(donor) as source:
        original = set(mv.unique_safe_files(app))
        extra = editor_members(source)
        mv.check(not original & extra and not any(mv.SIGNATURE.fullmatch(n) for n in original),
                 "Expected a fresh unsigned Gradle host")
        bank = {n for n in source.namelist() if n.startswith(("assets/sifac-runtime/", "assets/sifac-patches/"))}
        mv.check(len(bank) == 257 and bank <= original, "SIFAC editor input mismatch")
        same(source, app, bank)
        annotated = mv.annotate_manifest(app.read(MANIFEST), client_metadata, isolated_editor=True, production=True)
        with tempfile.TemporaryDirectory(dir=scratch) as tmp:
            raw = Path(tmp) / "manager.apk"
            with ZipFile(raw, "w") as package:
                for n in app.namelist():
                    mv.copy_entry(app, package, app.getinfo(n), annotated if n == MANIFEST else None)
                for n in sorted(extra):
                    mv.copy_entry(source, package, source.getinfo(n))
            with tempfile.TemporaryDirectory(dir=output.parent) as staging:
                final = Path(staging) / "result.apk"
                subprocess.run([align, "-p", "4", raw, final], check=True)
                subprocess.run([align, "-c", "-p", "4", final], check=True)
                with ZipFile(final) as apk:
                    mv.check(set(apk.namelist()) == original | extra and apk.read(MANIFEST) == annotated,
                             "Unexpected APK content")
                    editor, unity = check_default(apk)
                    same(app, apk, original - {MANIFEST})
                    same(source, apk, extra)
                final.rename(output)
                print("Verified default editor", editor, "Unity", unity, "runtime members", len(extra),
                      "SIFAC inputs", len(bank), "APK", mv.file_sha(output))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for key in ("host", "donor", "output", "zipalign", "scratch"):
        parser.add_argument("--" + key, type=Path, required=True)
    args = parser.parse_args()
    build(args.host, args.donor, args.output, args.zipalign, args.scratch)
