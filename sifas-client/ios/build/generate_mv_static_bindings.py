#!/usr/bin/env python3
"""Resolve the export contract against the exact regional iOS metadata.

All addresses come from the signed-input image's registrations. No API address
is inferred from an Android RVA or from adjacent stripped functions.
"""
import argparse
import hashlib
import json
import re
import struct
import zipfile
from pathlib import Path


class Registry:
    METHOD_POINTERS = 0x104E508A0
    REGISTRATION = 0x104D952B0
    CODE_REGISTRATION = 0x104B3FBD8

    def __init__(self, image, metadata):
        self.image, self.metadata = image, metadata
        self.h = struct.unpack_from('<68I', metadata)
        assert self.h[:2] == (0xFAB11BAF, 24)
        self.segments = []
        off = 32
        for _ in range(struct.unpack_from('<I', image, 16)[0]):
            cmd, size = struct.unpack_from('<II', image, off)
            if cmd == 0x19:
                _, _, _, va, _, fileoff, filesize, *_ = struct.unpack_from('<II16sQQQQiiII', image, off)
                if filesize:
                    self.segments.append((va, fileoff, filesize))
            off += size
        self.types = [self.type(i) for i in range(self.h[41] // 100)]
        self.methods = [self.method(i) for i in range(self.h[13] // 52)]
        self.by_name = {self.full(t): t for t in self.types}
        reg = [self.unpack('<QQ', self.REGISTRATION + i * 16) for i in range(8)]
        assert reg[5][0] == reg[6][0] == len(self.types)
        self.generic_classes, self.generic_insts, self.generic_methods, self.raw_types, self.method_specs, self.offsets, self.sizes, self.usages = reg
        self.cache_names = {}

    def off(self, address):
        for va, fileoff, size in self.segments:
            if va <= address < va + size:
                return fileoff + address - va
        raise ValueError(f'Unmapped VA {address:#x}')

    def unpack(self, fmt, address):
        return struct.unpack_from(fmt, self.image, self.off(address))

    def ptr(self, address):
        return self.unpack('<Q', address)[0]

    def s(self, index):
        assert 0 <= index < self.h[7]
        off = self.h[6] + index
        return self.metadata[off:self.metadata.index(0, off)].decode()

    def type(self, index):
        t = struct.unpack_from('<19i8H2I', self.metadata, self.h[40] + 100 * index)
        return dict(index=index, name=self.s(t[0]), namespace=self.s(t[1]), typeindex=t[2], parent=t[5], fieldstart=t[11], methodstart=t[12], fieldcount=t[21], methodcount=t[19])

    def method(self, index):
        t = struct.unpack_from('<10iI4H', self.metadata, self.h[12] + 52 * index)
        return dict(index=index, name=self.s(t[0]), classindex=t[1], returntype=t[2], paramstart=t[3], generic=t[4], methodindex=t[5], flags=t[11], params=t[14])

    @staticmethod
    def full(t):
        return '.'.join(x for x in (t['namespace'], t['name']) if x)

    def raw(self, index):
        assert 0 <= index < self.raw_types[0]
        return self.ptr(self.raw_types[1] + index * 8)

    def name_raw(self, address):
        if address in self.cache_names:
            return self.cache_names[address]
        data, bits = self.unpack('<QI', address)
        kind, byref = (bits >> 16) & 255, bool(bits & (1 << 30))
        primitives = {1: 'System.Void', 2: 'System.Boolean', 3: 'System.Char', 4: 'System.SByte', 5: 'System.Byte', 6: 'System.Int16', 7: 'System.UInt16', 8: 'System.Int32', 9: 'System.UInt32', 10: 'System.Int64', 11: 'System.UInt64', 12: 'System.Single', 13: 'System.Double', 14: 'System.String', 24: 'System.IntPtr', 25: 'System.UIntPtr', 28: 'System.Object'}
        if kind in primitives:
            name = primitives[kind]
        elif kind in (0x11, 0x12):
            name = self.full(self.types[data & 0xffffffff])
        elif kind == 0x1d:
            name = self.name_raw(data) + '[]'
        elif kind == 0x0f:
            name = self.name_raw(data) + '*'
        elif kind == 0x14:
            element = self.ptr(data)
            rank = self.unpack('<B', data + 8)[0]
            name = self.name_raw(element) + '[' + ',' * (rank - 1) + ']'
        elif kind == 0x15:
            index = self.unpack('<i', data)[0]
            inst = self.ptr(data + 8)
            count = self.unpack('<I', inst)[0]
            argv = self.ptr(inst + 8)
            name = self.full(self.types[index]) + '<' + ','.join(self.name_raw(self.ptr(argv + i * 8)) for i in range(count)) + '>'
        elif kind in (0x13, 0x1e):
            name = f'!{kind:x}:{data}'
        else:
            raise ValueError(f'Unsupported type {kind:#x} at {address:#x}')
        if byref:
            name += '&'
        self.cache_names[address] = name
        return name

    def typename(self, index):
        return self.name_raw(self.raw(index))

    def method_row(self, mt):
        owner = self.types[mt['classindex']]
        params = [struct.unpack_from('<iii', self.metadata, self.h[22] + (mt['paramstart'] + i) * 12)[2] for i in range(mt['params'])]
        address = self.ptr(self.METHOD_POINTERS + mt['methodindex'] * 8) if mt['methodindex'] >= 0 else None
        return dict(va=hex(address) if address else None, return_type=self.typename(mt['returntype']), parameter_types=[self.typename(i) for i in params], parameter_type_indices=params, is_static=bool(mt['flags'] & 0x10), ownerFullName=self.full(owner), method_name=mt['name'], metadata_index=mt['index'], first32hex=self.image[self.off(address):self.off(address) + 32].hex() if address else None)

    def resolve_method(self, owner, name, static, result, params):
        t = self.by_name[owner]
        found = []
        for i in range(t['methodstart'], t['methodstart'] + t['methodcount']):
            mt = self.methods[i]
            if mt['name'] != name or mt['params'] != len(params) or bool(mt['flags'] & 0x10) != static:
                continue
            row = self.method_row(mt)
            if row['return_type'] == result and row['parameter_types'] == params:
                found.append(row)
        if len(found) != 1:
            raise ValueError(f'Expected one {owner}.{name}({params}): {found}')
        return found[0]

    def resolve_field(self, owner, name, expected=None, size=None):
        t = self.by_name[owner]
        offsets = self.ptr(self.offsets[1] + t['index'] * 8)
        found = []
        for local in range(t['fieldcount']):
            index = t['fieldstart'] + local
            si, ti, _ = struct.unpack_from('<iii', self.metadata, self.h[24] + index * 12)
            if self.s(si) != name:
                continue
            typename = self.typename(ti)
            if expected and typename != expected:
                raise ValueError(f'Field type differs: {owner}.{name}: {typename} != {expected}')
            raw = self.raw(ti)
            _, bits = self.unpack('<QI', raw)
            assert not (bits & 0x10), f'Static field {owner}.{name}'
            offset = self.unpack('<i', offsets + local * 4)[0]
            found.append(dict(offset=offset, size=size, ownerFullName=owner, type=typename, metadata_index=index, type_index=ti, field_name=name))
        if len(found) != 1:
            raise ValueError(f'Expected one field {owner}.{name}: {found}')
        return found[0]

    def class_row(self, t):
        sizes = self.ptr(self.sizes[1] + t['index'] * 8)
        instance, native, static, thread = self.unpack('<IIII', sizes)
        raw = self.raw(t['typeindex'])
        _, bits = self.unpack('<QI', raw)
        is_value = ((bits >> 16) & 255) == 0x11
        return dict(type_index=t['index'], il2cpp_type_index=t['typeindex'], raw_type_va=hex(raw), value_size=instance - 16 if is_value else None, instance_size=instance, native_size=native, parent=self.typename(t['parent']) if t['parent'] >= 0 else None)

    def closed_method(self, owner, name, argument):
        definition = self.by_name[owner]
        definitions = [mt for mt in self.methods if mt['classindex'] == definition['index'] and mt['name'] == name]
        assert len(definitions) == 1
        insts = []
        for i in range(self.generic_insts[0]):
            inst = self.ptr(self.generic_insts[1] + i * 8)
            count = self.unpack('<I', inst)[0]
            if count == 1 and self.name_raw(self.ptr(self.ptr(inst + 8))) == argument:
                insts.append(i)
        specs = []
        for i in range(self.method_specs[0]):
            method, class_inst, method_inst = self.unpack('<iii', self.method_specs[1] + i * 12)
            if method == definitions[0]['index'] and class_inst in insts and method_inst == -1:
                specs.append(i)
        assert len(specs) == 1
        matches = []
        _, pointers = self.unpack('<QQ', self.CODE_REGISTRATION + 32)
        for i in range(self.generic_methods[0]):
            spec, method, invoker = self.unpack('<iii', self.generic_methods[1] + i * 12)
            if spec == specs[0]:
                matches.append((self.ptr(pointers + method * 8), invoker))
        assert len(matches) == 1
        address, invoker = matches[0]
        pairs = []
        for i in range(self.h[51] // 8):
            dest, source = struct.unpack_from('<II', self.metadata, self.h[50] + i * 8)
            if source >> 29 == 6 and source & 0x1fffffff == specs[0]:
                pairs.append((i, dest))
        assert pairs
        cells = {self.ptr(self.usages[1] + dest * 8) for _, dest in pairs}
        assert len(cells) == 1
        lists = []
        for i in range(self.h[49] // 8):
            start, count = struct.unpack_from('<II', self.metadata, self.h[48] + i * 8)
            if any(start <= pair < start + count for pair, _ in pairs):
                lists.append(i)
        return dict(va=hex(address), return_type='System.Void', parameter_types=[argument] if name == 'Broadcast' else [], is_static=False, ownerFullName=owner, method_name=name, metadata_index=definitions[0]['index'], method_spec_index=specs[0], method_info_cell_va=hex(next(iter(cells))), method_info_usage_lists=lists, first32hex=self.image[self.off(address):self.off(address) + 32].hex(), generic_argument=argument, invoker_index=invoker)


def arguments(text):
    return [x.strip() for x in re.split(r',(?=(?:[^"]*"[^"]*")*[^"]*$)(?![^()]*\))', text)]


def branch_target(address, word, link=False):
    assert word >> 26 == (0b100101 if link else 0b000101)
    displacement = word & 0x03ffffff
    if displacement & 0x02000000:
        displacement -= 0x04000000
    return address + displacement * 4


def annotate_job_handle_abi(method, read_at, body_address=0x10392B49C, original_calls=(0x101489B24, 0x101489B64)):
    """The method table names boxed adjustors; job arrays hold unboxed values."""
    assert method['ownerFullName'] == 'Unity.Jobs.JobHandle'
    boxed = int(method['va'], 16)
    prefix = read_at(boxed, 8)
    add, branch = struct.unpack('<II', prefix)
    assert add == 0x91004000, 'Expected boxed JobHandle this+16 adjustor'
    body = branch_target(boxed + 4, branch)
    assert body == body_address
    assert prefix == bytes.fromhex(method['first32hex'])[:8]
    calls = []
    for call in original_calls:
        word = struct.unpack('<I', read_at(call, 4))[0]
        assert branch_target(call, word, link=True) == body
        calls.append(dict(va=hex(call), instruction=hex(word)))
    method.update(unboxed_call_va=hex(body), unboxed_first32hex=read_at(body, 32).hex(), boxed_adjustor_this_bytes=16, original_member_unboxed_calls=calls)


def generate(image, metadata, contract):
    r = Registry(image, metadata)
    init = contract[contract.index('bool init_runtime()'):contract.index('bool complete_jobs()')]
    init = re.sub(r'^#.*$', '', init, flags=re.MULTILINE)
    owners = {name: '.'.join(x for x in (ns, cls) if x) for name, ns, cls in re.findall(r'\*(\w+)=klass\("([^"]*)","([^"]*)"\)', init)}
    params = {}
    for match in re.finditer(r'\*(\w+)\[\]\s*=\s*\{([^}]*)\}', init):
        params[match[1]] = re.findall(r'"([^"]*)"', match[2])
    def owner(text):
        if text.startswith('klass('):
            return '.'.join(x for x in re.findall(r'"([^"]*)"', text) if x)
        return owners[text]
    methods, fields, missing = {}, {}, []
    for macro, text in re.findall(r'\b([MF])\(([^;]+)\);', init):
        if text.startswith('dst,'):
            continue
        a = arguments(text)
        try:
            if macro == 'M':
                dst, own, name, static, ret, count, arg = a
                methods[dst] = r.resolve_method(owner(own), json.loads(name), static == 'true', json.loads(ret), [] if arg == 'nullptr' else params[arg])
            else:
                dst, own, name, typ, size = a
                fields[dst] = r.resolve_field(owner(own), json.loads(name), None if typ == 'nullptr' else json.loads(typ), int(size))
        except (ValueError, KeyError) as exc:
            missing.append(dict(macro=macro, declaration=text, error=str(exc)))
    methods['hook[OVERLAY]'] = r.resolve_method('LLAS.Scene.Live.Components.LiveCoreOverlayCamera', 'OnRenderImage', False, 'System.Void', ['UnityEngine.RenderTexture', 'UnityEngine.RenderTexture'])
    waveform = [r.method_row(mt) for mt in r.methods if mt['name'] == 'GetWaveFormInfo' and r.full(r.types[mt['classindex']]) == 'CriAtomExAcb' and mt['params'] == 2]
    waveform = [mt for mt in waveform if mt['parameter_types'][0] == 'System.String' and mt['parameter_types'][1].endswith('&')]
    assert len(waveform) == 1, waveform
    methods['cri_waveform'] = waveform[0]
    wave = waveform[0]['parameter_types'][1][:-1]
    for dst, name, typ, size in [('wave_id', 'waveId', None, 4), ('wave_rate', 'samplingRate', None, 4), ('wave_channels', 'numChannels', None, 4), ('wave_samples', 'numSamples', None, 8), ('wave_streaming', 'streamingFlag', 'System.Boolean', 1)]:
        fields[dst] = r.resolve_field(wave, name, typ, size)
    cues = [t for t in r.types if any(r.s(struct.unpack_from('<iii', metadata, r.h[24] + (t['fieldstart'] + j) * 12)[0]) == '<CueSheetName>k__BackingField' for j in range(t['fieldcount']))]
    cue_names = []
    for t in cues:
        try:
            sheet = r.resolve_field(r.full(t), '<CueSheetName>k__BackingField', 'System.String', 8)
            cue = r.resolve_field(r.full(t), '<CueName>k__BackingField', 'System.String', 8)
        except ValueError:
            continue
        cue_names.append(r.full(t))
        fields['cue_sheet'], fields['cue_name'] = sheet, cue
    assert len(cue_names) == 1, cue_names
    fields['list_items'] = r.resolve_field('System.Collections.Generic.List`1', '_items', None, 8)
    fields['list_size'] = r.resolve_field('System.Collections.Generic.List`1', '_size', 'System.Int32', 4)
    # Open generic metadata leaves field offsets at zero. The original core
    # camera calls this exact shared List<reference>.Add implementation when it
    # adds its command buffer. Its two loads independently establish the closed
    # reference-list layout; never consume those unresolved metadata zeros.
    call_va, add_va = 0x10148082C, 0x102316C0C
    branch = r.unpack('<I', call_va)[0]
    displacement = branch & 0x03ffffff
    if displacement & 0x02000000:
        displacement -= 0x04000000
    assert branch >> 26 == 0b100101 and call_va + displacement * 4 == add_va
    size_word = r.unpack('<I', add_va + 0x20)[0]
    items_word = r.unpack('<I', add_va + 0x24)[0]
    assert size_word == 0xb9401816 and items_word == 0xf9400817
    fields['list_items'].update(offset=16, metadata_open_generic_offset=0, layout_proof='Original LiveCoreCamera.SetRenderTextures -> shared reference List.Add -> ldr x23,[x0,#0x10]')
    fields['list_size'].update(offset=24, metadata_open_generic_offset=0, layout_proof='Original LiveCoreCamera.SetRenderTextures -> shared reference List.Add -> ldr w22,[x0,#0x18]')
    methods['pause_broadcast'] = r.closed_method('KLab.MessageBuses.DeferredMessageBus`1', 'Broadcast', 'LLAS.MBus.Live.PauseMessage')
    methods['pause_dispatch'] = r.closed_method('KLab.MessageBuses.DeferredMessageBus`1', 'Dispatch', 'LLAS.MBus.Live.PauseMessage')
    used = set(owners.values()) | {row['ownerFullName'] for row in methods.values()} | {row['ownerFullName'] for row in fields.values()} | {'UnityEngine.Rendering.RenderTargetIdentifier', 'Unity.Jobs.JobHandle', 'LLAS.MBus.Live.PauseMessage'}
    classes = {name: r.class_row(r.by_name[name]) for name in sorted(used)}
    assert classes['Unity.Jobs.JobHandle']['value_size'] == 16
    assert r.class_row(r.by_name['UnityEngine.SceneManagement.Scene'])['value_size'] == 4
    annotate_job_handle_abi(methods['job_complete'], lambda address, size: image[r.off(address):r.off(address) + size])
    native = {}
    for name, va in [('initialize_metadata', 0x101037C34), ('object_new', 0x101014950), ('type_from_handle', 0x103B9BAD0), ('is_instance', 0x103AF6D4C), ('particle_wake', 0x100611CE4)]:
        native[name] = dict(va=hex(va), first32hex=image[r.off(va):r.off(va) + 32].hex())
    native['reference_list_add'] = dict(va=hex(add_va), first32hex=image[r.off(add_va):r.off(add_va) + 32].hex(), command_buffer_call_va=hex(call_va), command_buffer_call_word=hex(branch), size_load_va=hex(add_va + 0x20), size_load_word=hex(size_word), items_load_va=hex(add_va + 0x24), items_load_word=hex(items_word))
    return dict(schema=1, image_sha256=hashlib.sha256(image).hexdigest(), metadata_sha256=hashlib.sha256(metadata).hexdigest(), registration_va=hex(r.REGISTRATION), method_pointer_table_va=hex(r.METHOD_POINTERS), registrations={name: dict(count=pair[0], pointer=hex(pair[1])) for name, pair in [('types', r.raw_types), ('field_offsets', r.offsets), ('type_sizes', r.sizes)]}, native=native, methods=methods, fields=fields, classes=classes, missing=missing)


class JpRegistry(Registry):
    METHOD_POINTERS = 0x104E3AF80
    REGISTRATION = 0x104D811C8
    CODE_REGISTRATION = 0x104B2BB20


def generate_jp_queue(r, native_pin):
    scene = 'LLAS.Scene.EntryPoint.LiveMvDeckSelectScene'
    root = 'LLAS.Scene.LiveMvDeckSelect.LiveMvDeckSelectRoot'
    tabs = 'LLAS.Components.UI.LiveMvDeckTabGroup'
    members = 'LLAS.DM.ValueObject.LiveMember3DAssetVO'
    quality = 'LLAS.DM.ValueObject.LiveQualitySettingVO'
    setting = 'LLAS.DM.ValueObject.LiveSettingVO'
    queue_classes = {
        'queueDeckSceneClass': scene, 'queueDeckRootClass': root, 'queueMemberAssetClass': members,
        'queueQualityClass': quality, 'queueLiveVOClass': 'LiveMvVO', 'queueSettingClass': setting,
        'queueModelPathClass': 'LLAS.DM.ValueObject.MemberModelPathVO',
        'queueFacialPathClass': 'LLAS.DM.ValueObject.MemberFacialPathVO',
        'queueFacialAnimationPathClass': 'LLAS.DM.ValueObject.MemberFacialAnimationPathVO',
    }
    methods = {}
    for key, owner, name, result, params, static in [
        ('kQueueCurrentState', 'DotUnder.State', 'get_Inst', 'DotUnder.StateObject', [], True),
        ('kQueueUserMembers', 'DotUnder.Structure.UserModel', 'get_UserMemberByMemberId',
            'System.Collections.Generic.Dictionary`2<System.Int32,DotUnder.Structure.UserMember>', [], False),
        ('kQueueClickDeck', tabs, 'OnClickDeckSwitchButton', 'System.Void', ['System.Int32'], False),
        ('kQueueGetTab', tabs, 'get_CurrentDeckTab', 'DeckTabVO', [], False),
        ('kQueueChangeStage', root, 'OnChangeStageToggle', 'System.Void', ['System.Int32'], False),
        ('kQueuePlayRoutine', root, 'ClickedPlayButton', 'System.Collections.IEnumerator', [], False),
        ('kQueueStartCoroutine', 'UnityEngine.MonoBehaviour', 'StartCoroutine', 'UnityEngine.Coroutine', ['System.Collections.IEnumerator'], False),
        ('kQueueSceneTransitioning', 'LLAS.SceneManager', 'get_IsTransition', 'System.Boolean', [], False),
        ('kQueueChangeScene', 'LLAS.SceneManager', 'TransitionScene', 'System.Void', ['LLAS.TransitionDataBase', 'LLAS.DM.Dbapi.SceneId'], False),
        ('kQueueLeaveScene', 'LLAS.Scene.EntryPoint.LiveMvScene', 'OnBreakLiveMv', 'System.Void', [], False),
    ]:
        methods[key] = r.resolve_method(owner, name, static, result, params)

    nested = []
    for typedef in r.types:
        if typedef['name'] != 'TransitionData':
            continue
        declaring = struct.unpack_from('<i', r.metadata, r.h[40] + 100 * typedef['index'] + 16)[0]
        if declaring >= 0 and r.typename(declaring) == scene:
            nested.append(typedef)
    assert len(nested) == 1
    ctor = [r.method_row(r.methods[i]) for i in range(nested[0]['methodstart'], nested[0]['methodstart'] + nested[0]['methodcount'])
            if r.methods[i]['name'] == '.ctor' and r.methods[i]['params'] == 2]
    assert len(ctor) == 1 and ctor[0]['parameter_types'] == ['System.Int32', 'System.Int32']
    methods['kQueueTransitionCtor'] = ctor[0]

    for name, value in {
        'kQueueMemberByID': 0x1031FF1F4, 'kQueueMapCtor': 0x1031E4090, 'kQueueMapAdd': 0x1031E4B04,
        'kQueueGetSceneManager': 0x1035A8824, 'kQueueClassInit': 0x10102C5F8,
    }.items():
        methods[name] = native_pin(value)
    assert branch_target(0x101374814, r.unpack('<I', 0x101374814)[0], link=True) == 0x10102C5F8
    assert branch_target(0x101374824, r.unpack('<I', 0x101374824)[0], link=True) == 0x1035A8824
    usage = {'kQueueMapUsage': 42464, 'kQueuePickerUsage': 41970}
    cells = {
        'kQueueMemberByIDInfo': 0x105888600,
        'kQueueMapClass': 0x105852E70, 'kQueueMapCtorInfo': 0x1058C9168, 'kQueueMapAddInfo': 0x1058C9178,
        'kQueueSceneManagerClass': 0x105853900, 'kQueueGetManagerInfo': 0x1058DB2E8, 'kQueueTransitionClass': 0x10586D0E8,
    }

    def usage_cells(index):
        first, count = struct.unpack_from('<II', r.metadata, r.h[48] + index * 8)
        rows = [struct.unpack_from('<II', r.metadata, r.h[50] + i * 8) for i in range(first, first + count)]
        return {r.ptr(r.usages[1] + dest * 8): source for dest, source in rows}

    for index, names in [(40569, ('kQueueMemberByIDInfo',)),
                         (usage['kQueueMapUsage'], ('kQueueMapClass', 'kQueueMapCtorInfo', 'kQueueMapAddInfo')),
                         (usage['kQueuePickerUsage'], ('kQueueSceneManagerClass', 'kQueueGetManagerInfo', 'kQueueTransitionClass'))]:
        assert {cells[name] for name in names} <= usage_cells(index).keys()
    transition_type = usage_cells(usage['kQueuePickerUsage'])[cells['kQueueTransitionClass']]
    assert transition_type >> 29 == 1
    assert r.unpack('<Q', r.raw(transition_type & 0x1FFFFFFF))[0] == nested[0]['index']
    assert branch_target(0x101569A08, r.unpack('<I', 0x101569A08)[0], link=True) == int(ctor[0]['va'], 16)
    callers = {}
    for name, ret, callee in [('kQueueAssetsCaller', 0x101E8B954, 0x101D87B54),
                               ('kQueueNextSceneCaller', 0x101375C30, 0x1013752B8),
                               ('kQueueLiveVOCaller', 0x101375D8C, 0x101EC5B60),
                               ('kQueueQualityCaller', 0x101375D98, 0x101EC6300)]:
        word = r.unpack('<I', ret - 4)[0]
        assert branch_target(ret - 4, word, link=True) == callee
        callers[name] = dict(return_va=hex(ret), instruction=hex(word), target=hex(callee))

    # The common queue uses these field offsets directly. Assert each layout
    # from the JP registrations, including the contiguous graphics flags.
    fields = []
    for owner, pairs in [
        ('DotUnder.StateObject', [('<UserModel>k__BackingField', 0x10), ('<Live>k__BackingField', 0xA8), ('<LiveMv>k__BackingField', 0xB0)]),
        ('DotUnder.Structure.LiveMv', [('<UniqId>k__BackingField', 0x10), ('<LiveMasterId>k__BackingField', 0x18),
            ('<LiveMvDeckType>k__BackingField', 0x1C), ('<LiveStageMasterId>k__BackingField', 0x24)]),
        ('DotUnder.Structure.Live', [('<LiveStage>k__BackingField', 0x20)]),
        ('DotUnder.Structure.LiveStage', [('<LiveDifficultyId>k__BackingField', 0x10)]),
        ('DotUnder.Structure.UserMember', [('<MemberMasterId>k__BackingField', 0x10)]),
        (members, [('<MemberMasterId>k__BackingField', 0x10), ('<FormationPosition>k__BackingField', 0x28),
            ('<ModelAsset>k__BackingField', 0x30), ('<FacialAsset>k__BackingField', 0x38),
            ('<EyeFacialAnimationAsset>k__BackingField', 0x40), ('<MouthFacialAnimationAsset>k__BackingField', 0x48), ('<SuitId>k__BackingField', 0x50)]),
        (queue_classes['queueModelPathClass'], [('<Pavement>k__BackingField', 0x10)]),
        (queue_classes['queueFacialPathClass'], [('<Pavement>k__BackingField', 0x10)]),
        (queue_classes['queueFacialAnimationPathClass'], [('<Pavement>k__BackingField', 0x10)]),
        ('LiveMvVO', [('<Setting>k__BackingField', 0x18)]),
        (setting, [('<QualityMode>k__BackingField', 0x10), ('<BrightnessRawValue>k__BackingField', 0x30), ('<LiveMvScreenRatio>k__BackingField', 0x34)]),
        (quality, [('<Quality>k__BackingField', 0x10), ('<MovieLive>k__BackingField', 0x14), ('<RenderingResolution>k__BackingField', 0x18)]),
        (scene, [('root', 0x40), ('transitionData', 0x48)]),
        (root, [('tabGroup', 0x20), ('selectedStage', 0x78), ('liveMvDeckSelectVO', 0x98)]),
        (tabs, [('deckTabVOs', 0x58)]),
        ('LiveMvDeckSelectVO', [('<LiveMasterId>k__BackingField', 0x10), ('<StageVO>k__BackingField', 0x18),
            ('<IsMovieLive>k__BackingField', 0x28), ('<Is2dOnly>k__BackingField', 0x29)]),
        ('StageVO', [('<SelectableStageVOs>k__BackingField', 0x10)]),
        ('DeckTabVO', [('<LiveMasterId>k__BackingField', 0x10), ('<LiveMvDeckType>k__BackingField', 0x14)]),
        ('SelectableStageVO', [('<StageId>k__BackingField', 0x10), ('<IsLocked>k__BackingField', 0x20)]),
    ]:
        for name, offset in pairs:
            field = r.resolve_field(owner, name)
            assert field['offset'] == offset, f'JP queue field layout differs: {owner}.{name}'
            fields.append(field)
    flags = ('FrameRate60Fps', 'RefreshRateMode', 'BaseLight', 'StageAmbient', 'StageAnimation', 'StageColoring',
             'StageControl', 'StageOverlayEffect', 'StageFlashLight', 'StageDisplay', 'StageAudience', 'StageEmissive',
             'PostEffect', 'StageCubemap', 'MemberAmbient', 'MemberRimLight', 'MemberSpotLightShaft', 'MemberSpotLightArea',
             'MemberSwingBone', 'PropAmbient', 'PropRimLight', 'SplitScreen')
    for i, name in enumerate(flags):
        field = r.resolve_field(quality, f'<{name}>k__BackingField', 'System.Boolean', 1)
        assert field['offset'] == 0x1C + i
        fields.append(field)
    classes = {key: {'ownerFullName': owner, **r.class_row(r.by_name[owner])} for key, owner in queue_classes.items()}
    return dict(classes=classes, methods=methods, fields=fields,
                cells={key: hex(va) for key, va in cells.items()}, usage=usage, callers=callers)


def generate_jp(image, metadata, contract):
    """Use the common callable signatures, resolving all addresses in JP."""
    image_sha = hashlib.sha256(image).hexdigest()
    metadata_sha = hashlib.sha256(metadata).hexdigest()
    assert image_sha == '32177423acdecfa39fce1c7ed9d4f18d6ad57ed980b39d5967229a5c56221e6a'
    assert metadata_sha == '63d7e0630bcb579bcdc8022e2d549409634521c1ec9a15b62f1887bc15574b82'
    r = JpRegistry(image, metadata)
    assert r.unpack('<QQ', r.CODE_REGISTRATION) == (114272, r.METHOD_POINTERS)

    def read_at(address, size=32):
        offset = r.off(address)
        return image[offset:offset + size]

    methods = {}
    for key, row in contract['methods'].items():
        owner, name = row['ownerFullName'], row['method_name']
        if 'generic_argument' in row:
            methods[key] = r.closed_method(owner, name, row['generic_argument'])
        else:
            methods[key] = r.resolve_method(owner, name, row['is_static'], row['return_type'], row['parameter_types'])
        assert methods[key]['va'], f'No JP AOT body for {owner}.{name}'
    fields = {key: r.resolve_field(row['ownerFullName'], row['field_name'], row['type'], row['size'])
              for key, row in contract['fields'].items()}
    classes = {key: r.class_row(r.by_name[key]) for key in contract['classes']}
    for name, size in [('Unity.Jobs.JobHandle', 16), ('UnityEngine.SceneManagement.Scene', 4),
                       ('UnityEngine.Vector3', 12), ('UnityEngine.Quaternion', 16), ('UnityEngine.Rect', 16),
                       ('UnityEngine.Rendering.RenderTargetIdentifier', 40), ('LLAS.MBus.Live.PauseMessage', 1),
                       ('System.Runtime.InteropServices.GCHandle', 4),
                       ('LLAS.Components.Members.SwingBoneTransformBuffer', 96),
                       ('LLAS.Components.Members.SwingColliderTransformBuffer', 64)]:
        actual = r.class_row(r.by_name[name])
        assert actual['value_size'] == size, f'JP value ABI differs for {name}'
        classes.setdefault(name, actual)
    assert fields['knee_r']['offset'] == fields['knee_l']['offset'] + 12
    annotate_job_handle_abi(methods['job_complete'], read_at, 0x103917C4C, (0x1014856FC, 0x10148573C))

    def native_pin(address, **proof):
        return dict(va=hex(address), first32hex=read_at(address).hex(), **proof)

    # Native targets are anchored by original JP callers or the registration
    # tables. These checks keep the call contracts tied to the exact IPA.
    helpers = {
        'initialize_metadata': (0x101035ED4, 'Original generated managed method initialization calls'),
        'object_new': (0x101012BF0, 'Original generated managed CLR object allocation calls'),
        'particle_wake': (0x100610284, 'Original JP particle system culling wake, BL at 0x100622b14'),
        'clock_now': (0x100A90040, 'Original JP TimeManager.Update, BL at 0x1008129a8'),
    }
    for call, name in [(0x100622B14, 'particle_wake'), (0x1008129A8, 'clock_now')]:
        assert branch_target(call, r.unpack('<I', call)[0], link=True) == helpers[name][0]
    native = {name: native_pin(address, original_call_contract=proof) for name, (address, proof) in helpers.items()}
    for key, owner, method, is_static, result, params in [
        ('type_from_handle', 'System.Type', 'GetTypeFromHandle', True, 'System.Type', ['System.RuntimeTypeHandle']),
        ('is_instance', 'System.RuntimeType', 'IsInstanceOfType', False, 'System.Boolean', ['System.Object']),
        ('gchandle_alloc', 'System.Runtime.InteropServices.GCHandle', 'Alloc', True, 'System.Runtime.InteropServices.GCHandle', ['System.Object']),
        ('gchandle_get_target', 'System.Runtime.InteropServices.GCHandle', 'GetTarget', True, 'System.Object', ['System.Int32']),
        ('gchandle_free', 'System.Runtime.InteropServices.GCHandle', 'FreeHandle', True, 'System.Void', ['System.Int32']),
        ('white_texture', 'UnityEngine.Texture2D', 'get_whiteTexture', True, 'UnityEngine.Texture2D', []),
        ('object_instance_id', 'UnityEngine.Object', 'GetInstanceID', False, 'System.Int32', []),
    ]:
        native[key] = r.resolve_method(owner, method, is_static, result, params)
    native['object_alive'] = methods['alive']
    add = 0x1023033BC
    call = 0x10147B650
    branch = r.unpack('<I', call)[0]
    assert branch_target(call, branch, link=True) == add
    size_word, items_word = r.unpack('<II', add + 0x20)
    assert (size_word, items_word) == (0xB9401816, 0xF9400817)
    fields['list_items'].update(offset=16, metadata_open_generic_offset=0, layout_proof='JP SetRenderTextures -> shared List.Add -> ldr x23,[x0,#0x10]')
    fields['list_size'].update(offset=24, metadata_open_generic_offset=0, layout_proof='JP SetRenderTextures -> shared List.Add -> ldr w22,[x0,#0x18]')
    native['reference_list_add'] = native_pin(add, command_buffer_call_va=hex(call), command_buffer_call_word=hex(branch),
        size_load_va=hex(add + 0x20), size_load_word=hex(size_word), items_load_va=hex(add + 0x24), items_load_word=hex(items_word))
    return dict(schema=1, region='JP', image_sha256=image_sha, metadata_sha256=metadata_sha,
        registration_va=hex(r.REGISTRATION), code_registration_va=hex(r.CODE_REGISTRATION),
        method_pointer_table_va=hex(r.METHOD_POINTERS),
        registrations={name: dict(count=pair[0], pointer=hex(pair[1])) for name, pair in
                       [('types', r.raw_types), ('field_offsets', r.offsets), ('type_sizes', r.sizes)]},
        native=native, methods=methods, fields=fields, classes=classes, queue=generate_jp_queue(r, native_pin), missing=[])


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--ipa', type=Path, required=True)
    p.add_argument('--region', choices=('GL', 'JP'), default='GL')
    p.add_argument('--contract', type=Path, default=Path(__file__).resolve().parents[2] / 'ci/sifas_mv_export/android/android_mv_game_bindings.cpp')
    p.add_argument('--out', type=Path)
    a = p.parse_args()
    native = Path(__file__).resolve().parents[1] / 'native'
    app = 'allstars' if a.region == 'JP' else 'global'
    with zipfile.ZipFile(a.ipa) as z:
        image = z.read(f'Payload/{app}.app/{app}')
        metadata = z.read(f'Payload/{app}.app/Data/Managed/Metadata/global-metadata.dat')
    if a.region == 'JP':
        contract = json.loads((native / 'SIFASMVStaticProfile.json').read_text())
        result = generate_jp(image, metadata, contract)
        output = a.out or native / 'SIFASMVStaticProfileJP.json'
    else:
        result = generate(image, metadata, a.contract.read_text())
        output = a.out or native / 'SIFASMVStaticProfile.json'
    output.write_text(json.dumps(result, indent=2) + '\n')
    print(json.dumps(dict(methods=len(result['methods']), fields=len(result['fields']), classes=len(result['classes']), missing=result['missing'])))
    return bool(result['missing'])


if __name__ == '__main__':
    raise SystemExit(main())
