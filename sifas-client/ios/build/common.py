"""Bounded, fail-closed helpers for the iOS candidate build."""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import re
import stat
import struct
import subprocess
import sys
import urllib.parse
import urllib.request

ROOT = Path(__file__).resolve().parents[2]
MAX_ENTRIES = 30000
MAX_EXPANDED = 3 * 1024**3


# One source for two games. SIFAS_MV_JP selects the Japanese pins in ios/native/SIFASMVRegion.h.
REGIONS = {'GL': {'lock': 'inputs.lock.json', 'patch_profile': 'mv_export_profile.json', 'suffix': '', 'flags': []},
           'JP': {'lock': 'inputs_jp.lock.json', 'patch_profile': 'mv_export_profile_JP.json', 'suffix': 'JP', 'flags': ['-DSIFAS_MV_JP=1']}}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def sha256(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def write_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + '\n')


def run(command, *, cwd=None, env=None, capture=False):
    return subprocess.run([str(p) for p in command], cwd=cwd, env=env, check=True,
                          text=True, stdout=subprocess.PIPE if capture else None).stdout


def game_region(repo, game):
    """GL or JP: the region whose executable ios/native/SIFASProfile.h lists under this UUID."""
    text = (Path(repo) / 'ios/native/SIFASProfile.h').read_text()
    for name, values in re.findall(r'\{"(\w+)", \{([^}]*)\}', text):
        if bytes(int(value, 16) for value in values.split(',')).hex() == game['main_uuid']:
            return {'global': 'GL', 'jp': 'JP'}[name]
    raise ValueError('No game profile for this executable: ' + game['main_uuid'])


def region_lock(repo, region):
    """The pinned input of a region, once its executable is the one that region's code is written for."""
    lock = json.loads((Path(repo) / 'ios/build' / REGIONS[region]['lock']).read_text())
    require(game_region(repo, lock['game']) == region, 'The pinned game is of another region')
    return lock


def safe_name(name):
    require(isinstance(name, str) and name and '\\' not in name and '\0' not in name,
            'Unsafe archive name')
    path = PurePosixPath(name)
    require(not path.is_absolute() and all(p not in ('', '.', '..') for p in name.rstrip('/').split('/')),
            'Unsafe archive path')
    return path


def sifac_inputs(repo):
    """Every file of the shared SIFAC cue evaluator and stage renderer that both apps compile."""
    # The unified tree holds the client under sifas-client/; a client build starts inside it.
    places = [Path(repo) / name / 'ci/sifas_mv_export/sifac' for name in ('sifas-client', '.')]
    folder = next((path for path in places if path.is_dir()), places[0])
    return [folder / 'manifest.json', *(path for pattern in ('*.cpp', '*.h', '*.inc')
                                        for part in ('.', 'd88', 'render', 'render/d88')
                                        for path in sorted((folder / part).glob(pattern))),
            *sorted((folder / 'render/data').glob('*'))]


def sifac_evaluator(repo):
    """The evaluator's translation units, once the shared files match their manifest."""
    pins, *paths = sifac_inputs(repo)
    require(pins.is_file(), 'Shared SIFAC cue evaluator is missing')
    manifest, data = json.loads(pins.read_text()), pins.parent / 'render/data'
    actual = {path.relative_to(pins.parent).as_posix(): sha256(path) for path in paths if not path.is_symlink()}
    # The renderer's tables come from the game, so they are built and never committed.
    table_pins = dict(manifest['render_data'])
    contacts = manifest.get('client_contact', {})
    # Accept either pinned pair, never a mixture. All other renderer inputs are identical.
    if (set(contacts) == {'mv_contact.bin','mv_contact_index.inc'} and
            all(actual.get('render/data/' + name) == pin['sha256'] for name, pin in contacts.items())):
        table_pins.update(contacts)
    expected = {**manifest['files'], **{'render/data/' + name: pin['sha256']
                                        for name, pin in table_pins.items() if data.is_dir()}}
    changed = sorted(name for name in {*actual, *expected} if actual.get(name) != expected.get(name))
    require(not changed, 'Shared SIFAC cue evaluator differs from its manifest: ' + ', '.join(changed))
    if data.is_dir() and contacts and table_pins == manifest['render_data']:
        print('WARNING: rendering with legacy D88 contact data. Prepare tables with --gl-contact DIR '
              'for current GL motion.', file=sys.stderr)
    if not data.is_dir():
        print('WARNING: this build has NO SIFAC stage rendering; run ci/sifas_mv_export/sifac/render/build_data.py first',
              file=sys.stderr)
    return [pins.parent / name for name in manifest['sources']]


