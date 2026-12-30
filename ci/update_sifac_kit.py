"""Build a 17.46 Apple test kit from verified 17.45 inputs and the new Android bank."""
from build_sifac_kit import timeline_files, need, sifac_catalog
from pathlib import Path
import argparse
import json
import hashlib
import base64
import zipfile
import zlib

SONGS = set('0220 0230 0240 0590 0600 1220 1230 1240 1900 1910 1930 1940'.split())


def read(path, expected):
    raw = path.read_bytes()
    need(hashlib.sha256(raw).hexdigest() == expected, 'Unexpected SIFAC bank')
    bank = json.loads(raw)
    songs, diffs = timeline_files(bank['gaze'])
    return zlib.decompress(base64.b64decode(bank['catalog'], validate=True)), songs, diffs


def update(kit, before, after, destination):
    old = sifac_catalog.Kit(kit)
    need(old.manifest_sha256 == sifac_catalog.KIT_1745[2], 'Expected kit 17.45')
    files = {name: old.read(name) for name in old.index['files']}
    base, original, literals = read(before, '70fb612a7f05ace964c589fc07b985597d87944edd9e36accb8c97eeeaaf2ea6')
    catalog, rows, diffs = read(after, '8beaa7bbe0dfdbff9578e7fae1369c89d7672acca06859b7476745856ad91363')
    name = sifac_catalog.CATALOG[0]
    need(base == files[name] and original == old.index['timelines'] and
         all(files[k] == v for k, v in literals.items()), 'Apple base timelines differ')
    need(len(rows) == 65 and rows.keys() == original.keys() and
         {s for s in rows if rows[s] != original[s]} == SONGS, 'Unexpected timeline updates')
    for song, row in rows.items():
        need(all(row[key] == original[song][key] for key in ('asset', 'source')), 'Changed source')
        key = f'timelines/{song}.diff'
        if song in SONGS:
            files[key] = diffs[key]
        else:
            need(files[key] == diffs[key], 'Unexpected byte changes')
    files[name] = catalog
    index = dict(old.index, timelines=rows, files={k: [len(v), hashlib.sha256(v).hexdigest()]
                                                   for k, v in files.items()})
    manifest = json.dumps(index, sort_keys=True, separators=(',', ':')).encode()
    files['kit.json'] = manifest
    for data in (catalog, manifest):
        print(len(data), hashlib.sha256(data).hexdigest())
    with zipfile.ZipFile(destination, 'x') as out:
        for key in sorted(files):
            out.writestr(zipfile.ZipInfo(key), files[key], zipfile.ZIP_DEFLATED)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for param in ('kit', 'before', 'after', 'destination'):
        parser.add_argument(param, type=Path)
    update(**vars(parser.parse_args()))
