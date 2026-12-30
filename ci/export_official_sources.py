#!/usr/bin/env python3
"""Verify or stage the first-party Python/web files of the 2026.12.29.3 apps."""
import argparse
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LOCK = ROOT / 'ci/official/2026.12.29.3'


def checked_path(name):
    path = Path(name)
    if not path.parts or path.is_absolute() or '..' in path.parts:
        raise ValueError(f'Invalid manifest path {name!r}')
    return path


def verified(data, expected, name):
    if hashlib.sha256(data).hexdigest() != expected:
        raise ValueError(f'SHA-256 mismatch for {name}')


def sources(target):
    changes = LOCK / f'{target}.json'
    edits = json.loads(changes.read_text(encoding='utf-8')) if changes.exists() else {}
    result = {}
    for row in (LOCK / f'{target}.tsv').read_text(encoding='utf-8').splitlines():
        name, source, original, final = row.split('\t')
        path = checked_path(name)
        if path in result:
            raise ValueError(f'Duplicate target {name}')
        data = (ROOT / checked_path(source)).read_bytes()
        verified(data, original, source)
        if final != '=':
            lines = data.decode().splitlines(keepends=True)
            end = len(lines)
            for start, stop, replacement in reversed(edits.pop(name)):
                if not 0 <= start <= stop <= end:
                    raise ValueError(f'Invalid replacement range for {name}')
                lines[start:stop] = replacement
                end = start
            data = ''.join(lines).encode()
            verified(data, final, name)
        if path.suffix == '.py':
            compile(data, name, 'exec')
        result[path] = data
    if edits:
        raise ValueError(f'Unmatched variants {list(edits)}')
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('platform', choices=('android', 'macos', 'ios'))
    parser.add_argument('--output', type=Path, help='New directory to create after validation')
    args = parser.parse_args()
    files = sources(args.platform)
    if args.output:
        args.output.mkdir(parents=True, exist_ok=False)
        for relative, data in files.items():
            out = args.output / relative
            out.parent.mkdir(parents=True, exist_ok=True)
            with out.open('xb') as f:
                f.write(data)
    print(f'{args.platform} {len(files)} files verified')


if __name__ == '__main__':
    main()
