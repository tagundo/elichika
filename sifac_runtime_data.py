#!/usr/bin/env python3
"""Keep the SIFAC cue data a client reads in step with the installed masterdata.

<root>/sifac-runtime/current          name of the active set, replaced by rename
<root>/sifac-runtime/sets/<name>/     index, every file it lists, stage-links.tsv
<root>/sifac-runtime/jp/...           the same for the Japanese game, whose songs have their own stages

    python3 sifac_runtime_data.py publish --root DIR [--region jp] [--source sifac-runtime.zip] [--full]
    python3 sifac_runtime_data.py verify sifac-runtime.zip
    python3 sifac_runtime_data.py links --masterdata masterdata.db

A set is complete and verified before 'current' names it. On any failure the
previous set stays active. Nothing is written while no SIFAC song is installed.
Both regions read the same files: the second set is made of links to the first.
"""
import argparse
from contextlib import closing, contextmanager
import errno
import hashlib
import os
from pathlib import Path
import re
import shutil
import sqlite3
import sys
import threading
import zipfile

try:
    import fcntl
except ImportError:  # Windows: one server process, so the thread lock is enough
    fcntl = None

# sifac-runtime.zip of ci/prepare_sifac.py: the files D88 itself reads
# (sifac-inputs.zip) and sf59-ios.unity, its stage surface shaders for Metal.
INDEX_SHA256 = '100b467a06cacea50be37f0abe2aab2575b5caa83508bbc3011673a6bc41093c'
# D88's own sifac-inputs.zip, without the Metal shaders.
CLIENT_D88_INDEX_SHA256 = 'fed3f5014eafd406e7cc5d3a681f86bbfedcd90407556e9850d2adcb61a2e030'
# What the 17.39 server APK carries. Four of its panel effects (147, 182, 183,
# 185) are shorter than D88 requires, and D88 then refuses the whole song.
SERVER_1739_INDEX_SHA256 = '68c3bf7861b4995133206edafec049df6578e81104656d2c477eb6b7c3ecabfb'

FOLDER, LINKS = 'sifac-runtime', 'stage-links.tsv'
REGIONS = ('gl', 'jp')
NAME = re.compile(r'set-[0-9a-f]{16}\Z')
# Same rows as sifas-client/ci/sifas_mv_export/sifac/stage_links.py.
QUERY = '''
SELECT DISTINCT pair.live_id, asset.id, stage.stage_model_asset_path, stage.scene_name
FROM (SELECT live_id, live_3d_asset_master_id AS asset FROM m_live_mv
      UNION SELECT live_id, live_3d_asset_master_id FROM m_live_difficulty) pair
JOIN m_live_3d_asset asset ON asset.id = pair.asset
JOIN m_live_stage stage ON stage.id = asset.live_stage_master_id
WHERE stage.stage_model_asset_path LIKE 'sfbody\\_%' ESCAPE '\\'
ORDER BY pair.live_id, asset.id'''

_source = None
_lock = threading.Lock()


def need(condition, message):
    if not condition:
        raise ValueError(message)


def configure(source):
    """An app with bundled inputs names them once at start."""
    global _source
    _source = Path(source) if source and Path(source).exists() else None


def stage_links(masterdata):
    """stage-links.tsv for the installed masterdata, or b'' without a SIFAC stage."""
    with closing(sqlite3.connect(Path(masterdata).resolve(strict=True).as_uri() + '?mode=ro', uri=True)) as database:
        rows = database.execute(QUERY).fetchall()
    seen = set()
    for live, asset, model, scene in rows:
        need((live, asset) not in seen, f'Live {live} / 3D asset {asset} has more than one stage')
        seen.add((live, asset))
        need(all(isinstance(text, str) and 0 < len(text) < 64 and not set(text) & set('\t\r\n') for text in (model, scene)),
             f'Live {live} / 3D asset {asset} has an unusable stage name')
    if not rows:
        return b''
    return ('# live_id\tlive_3d_asset_id\tstage_model\tscene_name\n' +
            ''.join('\t'.join(map(str, row)) + '\n' for row in rows)).encode()


