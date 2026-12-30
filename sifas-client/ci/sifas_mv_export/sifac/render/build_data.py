#!/usr/bin/env python3
"""Take the renderer's motion, stage tables and stage pictures out of the pinned D88 sources.

They are data derived from the game, so data/ is never committed. A build without
it still works; it only has no SIFAC rendering. manifest.json pins every output.

    python3 -I build_data.py <D88 archive>
    python3 -I build_data.py <D88 archive> --converter <repo>/sifac_metal_shaders.py --bank <runtime set>/sf59-ios.unity

The second form also writes the Metal version of the 66 SF59 surface shaders that
D88 embeds for GLES, and prints its row for the index of the runtime set. It is
not part of the build: the renderer reads it from the installed set and takes
only what the index pins. Without it the stages keep their packed shaders.
--pin records the result in manifest.json; a build accepts exactly the pinned set.

D88 archive: independent/351b4fa6….sifasmv of tagundo/SIFAS-Client 908ff02d
(backup/sifac-gl-b46r-20261217-d88), 145,598,218 bytes, sha256
351b4fa6256b503fc30d8ad70b1e7e95973d109883f5d6c5c81016106061b89e.
"""
import argparse
import contextlib
import ast
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import sys
import zipfile

HERE = Path(__file__).resolve().parent
DATA = HERE / 'data'
MANIFEST = HERE.parent / 'manifest.json'
SHA256 = '351b4fa6256b503fc30d8ad70b1e7e95973d109883f5d6c5c81016106061b89e'
WHOLE = ('lanes8.inc', 'hand_fan_data.inc', 'hand_fan_rgba.inc', 'towel_data.inc', 'mv_brow_data.inc',
         'mv_lid_data.inc', 'mv_glint_data.inc', 'mv_primary_data.inc', 'mv_roll_data.inc', 'mv_contact_index.inc',
         'mv_contact.bin')      # contact motion, then the song list's stage pictures
# Tables D88 keeps inside a source file: output, source, first line, last line.
INSIDE = (
    ('focus_data.inc', 'android_mv_source_diffusion.h', 'static constexpr unsigned char profiles[]=', ';'),
    ('sf59_routes.inc', 'android_sifac_screen.inc', 'static constexpr Route routes[]=', '};'),
    ('hand_fan_contacts.inc', 'hand_fan.h', 'inline constexpr ContactKey contacts[]=', '};'),
    ('hand_fan_tracks.inc', 'hand_fan.h', 'inline constexpr ContactTrack contactTracks[]=', '};'),
    ('hand_fan_halves.inc', 'hand_fan.h', 'inline constexpr HalfCorrection halfCorrections[]=', '};'),
)
SF59 = 'sf59-ios.unity'      # the name sifac_bank_file.h looks for


def digest(data):
    return hashlib.sha256(data).hexdigest()


def block(text, first, last):
    lines = text.split('\n')
    starts = [i for i, line in enumerate(lines) if line.startswith(first)]
    if len(starts) != 1:
        raise SystemExit('D88 source layout changed at ' + first)
    return '\n'.join(lines[starts[0]:lines.index(last, starts[0]) + 1]) + '\n'


def sf59_source(text):
    """The Android shader bank, an UnityFS file written as a C string literal."""
    rows = block(text, 'static const unsigned char payload[] =', ';').split('\n')[1:-2]
    return b''.join(ast.literal_eval('b' + row) for row in rows)


