#!/usr/bin/env python3
"""List every difference between a released IPA or Mac app archive and one that was built on Linux.

Files, modes and Info.plist fields are compared, then what a changed program loads, exports, imports and is signed
with, and the rows of changed databases. Nothing is judged here: each line needs an explanation.
"""
from __future__ import annotations
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import plistlib
import sqlite3
import struct
import sys
import tempfile
import zipfile

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent)]
from common import macho_bytes, run, sha256, write_json
from signature_proof import is_macho, prove, slices
from verify_adhoc_pages import code_directories


def files(archive):
    """Every file by its path inside the app."""
    rows = [row for row in archive.infolist() if not row.is_dir()]
    info = min((row.filename for row in rows if row.filename.endswith('.app/Info.plist')
                or row.filename.endswith('.app/Contents/Info.plist')), key=len)
    app = info[:info.index('.app/') + 5]
    return {row.filename.removeprefix(app): row for row in rows}


def digest(archive, row):
    with archive.open(row) as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def signature(raw):
    result = {}
    for _at, directory, blobs in code_directories(raw):
        flags, _hashes, identifier = struct.unpack_from('>3I', directory, 12)
        result = {'identifier': directory[identifier:].split(b'\0')[0].decode(), 'flags': hex(flags),
                  'entitlements': plistlib.loads(blobs[5][8:]) if 5 in blobs else None}
    return result


def program(raw, nm):
    """The first arm64 part of a program, or what is known of an older one."""
    parts = [part for _identity, _offset, part in slices(raw)]
    chosen = next((part for part in parts if part[:8] == b'\xcf\xfa\xed\xfe\x0c\x00\x00\x01'), parts[0])
    result = {'parts': len(parts)}
    try:
        result['signature'] = signature(chosen)
    except ValueError as error:
        result['signature'] = str(error)
    try:
        image = macho_bytes(chosen)
    except ValueError as error:
        return {**result, 'not_parsed': str(error)}
    result.update({name: image[name] for name in ('filetype', 'version', 'loads', 'rpaths', 'install_name')})
    result['load_commands'] = dict(Counter(hex(row['command']) for row in image['commands']))
    with tempfile.NamedTemporaryFile() as copy:
        copy.write(chosen)
        copy.flush()
        for name, option in (('exports', '-gU'), ('imports', '-gu')):
            result[name] = sorted(set(run([nm, option, '-j', copy.name], capture=True).split()))
    return result


def program_changes(old, new, nm):
    try:
        prove(old, new)
        only_signed = True
    except ValueError:
        only_signed = False
    before, after = program(old, nm), program(new, nm)
    changes = {}
    for name in sorted({*before, *after}):
        a, b = before.get(name), after.get(name)
        if a != b:
            changes[name] = {'removed': sorted({*a} - {*b}), 'added': sorted({*b} - {*a}), 'before': len(a), 'after': len(b)} \
                if name in ('exports', 'imports') and a is not None and b is not None else {'before': a, 'after': b}
    return {'bytes': [len(old), len(new)], 'only_the_signature_differs': only_signed, 'changes': changes}


def rows(path):
    database = sqlite3.connect(path.as_uri() + '?mode=ro&immutable=1', uri=True)
    try:
        database.text_factory = bytes
        tables = [name.decode() for (name,) in database.execute("SELECT name FROM sqlite_schema WHERE type='table'")]
        schema = sorted(map(repr, database.execute('SELECT type,name,sql FROM sqlite_schema')))
        return schema, {name: Counter(hashlib.blake2b(repr(row).encode(), digest_size=16).digest()
                                      for row in database.execute(f'SELECT * FROM "{name}"')) for name in tables}
    finally:
        database.close()


def database_changes(old, new):
    with tempfile.TemporaryDirectory() as folder:
        paths = [Path(folder) / name for name in ('old.db', 'new.db')]
        for path, raw in zip(paths, (old, new)):
            path.write_bytes(raw)
        (schema, before), (new_schema, after) = map(rows, paths)
    tables = {name: {'removed_rows': (before.get(name, Counter()) - after.get(name, Counter())).total(),
                     'added_rows': (after.get(name, Counter()) - before.get(name, Counter())).total()}
              for name in sorted({*before, *after}) if before.get(name) != after.get(name)}
    return {'same_schema': schema == new_schema, 'tables': len(after), 'changed_tables': tables}


def compare(old, new, nm):
    result = {'old': {'name': old.name, 'sha256': sha256(old)}, 'new': {'name': new.name, 'sha256': sha256(new)}}
    with zipfile.ZipFile(old) as before, zipfile.ZipFile(new) as after:
        a, b = files(before), files(after)
        changed = [name for name in sorted({*a} & {*b}) if digest(before, a[name]) != digest(after, b[name])]
        result.update(files=[len(a), len(b)], removed=sorted({*a} - {*b}), added=sorted({*b} - {*a}), changed=changed,
                      modes={name: [oct(row[name].external_attr >> 16) for row in (a, b)] for name in sorted({*a} & {*b})
                             if a[name].external_attr >> 16 != b[name].external_attr >> 16},
                      info={}, programs={}, databases={})
        for name in changed:
            raw = before.read(a[name]), after.read(b[name])
            if name.endswith('Info.plist'):
                fields = [plistlib.loads(value) for value in raw]
                result['info'][name] = {key: [field.get(key) for field in fields] for key in sorted({*fields[0], *fields[1]})
                                        if fields[0].get(key) != fields[1].get(key)}
            elif is_macho(raw[1]) and '.dSYM/' not in name:
                result['programs'][name] = program_changes(*raw, nm)
            elif raw[1].startswith(b'SQLite format 3\0'):
                result['databases'][name] = database_changes(*raw)
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('old', type=Path, help='released IPA or .app.zip')
    parser.add_argument('new', type=Path)
    parser.add_argument('--nm', type=Path, required=True, help='llvm-nm')
    parser.add_argument('--report', type=Path, required=True)
    args = parser.parse_args()
    result = compare(args.old, args.new, args.nm)
    write_json(args.report, result)
    print(json.dumps({**{name: len(result[name]) for name in ('removed', 'added', 'changed', 'modes', 'programs', 'databases')},
                      'only_signed': sum(row['only_the_signature_differs'] for row in result['programs'].values()),
                      'databases_with_other_rows': sum(bool(row['changed_tables']) for row in result['databases'].values())}))


if __name__ == '__main__':
    main()
