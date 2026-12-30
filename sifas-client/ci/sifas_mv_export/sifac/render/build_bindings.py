#!/usr/bin/env python3
"""Pin every game method, field and class the shared D88 renderer asks for.

The D88 sources look their API up by name through il2cpp, which the iOS image
does not export. The requests are read from those sources, resolved against the
metadata of the pinned image, and written as typed calls.

    python3 -I build_bindings.py --ipa <GL 3.12.0 IPA>
    python3 -I build_bindings.py --ipa <JP 3.12.0 IPA> --region JP
    python3 -I build_bindings.py --list        # the requests, without an image
"""
import argparse
import hashlib
import importlib.util
import json
from pathlib import Path
import re
import struct
import zipfile

HERE = Path(__file__).resolve().parent
CLIENT = HERE.parents[3]
SOURCES = ('sifac_engine.inc', 'sifac_render.inc', 'sifac_fabric.h', 'sifac_eyes.h', 'sifac_panels.h', 'sifac_stage_choice.h', 'sifac_costume.h', 'd88/*.h', 'd88/*.inc')
# Bindings, profile, the original client's profile and its patched entry points, by region.
FILES = {'GL': (HERE / 'sifac_ios_bindings.inc', HERE / 'sifac_ios_profile.json', 'SIFASMVStaticProfile.json', 'mv_export_profile.json'),
         'JP': (HERE / 'sifac_ios_bindings_jp.inc', HERE / 'sifac_ios_profile_jp.json', 'SIFASMVStaticProfileJP.json', 'mv_export_profile_JP.json')}
LITERAL = r'"((?:[^"\\]|\\.)*)"'

SCALARS = {'System.Void': ('void', 0), 'System.Boolean': ('uint8_t', 1), 'System.Byte': ('uint8_t', 1), 'System.Int32': ('int32_t', 4),
           'System.Single': ('float', 4), 'System.Double': ('double', 8), 'System.IntPtr': ('uintptr_t', 8)}
# C++ types of sifac_engine.inc. Every member is a Single, so the AAPCS64 passes
# up to four in registers and Matrix4x4 through memory, as in the game's own calls.
FLOATS = {'UnityEngine.Vector2': 2, 'UnityEngine.Vector3': 3, 'UnityEngine.Vector4': 4, 'UnityEngine.Quaternion': 4,
          'UnityEngine.Color': 4, 'UnityEngine.Rect': 4, 'UnityEngine.Matrix4x4': 16}
OPAQUE = {'UnityEngine.Rendering.RenderTargetIdentifier': ('RenderTargetIdentifier', 40),
          'System.RuntimeTypeHandle': ('uintptr_t', 8)}
# A direct call skips il2cpp's class initializer. These owners have one, and none
# of the listed methods reads what it sets.
CCTORS = {
    'LLAS.PopupManager': ({'get_Instance'}, 'checks class initialization before reading the singleton in GL and JP'),
    'DotUnder.LocalStorage': ({'HasKey', 'SetInt', 'Save'}, 'HasKey forwards to PlayerPrefs; SetInt and Save initialize the class'),
    'LLAS.DM.Dbapi.LiveMvMaster': ({'Get'}, 'initializes its own class'),
    'System.Type': ({'GetTypeFromHandle'}, 'the engine creates System.Type before any scene'),
    'System.Runtime.InteropServices.Marshal': ({'PtrToStringAnsi'}, 'a jump to the internal call'),
    'System.Runtime.Serialization.FormatterServices': ({'GetUninitializedObject'}, 'initializes its own class'),
    'UnityEngine.Object': ({'op_Implicit', 'Destroy', 'Instantiate', 'FindObjectsOfType'}, 'only OffsetOfInstanceIDInCPlusPlusObject'),
    'UnityEngine.Graphics': ({'ExecuteCommandBuffer'}, 'only kMaxDrawMeshInstanceCount'),
    'LLAS.DM.Dbapi.Live3dAssetMaster': ({'Get'}, 'initializes its own class'),
    'LLAS.DM.Dbapi.LiveStageMaster': ({'Get'}, 'initializes its own class'),
}