def has_sifac_render(names):
    """For build reports: whether the pinned source names include the renderer's tables."""
    return any('/sifac/render/data/' in name for name in names)


def verify_file(path, pin):
    path = Path(path)
    require(path.is_file() and not path.is_symlink(), 'Pinned input must be a regular file')
    require(path.stat().st_size == pin['bytes'] and sha256(path) == pin['sha256'],
            'Pinned input size/SHA256 mismatch: ' + path.name)


def stream_copy(source, target, *, size=None, digest=None):
    count = 0
    result = hashlib.sha256()
    while block := source.read(1024 * 1024):
        count += len(block)
        require(count <= (MAX_EXPANDED if size is None else size), 'Stream exceeds expected size')
        target.write(block)
        result.update(block)
    require(size is None or size == count, 'Stream size differs')
    require(digest is None or result.hexdigest() == digest, 'Stream SHA256 differs')
    return {'bytes': count, 'sha256': result.hexdigest()}


def inventory(root):
    root = Path(root)
    require(root.is_dir() and not root.is_symlink(), 'Required tree is missing or linked')
    result = {}
    for path in sorted(root.rglob('*')):
        require(not path.is_symlink(), 'New runtime tree contains a symlink')
        if path.is_file():
            result[path.relative_to(root).as_posix()] = {'bytes': path.stat().st_size,
                                                       'sha256': sha256(path)}
    require(len(result) <= MAX_ENTRIES and sum(p['bytes'] for p in result.values()) <= MAX_EXPANDED,
            'New runtime tree exceeds bounded capacity')
    return result


def source_identity(repo=ROOT):
    result = {}
    for key, where in (('source', Path(repo)), ('assets', Path(repo) / 'assets'),
                       ('modtools', Path(repo) / 'modtools')):
        result[key + '_sha'] = run(['git', '-C', where, 'rev-parse', 'HEAD'], capture=True).strip()
        result[key + '_tree'] = run(['git', '-C', where, 'rev-parse', 'HEAD^{tree}'], capture=True).strip()
    return result


def require_full_archive(repo=ROOT):
    """Apply the existing production publication guard unchanged for full IPAs."""
    repo = Path(repo).resolve()
    sys.path.insert(0, str(repo))
    from archive_profile_download_bridge import load_source_config
    load_source_config(repo / 'archive-hosted-catalog.json')
    return sha256(repo / 'archive-hosted-catalog.json')


def api_json(path, token):
    require(path.startswith('/repos/') and '..' not in path, 'Only repository API endpoints are permitted')
    headers = {'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
               'User-Agent': 'elichika-ios-immutable-inputs'}
    request = urllib.request.Request('https://api.github.com' + path, headers=headers)
    if token:
        require('\r' not in token and '\n' not in token, 'Invalid API token')
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    with urllib.request.urlopen(request, timeout=90) as incoming:
        raw = incoming.read(8 * 1024**2 + 1)
    require(len(raw) <= 8 * 1024**2, 'API metadata exceeds bound')
    return json.loads(raw)


def download_api_archive(repository, artifact_id, destination, pin, token):
    """Authorize only the first API request; redirects never receive its token."""
    destination = Path(destination)
    require(not destination.exists(), 'Download output already exists')
    request = urllib.request.Request(
        f'https://api.github.com/repos/{repository}/actions/artifacts/{artifact_id}/zip',
        headers={'Accept': 'application/vnd.github+json', 'X-GitHub-Api-Version': '2022-11-28',
                 'User-Agent': 'elichika-ios-immutable-inputs'})
    if token:
        request.add_unredirected_header('Authorization', 'Bearer ' + token)
    temporary = destination.with_suffix(destination.suffix + '.partial')
    require(not temporary.exists(), 'Partial download already exists')
    destination.parent.mkdir(parents=True, exist_ok=True)
    try:
        with urllib.request.urlopen(request, timeout=90) as incoming, temporary.open('xb') as output:
            require(urllib.parse.urlsplit(incoming.url).scheme == 'https', 'Download redirected away from HTTPS')
            stream_copy(incoming, output, size=pin['bytes'], digest=pin['sha256'])
        temporary.rename(destination)
    finally:
        temporary.unlink(missing_ok=True)