class Inputs:
    """The pinned files: a folder, a zip (an APK too) or an already published set."""

    def __init__(self, path):
        self.path, self.archive = Path(path), None
        if self.path.is_dir():
            present = lambda name: (self.path / name).is_file()
        else:
            self.archive = zipfile.ZipFile(self.path)
            present = set(self.archive.namelist()).__contains__
        prefixes = ('', 'sifac-runtime/', 'assets/sifac-runtime/')
        self.prefix = next((prefix for prefix in prefixes if present(prefix + 'index')), None)
        need(self.prefix is not None, f'{self.path.name} has no SIFAC runtime index')
        with self.open('index') as stream:
            self.index = stream.read(1 << 20)
        digest = hashlib.sha256(self.index).hexdigest()
        need(digest not in (SERVER_1739_INDEX_SHA256, CLIENT_D88_INDEX_SHA256),
             f'{self.path.name} holds the Android files; the iOS client needs sifac-runtime.zip from ci/prepare_sifac.py')
        need(digest == INDEX_SHA256, f'{self.path.name} is not the pinned SIFAC runtime')
        self.files = [(key, int(size), sha) for key, size, sha in
                      (line.split(' ') for line in self.index.decode('ascii').splitlines())]

    def open(self, key):
        if self.archive:
            return self.archive.open(self.prefix + key)
        return (self.path / self.prefix / key).open('rb')

    def close(self):
        if self.archive:
            self.archive.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()


def _digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def _valid(path, size, sha, full=True):
    return (not path.is_symlink() and path.is_file() and path.stat().st_size == size and
            (not full or _digest(path) == sha))


def _sync(path):
    if os.name == 'nt':
        return
    descriptor = os.open(path, os.O_RDONLY)
    try:
        os.fsync(descriptor)
    finally:
        os.close(descriptor)


def _write(path, chunks):
    """Replace one file without ever exposing a partial one."""
    temporary = path.with_name(path.name + '.part')
    with temporary.open('wb') as target:
        for chunk in chunks:
            target.write(chunk)
        target.flush()
        os.fsync(target.fileno())
    os.replace(temporary, path)


def _copy(inputs, key, size, sha, path):
    digest, count = hashlib.sha256(), 0
    path.parent.mkdir(parents=True, exist_ok=True)

    def chunks():
        nonlocal count
        with inputs.open(key) as stream:
            while chunk := stream.read(1 << 20):
                digest.update(chunk)
                count += len(chunk)
                yield chunk
        need(count == size and digest.hexdigest() == sha, f'{inputs.path.name}: {key} is damaged')
    try:
        _write(path, chunks())
    except Exception:
        path.with_name(path.name + '.part').unlink(missing_ok=True)
        raise


def _home(root, region):
    need(region in REGIONS, 'Unknown region')
    return Path(root) / FOLDER / ('' if region == 'gl' else region)


def _selected(home):
    """Do not discard a live folder just because its index needs repair."""
    try:
        name = (home / 'current').read_text('ascii').strip()
    except (OSError, UnicodeError):
        return None
    folder = home / 'sets' / name
    return folder if NAME.fullmatch(name) and not folder.is_symlink() and folder.is_dir() else None


def current(root, region='gl'):
    """The active set folder of a server root, or None."""
    folder = _selected(_home(root, region))
    return folder if folder and (folder / 'index').is_file() else None


@contextmanager
def _exclusive(home):
    with _lock:
        home.mkdir(parents=True, exist_ok=True)
        with (home / '.lock').open('wb') as handle:
            if fcntl:
                fcntl.flock(handle, fcntl.LOCK_EX)
            yield


def _inputs(*places):
    """The first of the active sets and the given source that has the pinned index."""
    failure = None
    for path in places:
        if path is None:
            continue
        try:
            return Inputs(path)
        except (OSError, ValueError, zipfile.BadZipFile) as error:
            failure = error
    raise failure or ValueError('SIFAC songs are installed, but the server has no SIFAC runtime inputs (sifac-runtime.zip)')


def publish(root, *, region='gl', source=None, full=False):
    """Make the active set of a region match its installed masterdata. Returns its name, or None.

    full also hashes the files of a set that is already active.
    """
    root = Path(root).resolve(strict=True)
    source = Path(source) if source else _source
    home, masterdata = _home(root, region), root / 'assets/db' / region / 'masterdata.db'
    if region != 'gl' and not masterdata.exists():
        return None  # an app can hold the Global game only
    links = stage_links(masterdata)
    if not links and not (home / 'current').exists():
        return None
    with _exclusive(root / FOLDER):
        sets, active = home / 'sets', _selected(home)
        other = next(filter(None, (current(root, name) for name in REGIONS if name != region)), None)
        if not links and source:
            # The last SIFAC song is gone and the inputs can be read again later.
            (home / 'current').unlink(missing_ok=True)
            shutil.rmtree(sets, ignore_errors=True)
            return None
        with _inputs(active, other, source) as inputs:
            name = 'set-' + hashlib.sha256(inputs.index + links).hexdigest()[:16]
            live = active is not None and active.name == name
            if live:  # already in use: only replace what is damaged, file by file
                # The player watches the identity of "current", even when the
                # folder name stays the same. Retry a missed notification after
                # an interrupted repair, never on an unchanged startup.
                pending = active / '.repair'
                _fill(active, inputs, links, other, source, full or pending.exists(), pending)
                if pending.exists():
                    _write(home / 'current', [name.encode() + b'\n'])
                    _sync(home)
                    pending.unlink()
            else:
                folder = sets / ('.new-' + name)
                for rest in (folder, sets / name):  # of an interrupted run
                    if rest.exists():
                        shutil.rmtree(rest)
                folder.mkdir(parents=True)
                try:
                    _fill(folder, inputs, links, active or other, source, True)
                except Exception:
                    shutil.rmtree(folder, ignore_errors=True)
                    raise
                os.rename(folder, sets / name)
                _sync(sets)
                _write(home / 'current', [name.encode() + b'\n'])
                _sync(home)
        for old in sets.iterdir():
            if old.name != name:
                shutil.rmtree(old, ignore_errors=True)
        return name