# Enum values the sources spell as numbers.
ENUMS = {('LLAS.DM.Dbapi.LiveQualityMode', 'Max3d'): 10,
         ('UnityEngine.FilterMode', 'Bilinear'): 1, ('UnityEngine.FilterMode', 'Trilinear'): 2,
         **{('LLAS.Utils.MSAAUtility/MSAALevel', k): v for k, v in [('Off', 1), ('Level2', 2), ('Level4', 4), ('Level8', 8)]},
         ('UnityEngine.Rendering.GraphicsDeviceType', 'OpenGLES3'): 11,
         ('UnityEngine.Rendering.GraphicsDeviceType', 'Metal'): 16,
         ('LLAS.DM.Dbapi.SceneId', 'LiveMusicSelect'): 0x14,
         ('LLAS.DM.Dbapi.SceneId', 'LiveMvDeckSelect'): 0x22,
         ('LLAS.DM.Dbapi.SceneId', 'Home'): 12,
         ('LLAS.DM.Dbapi.SceneId', 'LiveMv'): 35,
         ('LLAS.Components.Navi.NaviSceneControllerAction/NaviActionStates', 'Idle'): 2,
         ('LLAS.Components.Navi.NaviSceneControllerAction/NaviActionStates', 'IdleAction'): 3,
         ('LLAS.Components.Timeline.MemberGazeClip/GazingTarget', 'None'): 0,
         ('LLAS.Components.Timeline.MemberGazeClip/GazingTarget', 'Camera'): 21,
         **{('LLAS.Components.Timeline.MemberGazeClip/GazingTarget', f'Member{i}'): i for i in range(1, 10)}}


def strip_comments(text):
    keep = lambda match: match[0] if match[0][0] in '"\'' else re.sub(r'[^\n]', ' ', match[0])
    return re.sub(r'"(?:[^"\\\n]|\\.)*"|\'(?:[^\'\\\n]|\\.)*\'|//[^\n]*|/\*.*?\*/', keep, text, flags=re.S)


def arguments(text, start):
    """The arguments of the call whose opening parenthesis is at start."""
    result, depth, at, quoted, i = [], 0, start + 1, False, start
    while True:
        c = text[i]
        if quoted:
            i += c == '\\'
            quoted = text[i] != '"' or c == '\\'
        elif c == '"':
            quoted = True
        elif c in '([{':
            depth += 1
        elif c in ')]}':
            depth -= 1
            if not depth:
                result.append(text[at:i].strip())
                return result
        elif c == ',' and depth == 1:
            result.append(text[at:i].strip())
            at = i + 1
        i += 1


