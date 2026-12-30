"""Read an iOS game executable, its il2cpp metadata (version 24) and its Objective-C classes as plain data.

Nothing is loaded or run. Tables are found by their contents, so the same code
works for the Global and the Japanese image and holds no address of either."""
import bisect
import functools
import hashlib
import struct
import zipfile

PRIMITIVES = {1: 'System.Void', 2: 'System.Boolean', 3: 'System.Char', 4: 'System.SByte', 5: 'System.Byte',
              6: 'System.Int16', 7: 'System.UInt16', 8: 'System.Int32', 9: 'System.UInt32', 10: 'System.Int64',
              11: 'System.UInt64', 12: 'System.Single', 13: 'System.Double', 14: 'System.String',
              22: 'System.TypedReference', 24: 'System.IntPtr', 25: 'System.UIntPtr', 28: 'System.Object'}
VALUETYPE, CLASS, VAR, ARRAY, GENERICINST, SZARRAY, PTR, MVAR = 0x11, 0x12, 0x13, 0x14, 0x15, 0x1d, 0x0f, 0x1e
TYPE_ROW, METHOD_ROW = struct.Struct('<19i8H2I'), struct.Struct('<10iI4H')
STATIC, LITERAL = 0x10, 0x40
USAGES = {1: 'class', 2: 'type', 3: 'method', 4: 'field', 5: 'text', 6: 'closed method'}


def need(condition, message):
    if not condition:
        raise ValueError(message)


def signed(value, bits):
    return value - (1 << bits) if value >> (bits - 1) else value


def branch(pc, word):
    """The target of a B or BL."""
    return pc + 4 * signed(word & 0x3FFFFFF, 26)