def converted(path, bundle):
    spec = importlib.util.spec_from_file_location('sf59_converter', path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module.convert_bundle(bundle)


def with_gl_contact(files, directory, pins):
    """Validate the complete pair before changing any output or generating previews."""
    pair = {}
    for name in ('mv_contact.bin', 'mv_contact_index.inc'):
        path = directory / name
        if path.is_symlink():
            raise ValueError(f'Linked GL contact file: {name}')
        if path.stat().st_size != pins[name]['bytes']:
            raise ValueError(f'Unexpected GL contact size: {name}')
        data = path.read_bytes()
        if digest(data) != pins[name]['sha256']:
            raise ValueError(f'Not the pinned GL contact file: {name}')
        pair[name] = data
    return {**files, **pair}


def contact_directory(requested, sibling, output, manifest):
    """Prefer GL sources, then a previously verified pair over legacy D88."""
    if requested is not None:
        return requested
    configured = os.environ.get('SIFAC_GL_CONTACT_DIR')
    if configured:
        return Path(configured)
    pair = manifest['client_contact']
    if sibling and any(os.path.lexists(sibling / name) for name in pair):
        return sibling
    if any(os.path.lexists(output / name) for name in pair):
        # Only accept the old pair as a legacy build. Mixed or damaged data
        # must go through the complete GL check and fail before overwriting it.
        if not all((output / name).is_file() and not (output / name).is_symlink() and
                   (output / name).stat().st_size == manifest['render_data'][name]['bytes'] and
                   digest((output / name).read_bytes()) == manifest['render_data'][name]['sha256']
                   for name in pair):
            return output
    print('WARNING: using legacy D88 contact data. Provide --gl-contact DIR or SIFAC_GL_CONTACT_DIR '
          'for current GL motion.', file=sys.stderr)
    return None


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('archive', type=Path, help='D88 archive or a combined Android source directory')
    parser.add_argument('--converter', type=Path, help='module with convert_bundle(bytes) -> bytes')
    parser.add_argument('--bank', type=Path, help='where to write ' + SF59)
    parser.add_argument('--gl-contact', type=Path, help='use both pinned GL contact files alongside D88')
    parser.add_argument('--pin', action='store_true', help='record the result in manifest.json')
    a = parser.parse_args()
    if bool(a.converter) != bool(a.bank):
        parser.error('--converter and --bank go together')
    combined = a.archive.is_dir()
    if a.gl_contact is not None and (combined or a.pin):
        parser.error('--gl-contact requires the pinned D88 archive and cannot be used with --pin')
    if combined:
        if a.pin or a.converter:
            parser.error("The local source directory supplies tables only. Use D88 to pin or convert shaders.")
        def read(name):
            return (a.archive / name).read_bytes()
        source = contextlib.nullcontext()
    else:
        if digest(a.archive.read_bytes()) != SHA256:
            raise SystemExit('Not the pinned D88 archive')
        source = zipfile.ZipFile(a.archive)
    with source as z:
        if not combined:
            read = lambda name: z.read('android/' + name)
        files = {name: read(name) for name in WHOLE}
        for name, source, first, last in INSIDE:
            files[name] = block(read(source).decode(), first, last).encode()
        if a.converter:
            bank = converted(a.converter, sf59_source(read('android_sifac_screen.inc').decode()))
    manifest = json.loads(MANIFEST.read_text())
    if not combined and not a.pin:
        # In the restored workspace Elichika/ and GL/ are sibling repositories.
        client = HERE.parent.parent.parent.parent
        sibling = client.parent.parent / 'GL/android' if client.name == 'sifas-client' else None
        a.gl_contact = contact_directory(a.gl_contact, sibling, DATA, manifest)
    if a.gl_contact is not None:
        try:
            files = with_gl_contact(files, a.gl_contact, manifest['client_contact'])
        except (OSError, ValueError) as exc:
            raise SystemExit(str(exc)) from None
    pins = {name: {'bytes': len(data), 'sha256': digest(data)} for name, data in sorted(files.items())}
    if combined or a.gl_contact is not None:
        # Never pair a legacy offset table with a newer contact blob.
        manifest['render_data'].update(manifest['client_contact'])
    if a.pin:
        manifest['render_data'] = pins
        MANIFEST.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n')
    elif pins != manifest['render_data']:
        wrong = sorted(name for name in {*pins, *manifest['render_data']} if pins.get(name) != manifest['render_data'].get(name))
        raise SystemExit('Not what manifest.json pins: ' + ', '.join(wrong))
    if combined or a.gl_contact is not None:
        print('Verified GL contact data and index:', pins['mv_contact.bin']['sha256'], pins['mv_contact_index.inc']['sha256'])
    DATA.mkdir(exist_ok=True)
    for old in DATA.iterdir():
        old.unlink()
    for name, data in files.items():
        (DATA / name).write_bytes(data)
    if a.bank:
        a.bank.write_bytes(bank)
        print(SF59, len(bank), digest(bank))
    print(len(files), 'tables,', sum(map(len, files.values())), 'bytes in', DATA)


if __name__ == '__main__':
    main()