class Source:
    def __init__(self, path):
        self.path, self.text = path, strip_comments(path.read_text())
        self.requests, self.classes = [], set()

    def fail(self, at, what):
        raise SystemExit(f'{self.path.name}:{self.text.count(chr(10), 0, at) + 1}: {what}')

    def before(self, pattern, at):
        found = None
        for found in re.finditer(pattern, self.text[:at]):
            pass
        return found

    def owner(self, text, at):
        direct = re.fullmatch(r'klass\(\s*' + LITERAL + r'\s*,\s*' + LITERAL + r'\s*\)', text)
        if direct:
            return '.'.join(part for part in direct.groups() if part)
        short = re.fullmatch(r'(\w+)\(\s*' + LITERAL + r'\s*\)', text)
        if short:
            space = self.before(r'\b' + short[1] + r'\s*=\s*\[\]\s*\(\s*const char\s*\*\s*(\w+)\s*\)\s*\{\s*return klass\(\s*' +
                                LITERAL + r'\s*,\s*\1\s*\);\s*\}', at)
            if space:
                return space[2] + '.' + short[2]
        elif re.fullmatch(r'[\w.]+', text):
            assigned = self.before(r'(?<![\w.])' + re.escape(text) + r'\s*=\s*(?=\w+\()', at)
            if assigned:
                name = re.match(r'\w+\([^()]*\)', self.text[assigned.end():])
                if name:
                    return self.owner(name[0], assigned.start())
        self.fail(at, 'unknown class ' + text)

    def strings(self, text, at):
        """The type names an array variable, or one element of it, holds."""
        name = re.fullmatch(r'(\w+)(?:\[(\d+)\])?', text)
        found = name and self.before(r'\*\s*' + name[1] + r'\s*\[\]\s*=\s*\{([^{}]*)\}', at)
        if not found:
            self.fail(at, 'unknown type list ' + text)
        values = [self.string(part.strip(), found.start())[0] for part in found[1].split(',')]
        return values if name[2] is None else values[int(name[2])]

    def string(self, text, at):
        if re.fullmatch(LITERAL, text):
            return [text[1:-1]]
        choice = re.fullmatch(r'\w+\s*\?\s*' + LITERAL + r'\s*:\s*' + LITERAL, text)
        if choice:
            return list(choice.groups())
        if re.fullmatch(r'\w+\[\d+\]', text):
            return [self.strings(text, at)]
        single = self.before(r'const char\s*\*\s*' + re.escape(text) + r'\s*=\s*' + LITERAL, at)
        if not single:
            self.fail(at, 'unknown name ' + text)
        return [single[1]]

    def read(self):
        text = self.text
        for match in re.finditer(r'\b(\w+)\(\s*' + LITERAL + r'(?:\s*,\s*' + LITERAL + r')?\s*\)', text):
            if match[1] == 'klass' or self.before(r'\b' + match[1] + r'\s*=\s*\[\]\s*\([^)]*\)\s*\{\s*return klass\(', match.start()):
                self.classes.add(self.owner(match[0], match.start()))
        # android_hand_fan.h: array(out, namespace, class, count, ...) looks its class up itself.
        helper = re.search(r'bool array\([^)]*\)\s*\{\s*auto cls=klass\(ns,name\)', text)
        for match in re.finditer(r'(?<![\w.])array\(\s*\w+\s*,\s*' + LITERAL + r'\s*,\s*' + LITERAL, text):
            self.classes.add('.'.join(match.groups()))
        for match in re.finditer(r'klass\(\s*(?!")', text):
            wrapper = re.search(r'\[\]\s*\([^)]*\)\s*\{\s*return $', text[:match.start()])
            if not (wrapper or helper and helper.start() < match.start() < helper.end() or text[:match.start()].endswith('*')):
                self.fail(match.start(), 'class looked up by a variable name')
        for match in re.finditer(r'(?<![\w.])(method|field|setter)\(', text):
            at = match.start()
            if re.search(r'(?:bool|\bnew|~)\s*$', text[:at]):
                continue
            a = arguments(text, match.end() - 1)
            if match[1] == 'setter':
                # android_hand_fan.h: setter(out, class, name, types) is a void call of one argument.
                a = [a[0], a[1], a[2], 'false', '"System.Void"', '1', a[3]]
            if a[:2] == ['&out', 'c']:
                continue  # the body of setter
            if len(a) < 5 or not a[0].startswith('&') and match[1] != 'setter':
                self.fail(at, 'unknown request ' + ', '.join(a))
            if match[1] == 'field':
                if self.path.name == 'android_mv_source_diffusion.h' and a[1] == 'type' and a[0] in ('&api.list_items', '&api.list_size'):
                    continue  # stock_buffer's List<CommandBuffer>: see lists() below
                size = 8 if a[4] == 'sizeof(uintptr_t)' else int(a[4])
                kind = None if a[3] == 'nullptr' else self.string(a[3], at)[0]
                self.requests.append(('field', self.owner(a[1], at), self.string(a[2], at)[0], kind, size, at))
                continue
            count = int(a[5])
            types = tuple(self.strings(a[6], at)[:count]) if count else ()
            if len(types) != count:
                self.fail(at, 'short type list ' + a[6])
            for name in self.string(a[2], at):
                self.requests.append(('method', self.owner(a[1], at), name, a[3] == 'true',
                                      self.string(a[4], at)[0], types, at))
        return self


def requests():
    methods, fields, classes, sites = {}, {}, set(), 0
    for pattern in SOURCES:
        for path in sorted(HERE.glob(pattern)):
            if path in (files[0] for files in FILES.values()):
                continue
            source = Source(path).read()
            classes |= source.classes
            for request in source.requests:
                used = (methods if request[0] == 'method' else fields).setdefault(request[1:-1], [])
                if path.name not in used:
                    used.append(path.name)
                sites += 1
    return methods, fields, classes, sites


