#!/usr/bin/env python3
"""Prepare the private SIFAC inputs of an iOS or Mac build. Run it before the native code is compiled.

    prepare_sifac.py --client 351b4fa6….sifasmv
    prepare_sifac.py --client 351b4fa6….sifasmv --output DIR [--server elichika-17.39.apk]
    SIFAS_CLIENT_TOKEN=... prepare_sifac.py --output DIR

The renderer uses the pinned GL contact pair from --gl-contact DIR,
SIFAC_GL_CONTACT_DIR, the sibling GL/android directory or a previous GL build,
in that order. Without a pair it warns and uses the D88 contacts. This leaves the pinned runtime and Metal
shader source unchanged. Neither the archive nor those two files belong in git.

The first form writes the renderer tables into the checkout (sifac/render/data,
ignored by git). That is all the standalone client needs. --output also writes the
files both Elichika apps carry; their builds take the folder as --sifac DIR:

    sifac-runtime.zip  D88's sifac-inputs.zip and sf59-ios.unity, the Metal version of
                       its 66 stage surface shaders (needs UnityPy and lz4)
    sifac-stages.zip   the pictures of the 30 stages, which the client shows as well
    sifac-kit.zip      with --server: what the SIFAC installer needs from Elichika 17.39 or 17.45
                       (needs the app's Python, 3.13)

Without --client the D88 archive is read from its private repository, which needs a
token that may read it. Nothing written here belongs into git.
"""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile

ROOT = Path(__file__).resolve().parents[1]
LOCK = Path(__file__).with_name('sifac-inputs.lock.json')
TABLES = ROOT / 'sifas-client/ci/sifas_mv_export/sifac/render/build_data.py'
DATA = TABLES.parent / 'data'
RUNTIME, KIT, PICTURES = 'sifac-runtime.zip', 'sifac-kit.zip', 'sifac-stages.zip'


def need(condition, message):
    if not condition:
        raise ValueError(message)


def check(path, pin):
    with Path(path).open('rb') as stream:
        digest = hashlib.file_digest(stream, 'sha256').hexdigest()
    need((Path(path).stat().st_size, digest) == (pin['bytes'], pin['sha256']), f"{path} is not the pinned {pin['name']}")


def download(target, pin, token):
    need(token, 'Give the D88 client archive (--client) or a SIFAS_CLIENT_TOKEN that may read its repository')
    need('\r' not in token and '\n' not in token, 'Invalid API token')
    with target.open('xb') as output:
        for blob in pin['part_blobs']:
            request = urllib.request.Request(f"https://api.github.com/repos/{pin['repository']}/git/blobs/{blob}",
                                             headers={'Accept': 'application/vnd.github.raw+json',
                                                      'X-GitHub-Api-Version': '2022-11-28',
                                                      'User-Agent': 'elichika-immutable-inputs'})
            request.add_unredirected_header('Authorization', 'Bearer ' + token)
            with urllib.request.urlopen(request, timeout=90) as part:
                shutil.copyfileobj(part, output, 1 << 20)


def combine(inputs, bank, output, lock):
    """D88's files, the shader bank and an index that pins both."""
    with zipfile.ZipFile(inputs) as source, zipfile.ZipFile(output, 'x', zipfile.ZIP_DEFLATED) as target:
        pin = lock['bank']
        index = source.read('index') + f"{pin['name']} {pin['bytes']} {pin['sha256']}\n".encode()
        need(hashlib.sha256(index).hexdigest() == lock['index_sha256'], 'The combined SIFAC index differs from its pin')
        names = [line.split(' ')[0] for line in index.decode('ascii').splitlines()]
        for name in ('index', *names):
            entry = zipfile.ZipInfo(name)
            entry.compress_type, entry.external_attr = zipfile.ZIP_DEFLATED, 0o644 << 16
            data = index if name == 'index' else bank.read_bytes() if name == pin['name'] else source.read(name)
            target.writestr(entry, data)


