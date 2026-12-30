#!/usr/bin/env python3
"""Find the Japanese counterpart of everything the Global client pins, and prove it.

    region_pins.py --gl GL.ipa --jp JP.ipa           # writes the files below
    region_pins.py --gl GL.ipa --jp JP.ipa --check   # compares them with what is committed

ci/sifas_mv_export/sifac/render/build_bindings.py --region JP runs between two calls of this script when the Global
pins change: it needs the static profile, and this script proves its result.

The committed Global pins are the input. Each address is first identified in the Global game (a method by its
full signature, a class, a usage cell by its content, an Objective-C method, or a nameless native function), then
looked up in the Japanese game by that identity. A function counts only when its machine code is the same apart
from addresses, everything it refers to has the same name in both games, and its name, its code and its callers
all lead to one place. No address is guessed: without a proof the script stops. Both games are read as data.

Written for the Japanese game, into ios/ of this folder and of the full checkout:
  native/SIFASMVRegionPinsJP.h       from native/SIFASMVRegionPins.h
  build/mv_export_profile_JP.json    from build/mv_export_profile.json (the entry points the packager patches)
  native/SIFASMVStaticProfileJP.json from native/SIFASMVStaticProfile.json
  build/region_pins.json             what each pin is, where it is in both games, and why"""
import argparse
import bisect
import json
from pathlib import Path
import re
import struct
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import mv_export_patch                                            # noqa: E402
from region_compare import Match, Reader, compare                 # noqa: E402
from region_image import MachO, branch, from_ipa, need            # noqa: E402

CLIENT = Path(__file__).resolve().parents[2]
FOLDERS = [CLIENT / 'ios'] + ([CLIENT.parent / 'ios'] if (CLIENT.parent / 'ios/native').is_dir() else [])
# Classes whose fields the sources read at written-out offsets. Everything else goes through the profiles.
READ_DIRECTLY = '''DotUnder.StateObject DotUnder.Structure.UserModel DotUnder.Structure.LiveMv DotUnder.Structure.Live
DotUnder.Structure.LiveStage DotUnder.Structure.UserMember LLAS.DM.ValueObject.LiveMember3DAssetVO LLAS.DM.ValueObject.MemberModelPathVO
LLAS.DM.ValueObject.MemberFacialPathVO LLAS.DM.ValueObject.MemberFacialAnimationPathVO LLAS.DM.ValueObject.LiveQualitySettingVO
LLAS.DM.ValueObject.LiveSettingVO LLAS.DM.LiveMvDM/LiveMvVO LLAS.DM.LiveMvDeckSelectDM/LiveMvDeckSelectVO LLAS.DM.LiveMvDeckSelectDM/StageVO
LLAS.DM.LiveMvDeckSelectDM/SelectableStageVO LLAS.DM.LiveMvDeckSelectDM/DeckTabVO LLAS.Components.UI.LiveMvDeckTabGroup
LLAS.Scene.EntryPoint.LiveMvScene LLAS.Scene.EntryPoint.LiveMvDeckSelectScene LLAS.Scene.EntryPoint.LiveMvDeckSelectScene/TransitionData
LLAS.Scene.LiveMvDeckSelect.LiveMvDeckSelectRoot LLAS.Scene.Live.LiveDirector LLAS.Scene.Live.LiveDirectorBase LLAS.Scene.Live.LivePauseMediator
LLAS.Scene.Live.Mv.LiveMvCoreScene LLAS.Scene.Live.Mv.LiveMvManager LLAS.Scene.Live.LiveTimeSynchronizer LLAS.DM.ValueObject.Live3DAssetVO
LLAS.DM.ValueObject.LiveStage3DAssetVO LLAS.DM.ValueObject.StageModelPathVO LLAS.Scene.Live.Components.LiveSplitScreenEffect
LLAS.DM.Dbapi.SceneId LLAS.DM.Dbapi.LiveMvDeckType LLAS.DM.Dbapi.LiveDifficultyType LLAS.DM.Dbapi.MemberViewStatus
LLAS.Components.Members.SwingBoneTransformBuffer LLAS.Components.Members.SwingColliderTransformBuffer UnityEngine.Vector3
UnityEngine.Quaternion UnityEngine.Rect UnityEngine.SceneManagement.Scene System.Runtime.InteropServices.GCHandle'''.split()