class MachO:
    def __init__(self, data):
        self.data = data
        need(struct.unpack_from('<II', data) == (0xFEEDFACF, 0x100000C), 'Not a thin ARM64 Mach-O')
        self.sha256 = hashlib.sha256(data).hexdigest()
        self.segments, self.sections, self.code, self.uuid, self.starts = [], {}, [], None, None
        at = 32
        for _ in range(struct.unpack_from('<I', data, 16)[0]):
            command, size = struct.unpack_from('<II', data, at)
            if command == 0x19:
                name = data[at + 8:at + 24].split(b'\0')[0].decode()
                va, vm, offset, length, _, initial, count, _ = struct.unpack_from('<4Q4I', data, at + 24)
                self.segments.append(dict(name=name, va=va, vm=vm, offset=offset, size=length, protection=initial))
                for i in range(count):
                    p = at + 72 + 80 * i
                    section, address, bytes_ = data[p:p + 16].split(b'\0')[0].decode(), *struct.unpack_from('<QQ', data, p + 32)
                    self.sections[name, section] = address, bytes_
                    if name == '__TEXT' and struct.unpack_from('<I', data, p + 64)[0] & 0x80000000:      # only instructions
                        self.code.append((address, address + bytes_))
            elif command == 0x1B:
                self.uuid = data[at + 8:at + 24].hex()
            elif command == 0x2:
                self.symbol_table = struct.unpack_from('<4I', data, at + 8)
            elif command == 0x26:
                self.starts = struct.unpack_from('<II', data, at + 8)
            at += size
        self.command_end = at
        self.base = next(s['va'] for s in self.segments if s['name'] == '__TEXT')

    def offset(self, va, size=1):
        for s in self.segments:
            if s['va'] <= va and va + size <= s['va'] + s['size']:
                return s['offset'] + va - s['va']
        raise ValueError(f'Unmapped address {va:#x}')

    def mapped(self, va, size=1):
        return any(s['va'] <= va and va + size <= s['va'] + s['size'] for s in self.segments)

    def executable(self, va):
        return any(start <= va < end for start, end in self.code)

    def read(self, va, size):
        at = self.offset(va, size)
        return self.data[at:at + size]

    def unpack(self, fmt, va):
        return struct.unpack(fmt, self.read(va, struct.calcsize(fmt)))

    def ptr(self, va):
        return self.unpack('<Q', va)[0]

    def text(self, va):
        at = self.offset(va)
        return self.data[at:self.data.index(0, at)].decode('utf-8', 'replace')

    def find(self, pattern, step=8):
        """Every address in the data segment where these bytes start."""
        for s in self.segments:
            if s['name'] != '__DATA':
                continue
            at, end = s['offset'], s['offset'] + s['size']
            while (at := self.data.find(pattern, at, end)) >= 0:
                va = s['va'] + at - s['offset']
                if va % step == 0:
                    yield va
                at += 1

    # functions -----------------------------------------------------------------
    @functools.cached_property
    def functions(self):
        """The start of every function, from LC_FUNCTION_STARTS, and the end of every code section."""
        at, end = self.starts[0], sum(self.starts)
        address, result = self.base, []
        while at < end:
            value = shift = 0
            while True:
                byte = self.data[at]
                at += 1
                value |= (byte & 127) << shift
                shift += 7
                if not byte & 128:
                    break
            if not value:
                break
            address += value
            result.append(address)
        return sorted({a for a in result if self.executable(a)} | {end for _, end in self.code})

    def function(self, va):
        """The start of the function that holds this address."""
        return self.functions[bisect.bisect_right(self.functions, va) - 1]

    def bounds(self, va):
        """The end of the function at va; None when no function starts there."""
        i = bisect.bisect_left(self.functions, va)
        return self.functions[i + 1] if i + 1 < len(self.functions) and self.functions[i] == va else None

    @functools.cached_property
    def branches(self):
        """{target: [(address, is a call)]} of every direct B and BL that leaves its own function."""
        found = {}
        for start, end in self.code:
            at = self.offset(start)
            for i, word in enumerate(memoryview(self.data)[at:at + (end - start) // 4 * 4].cast('I')):
                if word & 0x7C000000 == 0x14000000:
                    target = branch(start + 4 * i, word)
                    if word >> 31 or self.bounds(target):
                        found.setdefault(target, []).append((start + 4 * i, bool(word >> 31)))
        return found

    @functools.cached_property
    def symbols(self):
        """{name: address} of the defined symbols."""
        at, count, strings, _ = self.symbol_table
        result = {}
        for i in range(count):
            name, kind, _, _, value = struct.unpack_from('<IBBHQ', self.data, at + 16 * i)
            if kind & 0xE0 == 0 and kind & 0xE == 0xE:
                result[self.data[strings + name:self.data.index(0, strings + name)].decode()] = value
        return result

    # Objective-C ---------------------------------------------------------------
    @functools.cached_property
    def objc(self):
        """{(class, '+' or '-', selector): (implementation, type encoding)}."""
        start, size = self.sections.get(('__DATA', '__objc_classlist')) or self.sections['__DATA_CONST', '__objc_classlist']
        result = {}
        for i in range(size // 8):
            cls = self.ptr(start + 8 * i)
            for sign, one in (('-', cls), ('+', self.ptr(cls))):
                data = self.ptr(one + 32) & ~7
                name, methods = self.text(self.ptr(data + 24)), self.ptr(data + 32)
                if not methods:
                    continue
                entry, count = self.unpack('<II', methods)
                need(entry & 0xFFFF == 24, 'Objective-C method list format')
                for j in range(count):
                    selector, encoding, code = self.unpack('<QQQ', methods + 8 + 24 * j)
                    result[name, sign, self.text(selector)] = code, self.text(encoding)
        return result


class Image(MachO):
    def __init__(self, native, metadata):
        super().__init__(native)
        self.metadata = metadata
        self.metadata_sha256 = hashlib.sha256(metadata).hexdigest()
        self.h = struct.unpack_from('<68I', metadata)
        need(self.h[:2] == (0xFAB11BAF, 24), 'Metadata version 24 expected')
        self.types = [self._type(i) for i in range(self.h[41] // TYPE_ROW.size)]
        self.methods = [self._method(i) for i in range(self.h[13] // METHOD_ROW.size)]
        self._registrations()
        self.by_name = {}
        for t in self.types:
            self.by_name.setdefault(self.full(t), []).append(t)

    @functools.lru_cache(None)
    def s(self, index):
        need(0 <= index < self.h[7], 'String index')
        at = self.h[6] + index
        return self.metadata[at:self.metadata.index(0, at)].decode()

    def _type(self, i):
        t = TYPE_ROW.unpack_from(self.metadata, self.h[40] + TYPE_ROW.size * i)
        return dict(index=i, name=self.s(t[0]), namespace=self.s(t[1]), type=t[2], declaring=t[4], parent=t[5],
                    first_field=t[11], first_method=t[12], first_nested=t[15], methods=t[19], fields=t[21], nested=t[23])

    def _method(self, i):
        t = METHOD_ROW.unpack_from(self.metadata, self.h[12] + METHOD_ROW.size * i)
        return dict(index=i, name=self.s(t[0]), owner=t[1], result=t[2], first=t[3], generic=t[4], pointer=t[5],
                    flags=t[11], params=t[14])

    def _registrations(self):
        count, found = len(self.types), []
        # Eight (count, table) pairs. fieldOffsets and typeDefinitionsSizes, the 6th and 7th, count every type.
        for va in self.find(struct.pack('<Q', count)):
            if not self.mapped(va - 80, 128):
                continue
            pairs = [self.unpack('<QQ', va - 80 + 16 * i) for i in range(8)]
            if pairs[5][0] == pairs[6][0] == count and all(self.mapped(p) for n, p in pairs if n):
                found.append((va - 80, pairs))
        need(len(found) == 1, 'One metadata registration expected')
        self.metadata_registration, pairs = found[0]
        (self.generic_classes, self.generic_insts, self.generic_methods, self.raw_types, self.method_specs,
         self.field_offsets, self.type_sizes, self.metadata_usages) = pairs
        # methodPointers holds one entry for every method that has code.
        last, found = max(m['pointer'] for m in self.methods) + 1, []
        for va in self.find(struct.pack('<Q', last)):
            if not self.mapped(va, 64):
                continue
            pairs = [self.unpack('<QQ', va + 16 * i) for i in range(4)]
            n, table = pairs[0]
            if self.mapped(table, n * 8) and all(self.executable(self.ptr(table + 8 * i)) for i in (0, 1, n // 2, n - 1)):
                found.append((va, pairs))
        need(len(found) == 1, 'One code registration expected')
        self.code_registration, pairs = found[0]
        self.method_pointers, _, self.generic_pointers, self.invokers = pairs

    # types ----------------------------------------------------------------------
    def raw(self, index):
        need(0 <= index < self.raw_types[0], 'Type index')
        return self.ptr(self.raw_types[1] + index * 8)

    def type_at(self, address):
        data, bits = self.unpack('<QI', address)
        return data, bits >> 16 & 255, bits & 0xFFFF, bool(bits & 1 << 30)

    def arguments(self, inst):
        count, = self.unpack('<I', inst)
        table = self.ptr(inst + 8)
        return tuple(self.ptr(table + 8 * i) for i in range(count))

    @functools.lru_cache(None)
    def full_name(self, index):
        t = self.types[index]
        if t['declaring'] >= 0:
            outer = self.type_at(self.raw(t['declaring']))[0] & 0xFFFFFFFF
            return self.full_name(outer) + '/' + t['name']
        return t['namespace'] + '.' + t['name'] if t['namespace'] else t['name']

    def full(self, t):
        return self.full_name(t['index'])

    @functools.lru_cache(None)
    def name_at(self, address):
        data, kind, _, byref = self.type_at(address)
        if kind in PRIMITIVES:
            name = PRIMITIVES[kind]
        elif kind in (VALUETYPE, CLASS):
            name = self.full(self.types[data & 0xFFFFFFFF])
        elif kind in (SZARRAY, PTR):
            name = self.name_at(data) + ('[]' if kind == SZARRAY else '*')
        elif kind == ARRAY:
            name = self.name_at(self.ptr(data)) + '[' + ',' * (self.unpack('<B', data + 8)[0] - 1) + ']'
        elif kind == GENERICINST:
            definition, inst = self.unpack('<i', data)[0], self.ptr(data + 8)
            name = self.full(self.types[definition]) + '<' + ','.join(map(self.name_at, self.arguments(inst) if inst else ())) + '>'
        elif kind in (VAR, MVAR):
            name = ('!' if kind == VAR else '!!') + str(struct.unpack_from('<iihhHH', self.metadata, self.h[26] + (data & 0xFFFFFFFF) * 16)[4])
        else:
            raise ValueError(f'Unsupported type {kind:#x}')
        return name + ('&' if byref else '')

    def name(self, index):
        return self.name_at(self.raw(index))

    def find_type(self, name):
        found = self.by_name.get(name, [])
        need(len(found) == 1, f'One class expected: {name} ({len(found)})')
        return found[0]

    def class_type(self, name):
        """The Il2CppType every StaticClass pin holds: that of the type definition itself."""
        t = self.find_type(name)
        data, kind, _, byref = self.type_at(self.raw(t['type']))
        need(data & 0xFFFFFFFF == t['index'] and kind in (VALUETYPE, CLASS) and not byref or kind in PRIMITIVES, 'Type of ' + name)
        return self.raw(t['type'])

    def size(self, t):
        """(instance size with the object header, native size, static size) of a type definition."""
        return self.unpack('<III', self.ptr(self.type_sizes[1] + 8 * t['index']))

    # members --------------------------------------------------------------------
    def methods_of(self, t):
        return self.methods[t['first_method']:t['first_method'] + t['methods']] if t['methods'] else []

    def signature(self, m):
        parameters = [struct.unpack_from('<iii', self.metadata, self.h[22] + 12 * (m['first'] + i))[2] for i in range(m['params'])]
        return (self.full_name(m['owner']), m['name'], bool(m['flags'] & STATIC), self.name(m['result']), tuple(map(self.name, parameters)))

    def label(self, m):
        owner, name, static, result, parameters = self.signature(m)
        return f"{'static ' if static else ''}{result} {owner}::{name}({', '.join(parameters)})"

    def address(self, m):
        return self.ptr(self.method_pointers[1] + 8 * m['pointer']) if m['pointer'] >= 0 else 0

    @functools.cached_property
    def by_address(self):
        """{code: [method]} of the methods with code of their own."""
        table = struct.unpack(f'<{self.method_pointers[0]}Q', self.read(self.method_pointers[1], 8 * self.method_pointers[0]))
        result = {}
        for m in self.methods:
            if m['pointer'] >= 0:
                result.setdefault(table[m['pointer']], []).append(m)
        return result

    @functools.cached_property
    def by_label(self):
        result = {}
        for m in self.methods:
            result.setdefault(self.label(m), []).append(m)
        return result

    def spec_label(self, index):
        definition, *insts = self.unpack('<iii', self.method_specs[1] + 12 * index)
        owner, own = ['<' + ', '.join(map(self.name_at, self.arguments(self.ptr(self.generic_insts[1] + 8 * i)))) + '>' if i >= 0 else ''
                      for i in insts]
        return self.label(self.methods[definition]) + (' of ' + owner if owner else '') + (' with ' + own if own else '')

    @functools.cached_property
    def closed(self):
        """{label of a compiled generic method: its code}, and the reverse."""
        pointers = struct.unpack(f'<{self.generic_pointers[0]}Q', self.read(self.generic_pointers[1], 8 * self.generic_pointers[0]))
        forward, back = {}, {}
        for spec, code, _ in struct.iter_unpack('<iii', self.read(self.generic_methods[1], 12 * self.generic_methods[0])):
            if pointers[code]:
                name = self.spec_label(spec)
                forward[name] = pointers[code]
                back.setdefault(pointers[code], []).append(name)
        return forward, back

    def fields_of(self, t):
        table, result = self.ptr(self.field_offsets[1] + 8 * t['index']), []
        for i in range(t['fields']):
            name, kind, _ = struct.unpack_from('<iii', self.metadata, self.h[24] + 12 * (t['first_field'] + i))
            attributes = self.type_at(self.raw(kind))[2]
            result.append(dict(name=self.s(name), type=self.name(kind), static=bool(attributes & STATIC), literal=bool(attributes & LITERAL),
                               index=t['first_field'] + i, offset=self.unpack('<i', table + 4 * i)[0] if table else None))
        return result

    @functools.cached_property
    def defaults(self):
        result = {}
        for i in range(self.h[17] // 12):
            field, kind, data = struct.unpack_from('<iii', self.metadata, self.h[16] + 12 * i)
            fmt = {5: '<B', 4: '<b', 6: '<h', 7: '<H', 8: '<i', 9: '<I', 10: '<q'}.get(self.type_at(self.raw(kind))[1])
            result[field] = struct.unpack_from(fmt, self.metadata, self.h[18] + data)[0] if fmt else None
        return result

    def shape(self, t):
        """Everything of a class that code may rely on, without addresses."""
        return ([self.signature(m)[1:] + (m['flags'],) for m in self.methods_of(t)],
                [(f['name'], f['type'], f['static'], f['offset'], self.defaults.get(f['index'])) for f in self.fields_of(t)],
                self.size(t), self.name(t['parent']) if t['parent'] >= 0 else None)

    # metadata usage --------------------------------------------------------------
    def usage_text(self, source):
        kind, index = source >> 29, source & 0x1FFFFFFF
        if kind in (1, 2):
            name = self.name(index)
        elif kind == 3:
            name = self.label(self.methods[index])
        elif kind == 4:
            owner, field = struct.unpack_from('<ii', self.metadata, self.h[52] + 8 * index)
            outer = self.name(owner)
            t = self.types[self.type_at(self.raw(owner))[0] & 0xFFFFFFFF] if '<' not in outer else None
            name = outer + '.' + (self.fields_of(t)[field]['name'] if t else str(field))
        elif kind == 5:
            size, at = struct.unpack_from('<II', self.metadata, self.h[2] + 8 * index)
            name = self.metadata[self.h[4] + at:self.h[4] + at + size].decode('utf-8', 'replace')
        else:
            need(kind == 6, 'Usage kind')
            name = self.spec_label(index)
        return USAGES[kind] + ' ' + name

    @functools.cached_property
    def cells(self):
        """{address of a usage cell: what the game puts there}."""
        rows = list(struct.iter_unpack('<II', self.metadata[self.h[50]:self.h[50] + self.h[51]]))
        count = max(destination for destination, _ in rows) + 1       # more than the registration's own count
        table = struct.unpack(f'<{count}Q', self.read(self.metadata_usages[1], 8 * count))
        return {table[destination]: source for destination, source in rows}

    def usage_list(self, index):
        """What one call of the metadata initializer fills in: {cell: text}."""
        start, count = struct.unpack_from('<II', self.metadata, self.h[48] + 8 * index)
        table, result = self.metadata_usages[1], {}
        for i in range(start, start + count):
            destination, source = struct.unpack_from('<II', self.metadata, self.h[50] + 8 * i)
            result[self.ptr(table + 8 * destination)] = self.usage_text(source)
        return result

    def usage_lists(self):
        return self.h[49] // 8


def from_ipa(path):
    with zipfile.ZipFile(path) as ipa:
        mains = {n for n in ipa.namelist() if n.startswith('Payload/') and n.count('/') == 2 and n.split('/')[1] == n.split('/')[2] + '.app'}
        need(len(mains) == 1, 'One app executable expected')
        main, = mains
        folder = main.rsplit('/', 1)[0]
        image = Image(ipa.read(main), ipa.read(folder + '/Data/Managed/Metadata/global-metadata.dat'))
        name = folder + '/Frameworks/SIFASFeatures.dylib'
        return image, MachO(ipa.read(name)) if name in ipa.namelist() else None