def pictures(data, output):
    """The stage pictures of the client's own tables as st001.png and so on, byte for byte."""
    index = re.search(r'constexpr Preview previews\[\]=\{(.*?)\};', (data / 'mv_contact_index.inc').read_text(), re.S)
    need(index, 'The client tables have no stage pictures')
    with open(data / 'mv_contact.bin', 'rb') as source, zipfile.ZipFile(output, 'x') as target:
        for stage, offset, size in (map(int, row) for row in re.findall(r'\{\s*(\d+),\s*(\d+),\s*(\d+)\s*\}', index[1])):
            source.seek(offset)
            picture = source.read(size)
            need(len(picture) == size and picture.startswith(b'\x89PNG\r\n\x1a\n') and picture[-8:-4] == b'IEND',
                 f'Stage {stage} has no picture')
            entry = zipfile.ZipInfo(f'st{stage % 1000:03}.png')
            entry.external_attr = 0o644 << 16
            target.writestr(entry, picture)


def prepare(output=None, *, client=None, server=None, token='', lock=None, gl_contact=None):
    lock = lock or json.loads(LOCK.read_text())
    need(output or not server, '--server needs --output')
    if output:
        output = Path(output)
        need(not output.exists(), 'The output folder exists already')
        output.mkdir(parents=True)
    try:
        with tempfile.TemporaryDirectory(dir=output) as folder:
            work = Path(folder)
            if client is None:
                client = work / 'client'
                download(client, lock['client'], token)
            check(client, lock['client'])
            tables = [sys.executable, '-B', '-I', TABLES, client]
            if gl_contact is not None:
                tables += ['--gl-contact', Path(gl_contact).resolve(strict=True)]
            if output:
                tables += ['--converter', ROOT / 'sifac_metal_shaders.py', '--bank', work / 'bank']
            subprocess.run(list(map(str, tables)), check=True)
            if output:
                check(work / 'bank', lock['bank'])
                with zipfile.ZipFile(client) as archive:
                    archive.extract(lock['inputs']['name'], work)
                check(work / lock['inputs']['name'], lock['inputs'])
                combine(work / lock['inputs']['name'], work / 'bank', output / RUNTIME, lock)
                pictures(DATA, output / PICTURES)
        if server:
            subprocess.run([sys.executable, '-B', '-I', str(ROOT / 'ci/build_sifac_kit.py'),
                            '--apk', str(server), '--output', str(output / KIT)], check=True)
    except BaseException:
        if output:
            shutil.rmtree(output, ignore_errors=True)
        raise


def add_to_app(folder, resources):
    """Check the prepared files and copy them into an app. Returns what the build report says about them."""
    sys.path[:0] = [str(ROOT), str(ROOT / 'ci')]
    try:
        import build_sifac_kit
        import sifac_runtime_data
    finally:
        del sys.path[:2]
    added = {}
    if folder is None or not (Path(folder) / RUNTIME).is_file():
        print('::warning::This app is built without the SIFAC runtime data; SIFAC songs get no stage effects on iOS')
    else:
        source, target = Path(folder) / RUNTIME, Path(resources) / RUNTIME
        sifac_runtime_data.verify(source)
        shutil.copyfile(source, target)
        added['runtime'] = {'name': RUNTIME, 'bytes': target.stat().st_size, 'index_sha256': sifac_runtime_data.INDEX_SHA256}
    if folder is not None and (Path(folder) / PICTURES).is_file():
        with zipfile.ZipFile(Path(folder) / PICTURES) as archive:
            need(archive.testzip() is None and archive.namelist(), 'Damaged stage pictures')
            count = len(archive.namelist())
        shutil.copyfile(Path(folder) / PICTURES, Path(resources) / PICTURES)
        added['pictures'] = {'name': PICTURES, 'bytes': (Path(resources) / PICTURES).stat().st_size, 'stages': count}
    if folder is None or not (Path(folder) / KIT).is_file():
        print('::warning::This app is built without the SIFAC kit; the installer asks for sifac-kit.zip')
    else:
        added['kit'] = build_sifac_kit.add_to_app(Path(folder) / KIT, resources)
    return added


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--output', type=Path, help='a new folder')
    parser.add_argument('--client', type=Path, help='the D88 .sifasmv archive, 145,598,218 bytes')
    parser.add_argument('--gl-contact', type=Path, help='directory with the pinned GL contact blob and index')
    parser.add_argument('--server', type=Path, help='the pinned Elichika 17.39 or unsigned 17.45 APK')
    args = parser.parse_args()
    try:
        prepare(args.output, client=args.client, server=args.server, gl_contact=args.gl_contact,
                token=os.environ.get('SIFAS_CLIENT_TOKEN', ''))
    except (OSError, ValueError, KeyError, zipfile.BadZipFile, subprocess.CalledProcessError) as error:
        raise SystemExit(str(error)) from None


if __name__ == '__main__':
    main()