def registry(image, metadata):
    def load(name):
        spec = importlib.util.spec_from_file_location(name, CLIENT / f'ios/build/{name}.py')
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module
    module, found = load('generate_mv_static_bindings'), load('region_image').Image(image, metadata)

    class Registry(module.Registry):
        METHOD_POINTERS, REGISTRATION, CODE_REGISTRATION = found.method_pointers[1], found.metadata_registration, found.code_registration

    r = Registry(image, metadata)
    # A nested class has no namespace and shares its short name with others: call it Outer/Name.
    outers = {}
    for kind in r.types:
        declaring = struct.unpack_from('<i', metadata, r.h[40] + 100 * kind['index'] + 16)[0]
        if declaring >= 0:
            outers[kind['index']] = r.types[r.unpack('<Q', r.raw(declaring))[0] & 0xffffffff]
    short = {kind['index']: kind['name'] for kind in r.types}
    for index in outers:
        kind, name = r.types[index], short[index]
        while kind['index'] in outers:
            kind = outers[kind['index']]
            name = f"{short[kind['index']]}/{name}"
        r.types[index].update(namespace=kind['namespace'], name=name)
    r.by_name = {r.full(kind): kind for kind in r.types}
    r.cache_names.clear()
    return r, module


class Types:
    def __init__(self, r):
        self.r = r

    def field_types(self, name):
        t = self.r.by_name[name]
        result = []
        for index in range(t['fieldstart'], t['fieldstart'] + t['fieldcount']):
            kind = struct.unpack_from('<iii', self.r.metadata, self.r.h[24] + index * 12)[1]
            if not self.r.unpack('<QI', self.r.raw(kind))[1] & 0x10:  # not static
                result.append(self.r.typename(kind))
        return result

    def cpp(self, name):
        """(C++ type, size, whether it is a managed reference)."""
        if name.endswith('&'):
            return 'void *', 8, False
        if name in SCALARS:
            return *SCALARS[name], False
        row = self.r.class_row(self.r.by_name[name]) if name in self.r.by_name else None
        if not row or row['value_size'] is None:
            return 'void *', 8, True
        if name in FLOATS:
            if row['value_size'] != 4 * FLOATS[name] or self.field_types(name) != ['System.Single'] * FLOATS[name]:
                raise SystemExit('Unexpected layout: ' + name)
            return f'Floats<{FLOATS[name]}>', row['value_size'], False
        if name in OPAQUE:
            if row['value_size'] != OPAQUE[name][1]:
                raise SystemExit('Unexpected size: ' + name)
            return *OPAQUE[name], False
        if row['parent'] == 'System.Enum' and self.field_types(name) == ['System.Int32']:
            return 'int32_t', 4, False
        raise SystemExit('Unsupported value type ' + name)


def overrides(r, owner, row):
    """Classes below owner that redefine a virtual method. The D88 runtime_invoke does not dispatch either."""
    if not r.methods[row['metadata_index']]['flags'] & 0x40:
        return []
    found = []
    for t in r.types:
        parent, seen = t, 0
        while parent['parent'] >= 0 and seen < 32:
            name = r.typename(parent['parent'])
            if name == owner:
                for index in range(t['methodstart'], t['methodstart'] + t['methodcount']):
                    if r.methods[index]['name'] == row['method_name'] and r.methods[index]['params'] == len(row['parameter_types']):
                        found.append(r.full(t))
                break
            parent, seen = r.by_name.get(name, {'parent': -1}), seen + 1
    return sorted(set(found))


def enum_value(r, owner, name):
    """An Int32 enum member's literal, from the metadata's field default table."""
    kind = r.by_name[owner]
    for index in range(kind['fieldstart'], kind['fieldstart'] + kind['fieldcount']):
        if r.s(struct.unpack_from('<i', r.metadata, r.h[24] + index * 12)[0]) == name:
            for at in range(r.h[16], r.h[16] + r.h[17], 12):
                field, _, data = struct.unpack_from('<iii', r.metadata, at)
                if field == index:
                    return struct.unpack_from('<i', r.metadata, r.h[18] + data)[0]
    raise SystemExit(f'No literal {owner}.{name}')