# The compiler put a small getter in place in one of the games and called it in the other. Read by hand; the
# script still compares what the two versions call, without the getter.
REVIEWED = {
    'UnityEngine.Camera LLAS.Scene.Live.Components.LiveCoreCamera::get_Camera()':
        ('UnityEngine.Camera LLAS.Scene.Live.Components.LiveCoreCameraWork::get_CameraComponent()', 'Global has the getter in place'),
    'System.Boolean LLAS.SceneManager::get_IsTransition()':
        ('LLAS.SceneTransitionWorker/Phase LLAS.SceneManager::get_CurrentTransitionPhase()', 'the Japanese game has the getter in place'),
    'System.Void LLAS.Scene.Live.Components.LiveCoreCameraManager::Update()':
        (None, 'the Japanese game also passes the unused method argument to SetRenderTextures'),
    'System.Void LLAS.Scene.Live.Components.LiveCoreCamera::SetRenderTextures(UnityEngine.RenderTexture, UnityEngine.RenderTexture, '
    'UnityEngine.RenderTexture)':
        ('UnityEngine.Camera LLAS.Scene.Live.Components.LiveCoreCamera::get_Camera()', 'Global has the getter in place'),
}


class Translator:
    def __init__(self, gl, jp):
        self.gl, self.jp = gl, jp
        self.a, self.b = Reader(gl), Reader(jp)
        self.match = Match(self.a, self.b)
        self.raw = {gl.raw(i): i for i in range(gl.raw_types[0])}
        self.lists = None
        self.proofs = {}

    def code(self, va):
        """(address in the Japanese game, proof) of a function or of a place inside one."""
        start = self.gl.function(va)
        other, proof = self.match.function(start)
        reviewed = REVIEWED.get(self.a.names(start)[0]) if self.a.names(start) else None
        if not proof['same_code'] and reviewed:
            getter, reason = reviewed
            (ours, sites), (theirs, others) = self.calls(self.a, start, getter), self.calls(self.b, other, getter)
            need(ours == theirs and 'name' in proof['by'], f'{va:#x}: calls something else in the Japanese game')
            need(va == start or va in sites, f'{va:#x} is no call')
            return other if va == start else others[sites.index(va)], {
                'is': self.a.names(start)[0], 'by': ['name', 'the methods it calls'], 'same_code': False, 'difference': reason,
                'calls_named_alike': len(ours), **({'offset': va - start} if va != start else {})}
        need(proof['same_code'], f'{va:#x}: other code in the Japanese game')
        need(not proof['references_named_otherwise'], f'{va:#x}: refers to something else: {proof["references_named_otherwise"]}')
        need(len(proof['by']) > 1 or 'name' in proof['by'] or 'code' in proof['by'] or proof['callers_that_agree'] > 1,
             f'{va:#x}: one reason is not enough')
        names = self.a.names(start)
        proof = {'is': names[0] if names else 'native function without a name', **proof}
        del proof['references_named_otherwise']
        if len(names) > 1:
            proof['shared_with'] = len(names) - 1
        if not self.gl.branches.get(start):
            tables = [slot(image, at) for image, at in ((self.gl, start), (self.jp, other))]
            if tables[0]:
                need(tables[0] == tables[1], f'{va:#x}: {tables[1]} instead of {tables[0]}')
                proof['by'].append('C++ class table')
                proof['table'] = tables[0]
        proof['size'] = self.gl.bounds(start) - start
        proof['calls_and_jumps_to_it'] = [len(self.gl.branches.get(start, ())), len(self.jp.branches.get(other, ()))]
        if va != start:
            proof['offset'] = va - start
        return other + va - start, proof

    def calls(self, reader, start, without):
        """The methods a function calls, in order, and where."""
        rows = [(reader.names(at)[0], start + 4 * i) for i, kind, at in reader.normal(start)[1] if kind == 'call' and reader.names(at)]
        rows = [row for row in rows if row[0] != without]
        return [name for name, _ in rows], [at for _, at in rows]

    def data(self, va):
        """(address, proof) of a class, a usage cell or a place in a section only our own tools made."""
        if va in self.raw:
            name = self.gl.name(self.raw[va])
            need(self.gl.class_type(name) == va, f'{va:#x} is not the plain type of {name}')
            need(self.gl.shape(self.gl.find_type(name)) == self.jp.shape(self.jp.find_type(name)), f'{name} differs')
            return self.jp.class_type(name), {'is': 'class ' + name, 'by': ['name'], 'same_layout': True}
        if va in self.gl.cells:
            text = self.gl.usage_text(self.gl.cells[va])
            found = [cell for cell, source in self.jp.cells.items() if self.jp.usage_text(source) == text]
            need(len(found) == 1, f'{va:#x}: {len(found)} cells for {text}')
            return found[0], {'is': 'usage cell of ' + text, 'by': ['content']}
        for key, (start, size) in self.gl.sections.items():
            if key[1].startswith('__sifas') and start <= va < start + size:
                other, length = self.jp.sections[key]
                need(size == length, f'Section {key[1]} differs')
                return other + va - start, {'is': 'section ' + ','.join(key), 'by': ['name']}
        raise ValueError(f'{va:#x} is nothing known')

    def __call__(self, va):
        return self.code(va) if self.gl.executable(va) else self.data(va)

    def usage(self, index, cells):
        """The usage list that fills in the same things, and the function that asks for it."""
        wanted = sorted(self.gl.usage_list(index).values())
        found = [i for i in range(self.jp.usage_lists()) if abs(i - index) < 64 and sorted(self.jp.usage_list(i).values()) == wanted]
        users = [self.asks(self.a, index)] + [self.asks(self.b, i) for i in found]
        pairs = [i for i, user in zip(found, users[1:]) if user == users[0]]
        need(len(pairs) == 1 and users[0], f'Usage list {index}: {found} {users}')
        need(all(c in self.gl.usage_list(index) for c in cells), f'Usage list {index} lacks a pinned cell')
        return pairs[0], {'is': f'usage list of {users[0]}', 'by': ['content', 'function that asks for it'], 'entries': len(wanted)}

    def asks(self, reader, index):
        """The name of the function that loads this number from the constants for the metadata initializer."""
        if self.lists is None:
            self.lists = {}
        if reader not in self.lists:
            image, table = reader.image, {}
            at, size = image.sections['__TEXT', '__const']
            constants = memoryview(image.read(at, size // 4 * 4)).cast('I')
            for i, value in enumerate(constants):
                if 0 < value < image.usage_lists():
                    table.setdefault(value, set()).add(at + 4 * i)
            self.lists[reader] = table
        image, places = reader.image, self.lists[reader].get(index, set())
        if not hasattr(reader, 'pages'):
            reader.pages = page_users(image)
        for start in sorted({s for p in places for s in reader.pages.get(p & ~4095, ())}):
            names = reader.names(start)
            if names and any(kind == 'data' and at in places for _, kind, at in reader.normal(start)[1]):
                return names[0]
        return None


def slot(image, function):
    """'ClassName[n]' when the only pointer to a function is entry n of a C++ class table."""
    places = list(image.find(struct.pack('<Q', function)))
    if len(places) != 1:
        return None
    for i in range(1, 400):
        info = image.ptr(places[0] - 8 * i)
        if not image.executable(info) and image.mapped(info, 16) and image.mapped(image.ptr(info + 8)):
            name = image.text(image.ptr(info + 8))
            return f'{name}[{i - 1}]' if re.fullmatch(r'[\w]{3,80}', name) else None
        if not image.executable(info):
            return None
    return None


def page_users(image):
    """{4 KiB page of the constants: functions with an ADRP to it}."""
    first, size = image.sections['__TEXT', '__const']
    last, result = first + size, {}
    for start, end in image.code:
        at = image.offset(start)
        for i, word in enumerate(memoryview(image.data)[at:at + (end - start) // 4 * 4].cast('I')):
            if word & 0x9F000000 == 0x90000000:
                value = (word >> 5 & 0x7FFFF) << 2 | word >> 29 & 3
                page = (start + 4 * i & ~4095) + ((value - (1 << 21) if value >> 20 else value) << 12)
                if first - 4096 < page < last:
                    result.setdefault(page, set()).add(image.functions[bisect.bisect_right(image.functions, start + 4 * i) - 1])
    return result


def fnv1a(data):
    value = 0xCBF29CE484222325
    for byte in data:
        value = (value ^ byte) * 0x100000001B3 & (1 << 64) - 1
    return value


class Features:
    """SIFASFeatures.dylib: two builds of one source, with a symbol table."""

    def __init__(self, gl, jp):
        self.gl, self.jp = gl, jp
        self.a, self.b = [FeatureReader(m) for m in (gl, jp)]
        self.other = {}
        same, differ = [], []
        for name, start in self.a.symbols.items():
            if name.startswith('_OUTLINED_FUNCTION') or gl.bounds(start) is None:
                continue
            need(name in self.b.symbols, f'{name} is missing in the Japanese library')
            x, y = self.a.plain(start), self.b.plain(self.b.symbols[name])
            (same if x == y else differ).append(name)
        # The Japanese menu has no build number. Nothing else differs.
        need(differ == ['-[SIFASFeatures showSettings]'], f'The settings libraries differ in {differ}')
        self.proof = {'functions_with_the_same_code': len(same), 'other_code': {'-[SIFASFeatures showSettings]': 'no build number in the menu'}}

    def __call__(self, va):
        start = self.gl.function(va)
        name = next(n for n, at in self.a.symbols.items() if at == start and not n.startswith('_OUTLINED'))
        target = self.b.symbols[name]
        need(self.a.plain(start) == self.b.plain(target), f'{name} differs')
        # Outlining shifts the code by a word here and there: count the instructions of the plain form.
        steps = self.a.steps(start), self.b.steps(target)
        return steps[1][steps[0].index(va)], {'is': 'SIFASFeatures.dylib ' + name, 'by': ['name', 'code'], 'same_code': True,
                                              **({'offset': va - start} if va != start else {})}


class FeatureReader(Reader):
    def __init__(self, image):
        super().__init__(image)
        self.symbols = {name: va for name, va in image.symbols.items() if image.executable(va)}
        self.outlined = {va for name, va in self.symbols.items() if name.startswith('_OUTLINED_FUNCTION')}
        self.by_address = {va: name for name, va in sorted(self.symbols.items(), reverse=True)}

    def names(self, code):
        return (self.by_address[code],) if code in self.by_address else ()

    def walk(self, start):
        """(address, token) of a function with the compiler's outlined pieces put back in place."""
        tokens, references = self.normal(start)
        named = {}
        for i, kind, va in references:
            if kind == 'call':
                named[i] = ('call', self.by_address.get(va) or self.stub(va), va)
            else:
                named[i] = ('data', self.data(va) if self.image.mapped(va) else None, va)
        for i, token in enumerate(tokens):
            at = start + 4 * i
            what = named.get(i)
            if what and what[0] == 'call' and what[2] in self.outlined:
                for _, inner in self.walk(what[2]):
                    if inner != 0xD65F03C0:
                        yield at, inner
            elif isinstance(token, tuple) and token[0] == 'b' and token[2] != 'out':
                yield at, ('b', token[1])
            elif isinstance(token, int) and (token & 0xFF000000 == 0x54000000 or token & 0x7C000000 == 0x34000000):
                yield at, token & 0xFF00001F                          # the distance counts outlined words
            elif what and what[0] == 'call':
                yield at, ('call', what[1])
            elif what:
                yield at, (*token, what[1])
            else:
                yield at, token

    def plain(self, start):
        return [token for _, token in self.walk(start)]

    def steps(self, start):
        return [at for at, _ in self.walk(start)]

    def stub(self, va):
        """The imported function behind a stub."""
        at, size = self.image.sections['__TEXT', '__stubs']
        return 'stub ' + str((va - at) // 12) if at <= va < at + size else None


def start_gate(translate, text):
    """SIFASProfile.h: UnityAppController.startUnity:, which the unified app holds back until its server is ready."""
    rows = [(row[0], *(bytes(int(b, 16) for b in part.split(',')) for part in (row[1], row[3])), int(row[2], 16)) for row in
            re.findall(r'\{"(\w+)", \{([^}]*)\},\s*(0x\w+), \{([^}]*)\}\}', text)]
    need([row[0] for row in rows] == ['global', 'jp'], 'SIFASProfile.h')
    (_, uuid, code, start), (_, other_uuid, other_code, other) = rows
    va, proof = translate(translate.gl.base + start)
    need(proof['is'] == '-[UnityAppController startUnity:]' and va == translate.jp.base + other, 'startUnity: is elsewhere')
    for image, own, first, at in ((translate.gl, uuid, code, start), (translate.jp, other_uuid, other_code, other)):
        need(image.uuid == own.hex() and image.read(image.base + at, len(first)) == first, 'SIFASProfile.h is of another game')
    return {'startUnity': {**proof, 'GL': hex(translate.gl.base + start), 'JP': hex(va)}}


def pins(translate, features, text):
    """SIFASMVRegionPins.h for the Japanese game."""
    gl, jp, out, proofs, values = translate.gl, translate.jp, [], {}, {}
    hexes = lambda data: ','.join('0x%02x' % byte for byte in data)
    lines = text.split('\n')
    for i, line in enumerate(lines):
        row = re.match(r'constexpr (\w+) (k\w+)(?:\[\])?=(.*?);', line)
        code = re.match(r'(#define \w+ )((?:0x\w\w,?)+|"[0-9a-f]+")(?: // code at (k\w+))?$', line)
        block = re.match(r' *X\((0x[0-9a-f]+), (.*?)\)( \\)?$', line)
        if block:
            va, words = int(block[1], 16), [int(w, 16) for w in block[2].split(', ')]
            need(gl.unpack(f'<{len(words)}I', va) == tuple(words), f'{va:#x}: other code in the Global game')
            other, proof = translate(va)
            proofs[f'macRender+{va:#x}'] = {**proof, 'GL': hex(va), 'JP': hex(other)}
            line = f'    X({other:#x}, {", ".join("0x%08x" % w for w in jp.unpack(f"<{len(words)}I", other))}){block[3] or ""}'
        elif code:
            text_form = code[2].startswith('"')
            data = bytes.fromhex(code[2].strip('"')) if text_form else bytes(int(b, 16) for b in code[2].split(','))
            if code[3]:
                x, y = values[code[3]]
                need(gl.read(x, len(data)) == data, f'{code[3]}: other code')
                other = jp.read(y, len(data))
                line = code[1] + (f'"{other.hex()}"' if text_form else hexes(other)) + ' // code at ' + code[3]
            else:
                need(data.hex() == features.gl.uuid, 'Another settings library')
                line = code[1] + hexes(bytes.fromhex(features.jp.uuid))
        elif row:
            kind, name, value = row.groups()
            at = re.search(r'// code at (k\w+)', line)
            if at:
                x, y = values[at[1]]
                own, theirs = (features.gl, features.jp) if at[1].startswith('kFeature') else (gl, jp)
                need(own.unpack('<I', x)[0] == int(value, 16), f'{name}: other code')
                new = '0x%08x' % theirs.unpack('<I', y)[0]
            elif name == 'kSIFASMVRegion':
                new = '2'
            elif name.startswith('kFeatureText'):
                own = [(m.sections['__TEXT', '__text'], m) for m in (features.gl, features.jp)]
                read = {'Address': lambda s, m: s[0], 'Size': lambda s, m: s[1], 'FNV1a': lambda s, m: fnv1a(m.read(*s))}[name[12:]]
                need(read(*own[0]) == int(value.removesuffix('ULL'), 16), name)
                new = ('%#x' % read(*own[1])) + ('ULL' if value.endswith('ULL') else '')
            elif kind == 'uint32_t':
                cells = [values[n][0] for n in re.findall(r'constexpr uintptr_t (kQueue\w+)=', text)
                         if n in values and values[n][0] in gl.usage_list(int(value))]
                other, proof = translate.usage(int(value), cells)
                proofs[name], new = {**proof, 'GL': int(value), 'JP': other}, str(other)
            else:
                va = int(value, 16)
                other, proof = features(va) if name.startswith('kFeature') else translate(va)
                values[name] = va, other
                proofs[name], new = {**proof, 'GL': hex(va), 'JP': hex(other)}, hex(other)
            line = line.replace('=' + value + ';', '=' + new + ';')
        else:
            need(not re.search(r'0x1[0-9a-f]{8}\b', line), 'Line not understood: ' + line)
            line = line.replace('"GL', '"JP')
        out.append(line)
    result = '\n'.join(out)
    a, b = '// Every address', '#include <cstddef>'
    return (result[:result.index(a)] + '// Written by ios/build/region_pins.py from SIFASMVRegionPins.h for the pinned Japanese 3.12.0 game; do not edit.\n'
            '// region_pins.json says what each line is and why it is the counterpart.\n' + result[result.index(b):], proofs)


def hooks(translate, profile):
    """mv_export_profile.json: the entry points the packager patches."""
    layout, rows, proofs = mv_export_patch.JP_LAYOUT, [], {}
    gl, jp = translate.gl, translate.jp
    for index, hook in enumerate(profile['hooks']):
        va, proof = translate(hook['va'])
        need('offset' not in proof, 'A hook starts inside a function')
        need(len(jp.by_address.get(va, ())) <= 1 and len(jp.closed[1].get(va, ())) == 0, f'{hook["key"]} shares its code')
        first, = jp.unpack('<I', va)
        if hook['key'] == 'musicUpdate':
            need(branch(va, first) == layout.tail_branch == translate(branch(hook['va'], hook['first_instruction']))[0], 'Tail of Music.Update')
        else:
            need(first == hook['first_instruction'], f'{hook["key"]} starts with another instruction')
        rows.append({**hook, 'va': va, 'first32hex': jp.read(va, 32).hex(), 'first_instruction': first, 'preferred_rva': va - jp.base,
                     'patched_first_word': mv_export_patch.branch(va, layout.rx + 64 * index),
                     'shim_preferred_rva': layout.rx + 64 * index - jp.base, 'trampoline_preferred_rva': layout.rx + 64 * index + 16 - jp.base,
                     'callback_slot_preferred_rva': layout.rw + mv_export_patch.CALLBACK_OFFSET + 8 * index - jp.base})
        proofs[hook['key']] = {**proof, 'GL': hex(hook['va']), 'JP': hex(va)}
        need(gl.read(hook['va'], 32).hex() == hook['first32hex'], f'{hook["key"]}: other code in the Global game')
    need((layout.source_sha, layout.uuid.hex()) == (jp.sha256, jp.uuid), 'mv_export_patch.py describes another Japanese game')
    return {**profile, 'source_main_sha256': jp.sha256, 'source_uuid': jp.uuid, 'hooks': rows}, proofs


def static_profile(translate, profile):
    """SIFASMVStaticProfile.json: typed calls, fields and classes, with this image's own metadata numbers."""
    gl, jp, proofs = translate.gl, translate.jp, {}
    need((profile['image_sha256'], profile['metadata_sha256']) == (gl.sha256, gl.metadata_sha256), 'The Global profile is of another game')

    def move(row, key):
        va, proof = translate(int(row['va'], 16))
        need(gl.read(int(row['va'], 16), 32).hex() == row['first32hex'], f'{key}: other code in the Global game')
        proofs[key] = {**proof, 'GL': row['va'], 'JP': hex(va)}
        return {**row, 'va': hex(va), 'first32hex': jp.read(va, 32).hex()}

    def full(row):
        """The nested classes of the profile carry their short name."""
        found = [t for t in jp.types if (t['name'] if t['declaring'] >= 0 else jp.full(t)) == row]
        return found

    methods = {}
    for key, row in profile['methods'].items():
        new = move(row, key)
        va = int(new['va'], 16)
        source = gl.methods[row['metadata_index']]
        found = jp.by_label.get(gl.label(source), [])
        need(len(found) == 1, f'{key}: {len(found)} methods of that signature')
        new['metadata_index'] = found[0]['index']
        if 'parameter_type_indices' in row:
            need(jp.address(found[0]) == va, f'{key}: the method table names another address')
            new['parameter_type_indices'] = [struct.unpack_from('<iii', jp.metadata, jp.h[22] + 12 * (found[0]['first'] + i))[2]
                                             for i in range(found[0]['params'])]
        if 'method_info_cell_va' in row:
            old = gl.spec_label(row['method_spec_index'])
            need(jp.closed[0].get(old) == va, f'{key}: the closed method is elsewhere')
            specs = [i for i in range(jp.method_specs[0]) if jp.unpack('<i', jp.method_specs[1] + 12 * i)[0] == found[0]['index'] and
                     jp.spec_label(i) == old]
            need(len(specs) == 1, f'{key}: method spec')
            cell = translate(int(row['method_info_cell_va'], 16))[0]
            lists = [i for i in range(jp.usage_lists()) if cell in jp_cells(jp, i)]
            need(len(lists) == len(row['method_info_usage_lists']), f'{key}: usage lists')
            invokers = [x for s, _, x in struct.iter_unpack('<iii', jp.read(jp.generic_methods[1], 12 * jp.generic_methods[0])) if s == specs[0]]
            new.update(method_spec_index=specs[0], method_info_cell_va=hex(cell), method_info_usage_lists=lists, invoker_index=invokers[0])
        if 'unboxed_call_va' in row:
            body, proof = translate(int(row['unboxed_call_va'], 16))
            proofs[key + ', unboxed'] = {**proof, 'GL': row['unboxed_call_va'], 'JP': hex(body)}
            need(branch(va + 4, jp.unpack('<I', va + 4)[0]) == body and jp.unpack('<I', va)[0] == 0x91004000, 'JobHandle adjustor')
            calls = []
            for call in row['original_member_unboxed_calls']:
                at = translate(int(call['va'], 16))[0]
                word, = jp.unpack('<I', at)
                need(branch(at, word) == body, 'Original JobHandle call')
                calls.append({'va': hex(at), 'instruction': hex(word)})
            new.update(unboxed_call_va=hex(body), unboxed_first32hex=jp.read(body, 32).hex(), original_member_unboxed_calls=calls)
        methods[key] = new
    native = {}
    for key, row in profile['native'].items():
        native[key] = new = move(row, 'native ' + key)
        for name in [n for n in row if n.endswith('_va')]:
            at = translate(int(row[name], 16))[0]
            word = name.removesuffix('va') + 'word'
            new[name], new[word] = hex(at), hex(jp.unpack('<I', at)[0])
            need(word != 'command_buffer_call_word' or branch(at, int(new[word], 16)) == int(new['va'], 16), 'List.Add call')
            need(word == 'command_buffer_call_word' or new[word] == row[word], 'List layout')
    classes = {}
    for name, row in profile['classes'].items():
        t = jp.types[jp.type_at(translate(int(row['raw_type_va'], 16))[0])[0] & 0xFFFFFFFF]
        size = jp.size(t)
        need((size[0], size[1]) == (row['instance_size'], row['native_size']), f'{name}: size')
        classes[name] = {**row, 'type_index': t['index'], 'il2cpp_type_index': t['type'], 'raw_type_va': hex(jp.raw(t['type']))}
        proofs['class ' + name] = {'is': 'class ' + jp.full(t), 'by': ['name'], 'same_layout': True, 'GL': row['raw_type_va'], 'JP': classes[name]['raw_type_va']}
    fields = {}
    for key, row in profile['fields'].items():
        owner = jp.types[classes[row['ownerFullName']]['type_index']] if row['ownerFullName'] in classes else jp.find_type(row['ownerFullName'])
        found = [f for f in jp.fields_of(owner) if f['name'] == row['field_name'] and not f['static']]
        # Open generic classes have no offsets; the profile proves those of List<T> from the camera's own List.Add call.
        need(len(found) == 1 and found[0]['offset'] in (row['offset'], row.get('metadata_open_generic_offset')), f'{key}: field')
        fields[key] = {**row, 'metadata_index': found[0]['index'],
                       'type_index': struct.unpack_from('<iii', jp.metadata, jp.h[24] + 12 * found[0]['index'])[1]}
    registrations = {'types': jp.raw_types, 'field_offsets': jp.field_offsets, 'type_sizes': jp.type_sizes}
    return {**profile, 'image_sha256': jp.sha256, 'metadata_sha256': jp.metadata_sha256, 'registration_va': hex(jp.metadata_registration),
            'method_pointer_table_va': hex(jp.method_pointers[1]),
            'registrations': {name: {'count': n, 'pointer': hex(at)} for name, (n, at) in registrations.items()},
            'native': native, 'methods': methods, 'fields': fields, 'classes': classes}, proofs


def sifac(translate):
    """The renderer's calls. build_bindings.py finds them by name; here the code has to be the same as well."""
    folder, proofs = CLIENT / 'ci/sifas_mv_export/sifac/render', {}
    ours, theirs = [json.loads((folder / name).read_text()) for name in ('sifac_ios_profile.json', 'sifac_ios_profile_jp.json')]
    need(ours['image_sha256'] == translate.gl.sha256 and theirs['image_sha256'] == translate.jp.sha256, 'SIFAC profiles are of other games')
    without = lambda row: {k: v for k, v in row.items() if k not in ('va', 'first32hex', 'metadata_index')}
    need([without(m) for m in ours['methods']] == [without(m) for m in theirs['methods']] and ours['fields'] == theirs['fields'] and
         ours['missing'] == theirs['missing'] and ours['list'] == theirs['list'], 'The renderer asks for something the Japanese game lacks')
    sizes = lambda rows: {name: (row['value_size'], row['instance_size']) for name, row in rows.items()}
    need(sizes(ours['classes']) == sizes(theirs['classes']), 'SIFAC class sizes differ')
    for x, y in zip(ours['methods'], theirs['methods']):
        va, proof = translate(int(x['va'], 16))
        need(va == int(y['va'], 16), f'{x["owner"]}.{x["name"]}: the name leads to {y["va"]}, the code to {va:#x}')
        proofs[f'{x["owner"]}.{x["name"]}({", ".join(x["parameter_types"])})'] = {**proof, 'GL': x['va'], 'JP': y['va']}
    return proofs, list(ours['classes'])


def report_text(report):
    """One line for each pin."""
    parts = []
    for name, rows in report.items():
        lines = ',\n'.join(f'  {json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}' for k, v in rows.items())
        parts.append(f' {json.dumps(name)}: {{\n{lines}\n }}')
    return '{\n' + ',\n'.join(parts) + '\n}\n'


def jp_cells(image, index):
    start, count = struct.unpack_from('<II', image.metadata, image.h[48] + 8 * index)
    rows = struct.iter_unpack('<II', image.metadata[image.h[50] + 8 * start:image.h[50] + 8 * (start + count)])
    return {image.ptr(image.metadata_usages[1] + 8 * destination) for destination, _ in rows}


def layouts(gl, jp, names):
    """Every class whose fields or values the sources use has the same shape in both games."""
    a, b = {}, {}
    for image, table in ((gl, a), (jp, b)):
        for t in image.types:
            table.setdefault(image.full(t), []).append(image.shape(t))
    differ = sorted(n for n in a.keys() | b.keys() if a.get(n) != b.get(n))
    unknown = [n for n in names if n not in a]
    need(not unknown, f'No such class: {unknown}')
    need(not set(names) & set(differ), f'Classes in use differ: {set(names) & set(differ)}')
    return {'classes': len(gl.types), 'classes_that_differ': differ, 'classes_in_use': len(set(names))}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--gl', type=Path, required=True)
    parser.add_argument('--jp', type=Path, required=True)
    parser.add_argument('--check', action='store_true')
    args = parser.parse_args()
    (gl, gl_features), (jp, jp_features) = from_ipa(args.gl), from_ipa(args.jp)
    for image, layout in ((gl, mv_export_patch.GL_LAYOUT), (jp, mv_export_patch.JP_LAYOUT)):
        need((image.sha256, image.uuid) == (layout.source_sha, layout.uuid.hex()), 'Not the pinned game')
    translate, features = Translator(gl, jp), Features(gl_features, jp_features)
    home = FOLDERS[0]
    header, pin_proofs = pins(translate, features, (home / 'native/SIFASMVRegionPins.h').read_text())
    pin_proofs = start_gate(translate, (home / 'native/SIFASProfile.h').read_text()) | pin_proofs
    patch, hook_proofs = hooks(translate, json.loads((home / 'build/mv_export_profile.json').read_text()))
    static, static_proofs = static_profile(translate, json.loads((home / 'native/SIFASMVStaticProfile.json').read_text()))
    sifac_proofs, sifac_classes = sifac(translate)
    owners = [p['is'].removeprefix('class ') for p in static_proofs.values() if p['is'].startswith('class ')]
    report = {'GL': {'main': gl.sha256, 'metadata': gl.metadata_sha256, 'features': gl_features.sha256},
              'JP': {'main': jp.sha256, 'metadata': jp.metadata_sha256, 'features': jp_features.sha256},
              'layouts': layouts(gl, jp, READ_DIRECTLY + owners + sifac_classes), 'features': features.proof,
              'hooks': hook_proofs, 'pins': pin_proofs, 'static_profile': static_proofs, 'sifac': sifac_proofs}
    files = {'native/SIFASMVRegionPinsJP.h': header, 'build/mv_export_profile_JP.json': json.dumps(patch, indent=2) + '\n',
             'native/SIFASMVStaticProfileJP.json': json.dumps(static, indent=2) + '\n',
             'build/region_pins.json': report_text(report)}
    print(json.dumps({k: len(v) for k, v in report.items() if k in ('hooks', 'pins', 'static_profile', 'sifac')} | {'classes_that_differ': len(report['layouts']['classes_that_differ'])}))
    wrong = []
    for folder in FOLDERS:
        for name, text in files.items():
            if folder != home and name == 'build/region_pins.json':
                continue
            if args.check:
                wrong += [] if (folder / name).is_file() and (folder / name).read_text() == text else [str(folder / name)]
            else:
                (folder / name).write_text(text)
    if wrong:
        raise SystemExit('Not what the two games give: ' + ', '.join(wrong))


if __name__ == '__main__':
    main()