def _fill(folder, inputs, links, previous, source, full, pending=None):
    def changing():
        if pending is not None and not pending.exists():
            _write(pending, [b'1'])

    missing = []
    for key, size, sha in inputs.files:
        path = folder / key
        if _valid(path, size, sha, full or key == 'client.idx'):
            continue
        changing()
        if previous and _valid(previous / key, size, sha):
            path.parent.mkdir(parents=True, exist_ok=True)
            try:
                os.link(previous / key, path)
                continue
            except OSError:
                pass  # no hard links on this volume
        missing.append((key, size, sha, path))
    space = sum(size for _key, size, _sha, _path in missing)
    if space and shutil.disk_usage(folder).free < space + (16 << 20):
        raise OSError(errno.ENOSPC, f'{(space >> 20) + 16} MB free space needed for the SIFAC runtime')
    if missing:
        # A second region can supply the same pinned payload without its
        # stage assignments, also on volumes that cannot share hard links.
        fallback = source or (previous if pending is not None else None)
        origin = Inputs(fallback) if fallback and inputs.path != Path(fallback) else inputs
        try:
            for key, size, sha, path in missing:
                _copy(origin, key, size, sha, path)
        finally:
            if origin is not inputs:
                origin.close()
    for key, data in (('index', inputs.index), (LINKS, links)):
        path = folder / key
        if path.is_symlink() or not path.is_file() or path.read_bytes() != data:
            changing()
            _write(path, [data])
    _sync(folder)


def refresh(root, log=print):
    """publish() for a server start or a finished tool. A failure is only logged."""
    if _source is None and not any(current(root, region) for region in REGIONS):
        return  # this server does not serve the iOS client's files
    for region in REGIONS:
        note = '' if region == 'gl' else f' ({region.upper()})'
        try:
            before = current(root, region)
            name = publish(root, region=region)
            if name and (before is None or before.name != name):
                log('SIFAC runtime data updated for the iOS client' + note)
        except Exception as error:  # noqa: BLE001
            log(f'SIFAC runtime data was not updated{note}: {error}')


def verify(path):
    """Hash every file of a source. Returns (files, bytes)."""
    with Inputs(path) as inputs:
        for key, size, sha in inputs.files:
            digest, count = hashlib.sha256(), 0
            with inputs.open(key) as stream:
                while chunk := stream.read(1 << 20):
                    digest.update(chunk)
                    count += len(chunk)
                    need(count <= size, f'{inputs.path.name}: {key} exceeds its declared size')
            need(count == size and digest.hexdigest() == sha, f'{inputs.path.name}: {key} is damaged')
        return len(inputs.files), sum(size for _key, size, _sha in inputs.files)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest='command', required=True)
    command = commands.add_parser('publish')
    command.add_argument('--root', type=Path, required=True, help='server folder that holds assets/db/gl')
    command.add_argument('--region', choices=REGIONS, default='gl')
    command.add_argument('--source', type=Path)
    command.add_argument('--full', action='store_true')
    commands.add_parser('verify').add_argument('source', type=Path)
    commands.add_parser('links').add_argument('--masterdata', type=Path, required=True)
    args = parser.parse_args()
    try:
        if args.command == 'publish':
            print(publish(args.root, region=args.region, source=args.source, full=args.full) or 'No SIFAC song is installed')
        elif args.command == 'verify':
            print('%d files, %d bytes' % verify(args.source))
        else:
            sys.stdout.write(stage_links(args.masterdata).decode())
    except (OSError, ValueError, KeyError, sqlite3.Error, zipfile.BadZipFile) as error:
        raise SystemExit(str(error)) from None


if __name__ == '__main__':
    main()