def texture_sampler(image, region, cached_ptr):
    """Confirm the native Texture sampler against the pinned arm64 player.

    Neither game retains Texture.set_anisoLevel in its managed API. Use
    the engine's own native setter only if the serializer, both getters
    and the filter setter independently agree on the sampler layout.
    """
    registration, serializer = {'GL': (0xa95c50, 0x8e1f34), 'JP': (0xa93f20, 0x8e0260)}[region]

    def check(ok):
        if not ok:
            raise ValueError(f'{region}: Unity Texture sampler layout changed')

    def word(pc):
        return struct.unpack_from('<I', image, pc)[0]

    def signed(value, bits):
        sign = 1 << (bits - 1)
        return (value ^ sign) - sign

    def adr(pc, reg, page=False):
        op = word(pc)
        check(op & 0x9f00001f == (0x90000000 if page else 0x10000000) | reg)
        delta = signed(((op >> 5 & 0x7ffff) << 2) | (op >> 29 & 3), 21)
        return (pc & ~4095) + 4096 * delta if page else pc + delta

    def name(pc, reg, expected):
        add = word(pc + 4)
        check(add & 0xffc003ff == 0x91000000 | (reg << 5) | reg)
        start = adr(pc, reg, True) + ((add >> 10) & 4095)
        check(image.startswith(expected + b'\0', start))

    def branch(pc, link):
        insn = word(pc)
        check(insn >> 26 == (0x25 if link else 5))
        return pc + signed(insn & 0x3ffffff, 26) * 4

    def registered(offset, method):
        pc = registration + offset
        name(pc, 0, b'UnityEngine.Texture::' + method)
        return adr(pc + 8, 1)

    wrap = registered(0, b'get_wrapMode')
    mode = registered(40, b'get_filterMode')
    apply = registered(60, b'set_filterMode')
    ptr = branch(mode + 36, True)
    check(branch(wrap + 36, True) == branch(apply + 40, True) == ptr)
    check(cached_ptr == 16 and word(ptr + 4) == 0xf9400800 and word(ptr + 8) == 0xd65f03c0)
    check(word(mode + 40) == 0xb9403800 and word(wrap + 40) == 0xb9404400)

    # Serializer passes the fields at 0, 4, 8, 12 in this order. The
    # two integer enums are first copied to a local, the others passed directly.
    for label, site, access, instruction in (
            (b'm_FilterMode', 0, -20, 0xb9400268), (b'm_Aniso', 80, 72, 0x91001263),
            (b'm_MipBias', 148, 128, 0x91002263), (b'm_WrapU', 200, 192, 0xb9400e68)):
        name(serializer + site, 1, label)
        check(word(serializer + access) == instruction)

    # Both setters compare, store only on change, and tail-call the same
    # virtual sampler update. Only the member displacement may differ.
    def setter(offset):
        return struct.pack('<8I', 0xb9400008 | (offset << 8), 0x6b01011f, 0x54000041, 0xd65f03c0,
                           0xb9000001 | (offset << 8), 0xf9400008, 0xf9405901, 0xd61f0020)

    filter_set = branch(apply + 56, False)
    check(image.startswith(setter(0x38), filter_set))
    aniso = filter_set + 0xa0
    check(image.startswith(setter(0x3c), aniso))
    return dict(va=hex(0x100000000 + aniso), first32hex=setter(0x3c).hex(), cached_ptr=cached_ptr,
                filter_offset=0x38, aniso_offset=0x3c, bias_offset=0x40, wrap_offset=0x44)