def macho_bytes(raw, *, platform=None, kind=None):
    """Inspect actual 64-bit arm64 slices; never infer platform from filenames."""
    require(len(raw) >= 32, 'Truncated Mach-O')
    magic, cpu, subtype, filetype, count, size, flags, reserved = struct.unpack_from('<8I', raw)
    require(magic == 0xfeedfacf and cpu == 0x100000c and 0 < count < 512 and size <= 128 * 1024,
            'Expected a thin arm64 Mach-O')
    require(kind is None or filetype == kind, 'Mach-O file type differs')
    require(len(raw) >= 32 + size, 'Truncated load commands')
    at = 32
    loads, rpaths, versions, commands = [], [], [], []
    first_section = len(raw)
    signature = None
    uuid = None
    for _ in range(count):
        require(at + 8 <= 32 + size, 'Truncated load command')
        command, length = struct.unpack_from('<II', raw, at)
        require(length >= 8 and length % 8 == 0 and at + length <= 32 + size,
                'Invalid load command size')
        if command in (0xc, 0xd, 0x80000018, 0x8000001f, 0x80000023):
            require(length >= 24, 'Truncated dylib command')
            offset = struct.unpack_from('<I', raw, at + 8)[0]
            require(24 <= offset < length, 'Invalid dylib path')
            name = raw[at+offset:at+length].split(b'\0')[0].decode('utf-8')
            if command == 0xd:
                install_name = name
            else:
                loads.append(name)
        elif command == 0x8000001c:
            offset = struct.unpack_from('<I', raw, at + 8)[0]
            require(12 <= offset < length, 'Invalid rpath')
            rpaths.append(raw[at+offset:at+length].split(b'\0')[0].decode('utf-8'))
        elif command == 0x32:
            require(length >= 24, 'Truncated build version')
            p, minimum, sdk, _tools = struct.unpack_from('<4I', raw, at+8)
            versions.append({'platform': p, 'minimum': minimum, 'sdk': sdk})
        elif command == 0x25:
            minimum, sdk = struct.unpack_from('<2I', raw, at+8)
            versions.append({'platform': 2, 'minimum': minimum, 'sdk': sdk})
        elif command == 0x19:
            require(length >= 72, 'Truncated segment')
            sections = struct.unpack_from('<I', raw, at+64)[0]
            require(72 + sections*80 <= length, 'Truncated section table')
            for index in range(sections):
                section = at + 72 + index*80
                section_size = struct.unpack_from('<Q', raw, section+40)[0]
                offset = struct.unpack_from('<I', raw, section+48)[0]
                if offset and section_size:
                    first_section = min(first_section, offset)
        elif command == 0x1d:
            signature = struct.unpack_from('<II', raw, at+8)
        elif command == 0x1b:
            uuid = raw[at+8:at+24].hex()
        elif command == 0x2c:
            require(struct.unpack_from('<I', raw, at+16)[0] == 0, 'Encrypted game input is unsupported')
        commands.append({'command': command, 'offset': at, 'bytes': length})
        at += length
    require(at == 32 + size, 'Load command count/size differs')
    require(len(versions) == 1 and (platform is None or versions[0]['platform'] == platform),
            'Actual Mach-O SDK platform differs')
    return {'cpu': cpu, 'filetype': filetype, 'commands': commands, 'loads': loads, 'rpaths': rpaths,
            'version': versions[0], 'uuid': uuid, 'signature': signature,
            'first_section': first_section, 'command_end': at,
            'install_name': locals().get('install_name')}


def macho(path, *, platform=None, kind=None):
    with Path(path).open('rb') as source:
        raw = source.read(256 * 1024)
    return macho_bytes(raw, platform=platform, kind=kind)


def codesign(path):
    run(['codesign', '--force', '--sign', '-', '--timestamp=none', path])
    run(['codesign', '--verify', '--strict', '--verbose=2', path])