def resolve(image, metadata, region='GL'):
    r, generator = registry(image, metadata)
    _, _, client_profile, entry_points = FILES[region]
    types = Types(r)
    methods, fields, classes, sites = requests()
    for (owner, name), expected in ENUMS.items():
        if enum_value(r, owner, name) != expected:
            raise SystemExit(f'{owner}.{name} is not {expected}')
    hooks = [hook['va'] for hook in json.loads((CLIENT / 'ios/build' / entry_points).read_text())['hooks']]
    result = dict(schema=1, image_sha256=hashlib.sha256(image).hexdigest(), metadata_sha256=hashlib.sha256(metadata).hexdigest(),
                  request_sites=sites, methods=[], fields=[], classes={}, missing=[])
    for key in sorted(methods, key=str):
        owner, name, static, returned, parameters = key
        entry = dict(owner=owner, name=name, is_static=static, return_type=returned, parameter_types=list(parameters), used_by=methods[key])
        try:
            row = r.resolve_method(owner, name, static, returned, list(parameters))
            if not row['va']:
                raise ValueError('no native code in this image')
        except (KeyError, ValueError) as error:
            result['missing'].append(dict(entry, error='no such class' if isinstance(error, KeyError) else str(error).split(': [')[0]))
            continue
        va = int(row['va'], 16)
        if any(abs(va - hook) < 32 for hook in hooks):
            raise SystemExit(f'{owner}.{name} is a patched entry point')
        cctor = any(r.methods[i]['name'] == '.cctor' for i in range(r.by_name[owner]['methodstart'],
                    r.by_name[owner]['methodstart'] + r.by_name[owner]['methodcount']))
        if static and cctor and name not in CCTORS.get(owner, ((), ''))[0]:
            raise SystemExit(f'{owner} needs its class initializer before {name}')
        entry.update(va=row['va'], first32hex=row['first32hex'], metadata_index=row['metadata_index'])
        lower = overrides(r, owner, row)
        if lower:
            entry['overridden_by'] = lower
        if static and cctor:
            entry['class_initializer'] = CCTORS[owner][1]
        classes.add(owner)
        result['methods'].append(entry)
    for key in sorted(fields, key=str):
        owner, name, kind, size = key
        entry = dict(owner=owner, name=name, type=kind, size=size, used_by=fields[key])
        try:
            row = r.resolve_field(owner, name, kind, size)
        except (KeyError, ValueError) as error:
            result['missing'].append(dict(entry, error=str(error)))
            continue
        actual = 8 if types.cpp(row['type'])[2] else types.cpp(row['type'])[1]
        if actual != size or not 16 <= row['offset'] <= 4096:
            raise SystemExit(f'Unexpected field {owner}.{name}: {row}')
        classes.add(owner)
        result['fields'].append(dict(entry, actual_type=row['type'], offset=row['offset']))
    for name in sorted(classes):
        if name not in r.by_name:
            result['missing'].append(dict(owner=name, error='no such class'))
            continue
        row = r.class_row(r.by_name[name])
        size = row['value_size']
        if name in SCALARS:     # Metadata gives a primitive its own kind, not that of a value type.
            size = row['instance_size'] - 16
            if size != SCALARS[name][1]:
                raise SystemExit(f'{name} has {size} bytes')
        result['classes'][name] = dict(raw_type_va=row['raw_type_va'], value_size=size, instance_size=row['instance_size'])
    # stock_buffer reads List<CommandBuffer>._items/_size. Open generic metadata has no
    # offsets; generate() proves 16 and 24 from the original camera's own List.Add call.
    original = json.loads((CLIENT / 'ios/native' / client_profile).read_text())
    stock = r.resolve_field('LLAS.Scene.Live.Components.LiveCoreCamera', 'commandBuffers')['type']
    if original['image_sha256'] != result['image_sha256'] or stock != 'System.Collections.Generic.List`1<UnityEngine.Rendering.CommandBuffer>':
        raise SystemExit('LiveCoreCamera.commandBuffers changed: ' + stock)
    result['list'] = {name: original['fields']['list_' + name]['offset'] for name in ('items', 'size')}
    pointer = r.resolve_field('UnityEngine.Object', 'm_CachedPtr', 'System.IntPtr', 8)
    result['sampler'] = texture_sampler(image, region, pointer['offset'])
    return result, types


def emit(profile, types, region='GL'):
    names = {name: i for i, name in enumerate(profile['classes'])}
    quote = json.dumps
    out = [f'// Generated by build_bindings.py from the pinned {region} 3.12.0 image. Do not edit.',
           f'// {len(profile["methods"])} methods, {len(profile["fields"])} fields, {len(names)} classes, '
           f'{len(profile["missing"])} missing.',
           'static const Class classes[]={']
    for name, row in profile['classes'].items():
        is_value = str(row['value_size'] is not None).lower()
        out.append(f'    {{{{{quote(name)},{row["raw_type_va"]}ULL,{is_value}}},{row["value_size"] or 0}}},')
    out.append('};')
    sampler = profile['sampler']
    out.append(f'static constexpr uintptr_t set_aniso={sampler["va"]}ULL;')
    head = ','.join(f'0x{x:02x}' for x in bytes.fromhex(sampler['first32hex']))
    out.append('static constexpr uint8_t aniso_head[32]={' + head + '};')
    for key in ('cached_ptr', 'filter_offset', 'aniso_offset', 'bias_offset', 'wrap_offset'):
        out.append(f'static constexpr size_t texture_{key}={sampler[key]};')
    for i, row in enumerate(profile['methods']):
        returned, _size, _reference = types.cpp(row['return_type'])
        declared, values = ([], []) if row['is_static'] else (['void *'], ['self'])
        for j, name in enumerate(row['parameter_types']):
            kind = types.cpp(name)[0]
            declared.append(kind)
            values.append(f'args[{j}]' if kind == 'void *' else f'*static_cast<{kind} *>(args[{j}])')
        call = f'native<{returned} (*)({",".join([*declared, "const void *"])})>({row["va"]}ULL)({",".join([*values, "nullptr"])})'
        if returned != 'void':
            call = f'*static_cast<{returned} *>(out)={call}'
        out += [f'// {row["owner"]}.{row["name"]}',
                f'static void call{i}([[maybe_unused]] void *self,[[maybe_unused]] void **args,[[maybe_unused]] void *out) {{ {call}; }}']
    out.append('static const Binding bindings[]={')
    for i, row in enumerate(profile['methods']):
        _kind, size, reference = types.cpp(row['return_type'])
        head = ','.join(f'0x{byte:02x}' for byte in bytes.fromhex(row['first32hex']))
        out.append(f'    {{&classes[{names[row["owner"]]}],{quote(row["name"])},{quote(row["return_type"])},{quote(",".join(row["parameter_types"]))},'
                   f'{str(row["is_static"]).lower()},{str(reference).lower()},{size},{row["va"]}ULL,call{i},{{{head}}}}},')
    out += ['};', 'static const Member fields[]={']
    for row in profile['fields']:
        out.append(f'    {{&classes[{names[row["owner"]]}],{quote(row["name"])},{quote(row["actual_type"])},{row["offset"]},{row["size"]}}},')
    out += ['};', f'constexpr size_t list_items_offset={profile["list"]["items"]},list_size_offset={profile["list"]["size"]};']
    return '\n'.join(out) + '\n'


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ipa', type=Path)
    parser.add_argument('--region', choices=FILES, default='GL')
    parser.add_argument('--list', action='store_true')
    parser.add_argument('--check', action='store_true', help='compare with the committed output instead of writing it')
    a = parser.parse_args()
    if a.list:
        methods, fields, classes, sites = requests()
        for owner, name, static, returned, parameters in sorted(methods, key=str):
            print('static' if static else '      ', returned, f'{owner}.{name}({", ".join(parameters)})')
        for owner, name, kind, size in sorted(fields, key=str):
            print(' field', kind, f'{owner}.{name}', size)
        print(len(methods), 'methods,', len(fields), 'fields,', len(classes), 'classes named by', sites, 'requests')
        return 0
    if not a.ipa:
        parser.error('--ipa is required')
    with zipfile.ZipFile(a.ipa) as z:
        app = {'GL': 'global', 'JP': 'allstars'}[a.region]
        image = z.read(f'Payload/{app}.app/{app}')
        metadata = z.read(f'Payload/{app}.app/Data/Managed/Metadata/global-metadata.dat')
    output, stored, _, _ = FILES[a.region]
    profile, types = resolve(image, metadata, a.region)
    texts = {stored: json.dumps(profile, indent=1) + '\n', output: emit(profile, types, a.region)}
    print(json.dumps(dict(methods=len(profile['methods']), fields=len(profile['fields']), classes=len(profile['classes']),
                          request_sites=profile['request_sites'], missing=profile['missing']), indent=1))
    if a.check:
        return any(path.read_text() != text for path, text in texts.items())
    for path, text in texts.items():
        path.write_text(text)
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
