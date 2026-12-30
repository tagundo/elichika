#!/usr/bin/env python3
"""Turn the GLES3 Shader objects of an Android bundle into iOS Metal ones.

Unity 2018.4 stores both platforms as text: GLSL ES 3.00 on Android (platform
9) and MSL source on iOS (platform 14). The same shader has the same serialized
form on both, apart from the programs and the parameter tables that Metal needs
and GLES asks the driver for. This module translates the program text and
rebuilds those tables the way the stock iOS bundles have them.

    python3 sifac_metal_shaders.py IN.unity OUT.unity
"""
from __future__ import annotations

import copy
import hashlib
import re
import struct
import sys

GLES3, METAL = 9, 14
IOS_TARGET = 9
PROGRAM_VERSION = 0x0C0741A6
VERTEX, FRAGMENT = 23, 24
STAGES = ('progVertex', 'progFragment', 'progGeometry', 'progHull', 'progDomain')


class ShaderError(ValueError):
    pass


def need(ok, reason):
    if not ok:
        raise ShaderError(reason)


# ---------------------------------------------------------------- containers

class Program:
    """One serialized subprogram (ShaderSubProgram) of a platform blob."""

    def __init__(self, kind, code, keywords=(), channels=(), source_map=0, groups=(), binds=(),
                 stats=(0, 0, 0, 0), version=PROGRAM_VERSION):
        self.kind, self.code, self.keywords = kind, code, list(keywords)
        self.channels, self.source_map = list(channels), source_map
        # Constant buffers: (name, size, [(param, type, rows, columns, matrix, array, offset)])
        self.groups = list(groups)
        # (name, 0, slot, sampler, dimension << 1 | multisampled), (name, 1 | 2, slot, 0)
        self.binds = list(binds)
        self.stats, self.version = tuple(stats), version

    @classmethod
    def parse(cls, raw):
        at = 0

        def number():
            nonlocal at
            value, = struct.unpack_from('<I', raw, at)
            at += 4
            return value

        def data():
            nonlocal at
            size = number()
            value = raw[at:at + size]
            need(len(value) == size, 'Truncated shader program')
            at += size + (-size & 3)
            return value

        def text():
            return data().decode('utf-8')

        version = number()
        need(version == PROGRAM_VERSION, 'Unknown shader program version')
        kind = number()
        stats = [number() for _ in range(4)]
        keywords = [text() for _ in range(number())]
        code = data()
        source_map = number()
        channels = [(number(), number()) for _ in range(number())]
        groups = []
        for _ in range(number()):
            name, size = text(), number()
            rows = [(text(), *[number() for _ in range(6)]) for _ in range(number())]
            need(number() == 0, 'Shader structure parameters are not supported')
            groups.append((name, size, rows))
        binds = []
        for _ in range(number()):
            name, what = text(), number()
            binds.append((name, what, *[number() for _ in range(2 if what else 3)]))
        need(at == len(raw), 'Unexpected shader program data')
        return cls(kind, code, keywords, channels, source_map, groups, binds, stats, version)

    def pack(self):
        out = bytearray()

        def number(*values):
            out.extend(struct.pack('<%dI' % len(values), *values))

        def data(value):
            number(len(value))
            out.extend(value + bytes(-len(value) & 3))

        def text(value):
            data(value.encode('utf-8'))

        number(self.version, self.kind, *self.stats, len(self.keywords))
        for word in self.keywords:
            text(word)
        data(self.code)
        number(self.source_map, len(self.channels))
        for pair in self.channels:
            number(*pair)
        number(len(self.groups))
        for name, size, rows in self.groups:
            text(name)
            number(size, len(rows))
            for row in rows:
                text(row[0])
                number(*row[1:])
            number(0)
        number(len(self.binds))
        for row in self.binds:
            text(row[0])
            number(*row[1:])
        return bytes(out)


# Every stock iOS program starts with these 48 bytes: magic, offset and count of
# the entry name, offset of the source text, and the entry name itself.
METAL_HEADER = struct.pack('<9I', 0xF00DCAFE, 36, 2, 48, 0, 0, 0, 0, 0) + b'xlatMtlMain\0'


def metal_source(code):
    need(code.startswith(METAL_HEADER), 'Not a Metal source program')
    return code[len(METAL_HEADER):].decode('utf-8')


def parse_blob(raw):
    """Return the programs of one decompressed platform blob and their file order."""
    count, = struct.unpack_from('<I', raw)
    table = [struct.unpack_from('<II', raw, 4 + 8 * i) for i in range(count)]
    order = sorted(range(count), key=lambda i: table[i][0])
    at = 4 + 8 * count
    for i in order:
        need(table[i][0] == at, 'Unexpected gap between shader programs')
        at += table[i][1]
    need(at == len(raw), 'Unexpected shader blob size')
    return [Program.parse(raw[a:a + n]) for a, n in table], order


def pack_blob(programs, order=None):
    parts = [p.pack() for p in programs]
    at = 4 + 8 * len(parts)
    table = [None] * len(parts)
    body = []
    for i in order if order is not None else range(len(parts)):
        table[i] = struct.pack('<II', at, len(parts[i]))
        body.append(parts[i])
        at += len(parts[i])
    return struct.pack('<I', len(parts)) + b''.join(table) + b''.join(body)


def platform_blob(tree, platform):
    import lz4.block
    i = tree['platforms'].index(platform)
    start, size = tree['offsets'][i], tree['compressedLengths'][i]
    return lz4.block.decompress(bytes(tree['compressedBlob'][start:start + size]),
                                uncompressed_size=tree['decompressedLengths'][i])


# ----------------------------------------------------------------- GLSL input

_TOKEN = re.compile(
    r'\s+|(?P<n>(?:\d+\.\d*|\.\d+|\d+(?=[eE]))(?:[eE][-+]?\d+)?[fF]?)'
    r'|(?P<i>0[xX][0-9a-fA-F]+[uU]?|\d+[uU]?)|(?P<w>[A-Za-z_]\w*)'
    r'|(?P<o><<=|>>=|\+\+|--|<<|>>|<=|>=|==|!=|&&|\|\||\^\^|[-+*/%&|^]=|[-+*/%&|^~!<>=?:;,.(){}\[\]])')
_COMMENT = re.compile(r'//[^\n]*|/\*.*?\*/', re.S)


def preprocess(source, defines):
    """Resolve the few conditionals these shaders use and drop the directives."""
    source = _COMMENT.sub(lambda m: '\n' if m.group().startswith('/*') and '\n' in m.group() else ' ', source)
    out, stack = [], []
    for line in source.split('\n'):
        word = line.lstrip()
        if not word.startswith('#'):
            if all(stack):
                out.append(line)
            continue
        parts = word[1:].split(None, 1)
        name = parts[0] if parts else ''
        rest = parts[1].strip() if len(parts) > 1 else ''
        if name in ('ifdef', 'ifndef'):
            stack.append((rest in defines) == (name == 'ifdef'))
        elif name == 'else':
            need(stack, 'Unmatched shader conditional')
            stack[-1] = not stack[-1]
        elif name == 'endif':
            need(stack, 'Unmatched shader conditional')
            stack.pop()
        elif all(stack):
            need(name in ('version', 'extension'), 'Unknown shader directive ' + name)
    need(not stack, 'Unfinished shader conditional')
    return '\n'.join(out)


def tokenize(source):
    out, at = [], 0
    for m in _TOKEN.finditer(source):
        need(m.start() == at, 'Unknown shader character %r' % source[at:at + 1])
        at = m.end()
        if m.lastgroup:
            out.append((m.lastgroup, m.group()))
    need(at == len(source), 'Unknown shader character %r' % source[at:at + 1])
    out.append(('e', ''))
    return out


# ----------------------------------------------------------------- MSL output
#
# A type is (base, size): f i u b with 1..4 components, 'm' with (columns, rows),
# 't' with a texture shape, 'S' with a structure name, 'a' with (element, count).
# A precision is 'h' (highp, float), 'm' (mediump and lowp, half) or None for an
# expression made of literals only, which takes the precision of its surroundings.

SCALARS = {'float': 'f', 'int': 'i', 'uint': 'u', 'bool': 'b'}
TYPES = {name: (base, 1) for name, base in SCALARS.items()}
for _n in (2, 3, 4):
    TYPES.update({'vec%d' % _n: ('f', _n), 'ivec%d' % _n: ('i', _n), 'uvec%d' % _n: ('u', _n),
                  'bvec%d' % _n: ('b', _n), 'mat%d' % _n: ('m', (_n, _n))})
    TYPES.update({'mat%dx%d' % (_n, _k): ('m', (_n, _k)) for _k in (2, 3, 4)})
TYPES.update(sampler2D=('t', '2d'), samplerCube=('t', 'cube'), sampler2DArray=('t', '2d_array'))
TYPES['void'] = ('v', 0)
PRECISION = {'highp': 'h', 'mediump': 'm', 'lowp': 'm'}
MSL_BASE = {'i': 'int', 'u': 'uint', 'b': 'bool'}
DIMENSION = {'2d': 2, 'cube': 4, '2d_array': 5}

# Words of MSL and C++ and names used by the generated code. A shader's own
# variable or function with such a name gets a suffix.
RESERVED = set('''
    alignas alignof and asm auto bitand bitor catch char class compl concept const_cast constexpr
    decltype default delete double dynamic_cast enum explicit export extern friend goto inline long
    mutable namespace new noexcept not nullptr operator or private protected public register
    reinterpret_cast requires short signed sizeof static static_assert static_cast template this
    throw try typedef typeid typename union unsigned using virtual volatile wchar_t xor
    half half2 half3 half4 float2 float3 float4 int2 int3 int4 uint2 uint3 uint4 bool2 bool3 bool4
    float2x2 float3x3 float4x4 ushort uchar size_t vertex fragment kernel constant device thread
    threadgroup sampler texture texture2d texturecube texture2d_array metal access input output
    level bias gradient2d gradientcube fma rsqrt select as_type discard_fragment dfdx dfdy rint
    atan2 fmod extract_bits powr saturate VGlobals FGlobals UnityDrawCallInfo mtl_InstanceID
    mtl_FragCoord mtl_FrontFace main vec packed array simd user position color buffer
    '''.split())
METAL_FUNCTIONS = set('''
    abs absdiff addsat all any ceil clamp clz copysign cos cosh cospi cross ctz degrees distance
    divide dot exp exp10 exp2 fabs faceforward fdim floor fmax fmax3 fmedian3 fmin fmin3 fract frexp
    fwidth hadd ilogb isfinite isinf isnan isnormal isordered isunordered ldexp length
    length_squared distance_squared log log10 log2 mad24 madhi max max3 median3 min min3 mix modf
    mul24 mulhi normalize nextafter popcount pow powr radians reflect refract reverse_bits rhadd
    rotate round sign signbit sin sincos sinh sinpi smoothstep sqrt step subsat tan tanh tanpi trunc
    insert_bits transpose determinant
    '''.split())

HELPERS = {
    'glslMod': '''template <typename T, typename U> T glslMod(T x, U y)
{
    return x - y * floor(x / y);
}
''',
    # MSL has no inverse(). Gauss elimination with the largest pivot.
    'glslInverse': '''template <int N> matrix<float, N, N> glslInverse(matrix<float, N, N> m)
{
    float a[N][2 * N];
    for (int r = 0; r < N; r++)
        for (int c = 0; c < N; c++) {
            a[r][c] = m[c][r];
            a[r][c + N] = r == c ? 1.0 : 0.0;
        }
    for (int c = 0; c < N; c++) {
        int p = c;
        for (int r = c + 1; r < N; r++)
            if (abs(a[r][c]) > abs(a[p][c])) p = r;
        float d = 1.0 / a[p][c];
        for (int k = 0; k < 2 * N; k++) {
            float t = a[p][k];
            a[p][k] = a[c][k];
            a[c][k] = t * d;
        }
        for (int r = 0; r < N; r++) {
            if (r == c) continue;
            float f = a[r][c];
            for (int k = 0; k < 2 * N; k++) a[r][k] -= f * a[c][k];
        }
    }
    matrix<float, N, N> o;
    for (int r = 0; r < N; r++)
        for (int c = 0; c < N; c++) o[c][r] = a[r][c + N];
    return o;
}
''',
    # Written out so that the order of the edges behaves as in the GLSL drivers.
    'glslSmoothstep': '''template <typename T> T glslSmoothstep(T a, T b, T x)
{
    T t = clamp((x - a) / (b - a), T(0), T(1));
    return t * t * (T(3) - T(2) * t);
}
'''}


def wider(*precisions):
    return 'h' if 'h' in precisions else 'm' if 'm' in precisions else None


def type_name(kind, precision='h'):
    base, size = kind
    if base == 'f':
        return ('half' if precision == 'm' else 'float') + (str(size) if size > 1 else '')
    if base == 'm':
        return 'float%dx%d' % size
    if base == 'S':
        return size + '_Type'
    need(base in MSL_BASE, 'Unsupported shader type')
    return MSL_BASE[base] + (str(size) if size > 1 else '')


class Value:
    """A translated expression. `text` is a function of the precision for literals."""
    __slots__ = ('kind', 'precision', 'text', 'form', 'parts', 'symbol')

    def __init__(self, kind, precision, text, form='', parts=(), symbol=None):
        self.kind, self.precision, self.text = kind, precision, text
        self.form, self.parts, self.symbol = form, parts, symbol

    def at(self, precision):
        """The text of this value in the given floating point precision."""
        if self.kind[0] != 'f':
            return self.text(precision or 'h') if callable(self.text) else self.text
        if self.precision is None:
            return self.text(precision or 'h')
        if precision is None or precision == self.precision:
            return self.text
        if self.form == 'group' and self.parts[0].form in ('group', 'negative', 'name', 'product', 'sum', 'difference'):
            return '(' + self.parts[0].at(precision) + ')'
        if self.form == 'negative':
            return '-' + self.parts[0].at(precision)
        if self.form in ('product', 'sum', 'difference') and precision == 'h' and self.kind[0] == 'f':
            # As the stock programs do: a result that is kept as float is computed as float.
            a, b, word = self.parts
            return '%s %s %s' % (a.at(precision), word, b.at(precision))
        if self.form == 'splat':
            return '%s(%s)' % (type_name(self.kind, precision), self.parts[0].at(None))
        return '%s(%s)' % (type_name(self.kind, precision), self.text)

    def tight(self, precision):
        """As `at`, for a place next to an operator."""
        text = self.at(precision)
        return text if self.form in ('name', 'call', 'group', 'number', 'splat') else '(' + text + ')'

    def spread(self, size, precision):
        """As `at`, with a scalar repeated into a vector where MSL wants equal types."""
        if self.kind[1] == size:
            return self.at(precision)
        need(self.kind[1] == 1, 'Mismatched shader vector sizes')
        if self.precision is None and self.form == 'number':
            return '%s(%s)' % (type_name((self.kind[0], size), precision), self.parts[0])
        return '%s(%s)' % (type_name((self.kind[0], size), precision), self.at(precision))


class Symbol:
    __slots__ = ('name', 'kind', 'precision', 'text', 'owner', 'constant')

    def __init__(self, name, kind, precision, text, owner=None, constant=False):
        self.name, self.kind, self.precision, self.text = name, kind, precision, text
        # What a function must be handed to reach this name: a parameter key of the stage.
        self.owner, self.constant = owner, constant


class Function:
    __slots__ = ('name', 'result', 'precision', 'params', 'uses')

    def __init__(self, name, result, precision, params):
        self.name, self.result, self.precision, self.params = name, result, precision, params
        self.uses = {}


UNARY = {n: n for n in '''sin cos tan asin acos sinh cosh tanh asinh acosh atanh exp log exp2 log2
    sqrt abs sign floor trunc round ceil fract'''.split()}
UNARY.update(inversesqrt='rsqrt', roundEven='rint', dFdx='dfdx', dFdy='dfdy', fwidth='fwidth')
COMPARE = dict(lessThan='<', lessThanEqual='<=', greaterThan='>', greaterThanEqual='>=', equal='==',
               notEqual='!=')
POWER = {word: i for i, words in enumerate(('||', '^^', '&&', '|', '^', '&', '== !=', '< > <= >=', '<< >>',
                                              '+ -', '* / %'), 1) for word in words.split()}
COMPONENTS = {c: i for word in ('xyzw', 'rgba', 'stpq') for i, c in enumerate(word)}

HEAD = '''#include <metal_stdlib>
#include <metal_texture>
using namespace metal;

#if !(__HAVE_FMA__)
#define fma(a,b,c) ((a) * (b) + (c))
#endif

'''
REMAP = '''#ifndef XLT_REMAP_O
	#define XLT_REMAP_O {0, 1, 2, 3, 4, 5, 6, 7}
#endif
constexpr constant uint xlt_remap_o[] = XLT_REMAP_O;
'''
# HLSLcc's own names in front of a varying or an attribute carry no meaning in MSL.
_PREFIX = re.compile(r'(?:vs|in|gs)_(?=[A-Z]+\d+$)')


class Translator:
    """GLSL ES 3.00 for one stage to MSL. Everything is typed, because MSL converts
    neither between half and float vectors nor from a scalar to a vector argument."""

    def __init__(self, source, stage):
        self.stage = stage
        source = preprocess(source, {'VERTEX' if stage == VERTEX else 'FRAGMENT'})
        self.tokens = tokenize(clip_space(source) if stage == VERTEX else depth_space(source))
        self.at = 0
        self.block = 'VGlobals' if stage == VERTEX else 'FGlobals'
        self.default = {'f': 'h', 't': 'm'}
        self.uniforms, self.draw, self.textures, self.buffers = [], [], [], []
        self.inputs, self.outputs = [], []
        self.globals, self.structs, self.functions = [], {}, {}
        self.scopes = [{}]
        self.used, self.helpers = {}, set()
        self.constants, self.bodies = [], []
        self.temporary = 0
        self.before, self.after = None, None
        self.main = self.returns = None

    # tokens

    def peek(self, text):
        return self.tokens[self.at][1] == text and self.tokens[self.at][0] != 'e'

    def take(self, text=None):
        kind, word = self.tokens[self.at]
        need(text is None and kind != 'e' or word == text, 'Expected %r, found %r' % (text, word))
        self.at += 1
        return word

    def accept(self, text):
        if self.peek(text):
            self.at += 1
            return True
        return False

    def number(self):
        value = self.assignment()
        need(value.kind == ('i', 1) and value.form == 'number', 'Expected a constant array size')
        return int(value.parts[0].rstrip('uU'), 0)

    # declarations

    def qualifiers(self):
        found = set()
        precision = None
        location = None
        while True:
            word = self.tokens[self.at][1]
            if word in PRECISION:
                precision = PRECISION[self.take()]
            elif word in ('uniform', 'in', 'out', 'inout', 'const', 'flat', 'smooth', 'centroid', 'readonly',
                          'invariant', 'buffer'):
                found.add(self.take())
            elif word == 'layout':
                self.take()
                self.take('(')
                while not self.accept(')'):
                    name = self.take()
                    if self.accept('='):
                        value = int(self.take(), 0)
                        location = value if name == 'location' else location
                    self.accept(',')
            else:
                return found, precision, location

    def array(self, kind):
        while self.accept('['):
            count = 0 if self.peek(']') else self.number()
            self.take(']')
            kind = ('a', (kind, count))
        return kind

    def type(self, precision):
        word = self.take()
        if word in self.structs:
            return ('S', word), None
        need(word in TYPES, 'Unknown shader type ' + word)
        kind = TYPES[word]
        if kind[0] in 'ft':
            precision = precision or self.default[kind[0]]
        else:
            precision = 'h' if kind[0] == 'm' else None
        return self.array(kind), precision

    def is_type(self, at=None):
        kind, word = self.tokens[self.at if at is None else at]
        return kind == 'w' and (word in TYPES or word in PRECISION or word == 'const' or word in self.structs)

    def declare(self, name, kind, precision, text=None, owner=None, constant=False):
        if text is None:
            text = name
            if name in RESERVED or name.startswith(('glsl', 'sampler')) or owner is None and name in self.functions:
                text = name + '_1'
        symbol = Symbol(name, kind, precision, text, owner, constant)
        self.scopes[-1][name] = symbol
        return symbol

    def find(self, name):
        for scope in reversed(self.scopes):
            if name in scope:
                symbol = scope[name]
                if symbol.owner is not None:
                    self.used[symbol.owner] = symbol
                return symbol
        raise ShaderError('Unknown shader name ' + name)

    def base(self, kind):
        return self.base(kind[1][0]) if kind[0] == 'a' else kind

    def written(self, kind, precision, name):
        """A C++ declarator: the element type, the name, then the array sizes."""
        sizes = ''
        while kind[0] == 'a':
            sizes += '[%d]' % kind[1][1]
            kind = kind[1][0]
        return '%s %s%s' % (type_name(kind, precision), name, sizes)

    # expressions, loosest first

    def expression(self):
        value = self.assignment()
        need(not self.peek(','), 'Comma expressions are not supported')
        return value

    def assignment(self):
        left = self.conditional()
        word = self.tokens[self.at][1]
        if word not in ('=', '+=', '-=', '*=', '/=', '%=', '&=', '|=', '^=', '<<=', '>>='):
            return left
        self.take()
        right = self.assignment()
        need(left.symbol is not None and not left.symbol.constant, 'Assignment to a constant')
        if word == '=':
            need(left.kind == right.kind, 'Mismatched shader assignment')
            text = right.at(left.precision)
            if right.form == 'sum' and right.kind[0] == 'f':
                text = self.fused(right, left.precision) or text
        elif left.kind[0] == 'm' or right.kind[0] == 'm' or wider(left.precision, right.precision) == left.precision:
            text = right.at(left.precision)
        else:
            text = '%s(%s %s %s)' % (type_name(left.kind, left.precision), left.at(right.precision), word[:-1],
                                     right.tight(right.precision))
            word = '='
        return Value(left.kind, left.precision, '%s %s %s' % (left.text, word, text), 'assignment')

    def fused(self, value, precision):
        """a * b + c in one statement was a DXBC mad: the stock Metal text says fma."""
        product, rest, _ = value.parts
        if product.form != 'product' or rest.form in ('product', 'sum', 'difference', 'binary', 'conditional'):
            return None
        a, b, _ = product.parts
        if not a.kind == b.kind == rest.kind == value.kind or value.precision is None:
            return None
        inside = wider(value.precision, precision)
        text = 'fma(%s, %s, %s)' % tuple(v.at(inside) for v in (a, b, rest))
        return Value(value.kind, inside, text, 'call').at(precision)

    def conditional(self):
        test = self.binary(0)
        if not self.accept('?'):
            return test
        need(test.kind == ('b', 1), 'Expected a condition')
        yes = self.assignment()
        self.take(':')
        no = self.assignment()
        need(yes.kind == no.kind, 'Mismatched shader conditional')
        precision = wider(yes.precision, no.precision)

        def text(p):
            return '%s ? %s : %s' % (test.text, yes.at(p), no.at(p))
        lazy = precision is None and yes.kind[0] == 'f'
        return Value(yes.kind, precision, text if lazy else text(precision), 'conditional')

    def binary(self, power):
        left = self.unary()
        while True:
            word = self.tokens[self.at][1]
            own = POWER.get(word, 0)
            if own <= power:
                return left
            self.at += 1
            left = self.operate(word, left, self.binary(own))

    def operate(self, word, a, b):
        if word in ('&&', '||', '^^'):
            need(a.kind == b.kind == ('b', 1), 'Expected conditions')
            if word == '^^':
                return Value(('b', 1), None, '(%s != %s)' % (a.tight(None), b.tight(None)), 'call')
            return Value(('b', 1), None, '%s %s %s' % (a.text, word, b.text), 'binary')
        if word in ('==', '!=', '<', '>', '<=', '>='):
            need(a.kind == b.kind, 'Mismatched shader comparison')
            p = wider(a.precision, b.precision)
            if not {a.form, b.form}.isdisjoint(('sum', 'difference', 'binary', 'conditional')):
                word = ' ' + word + ' '
            text = '%s%s%s' % (a.at(p), word, b.at(p))
            if a.kind[1] == 1:
                return Value(('b', 1), None, text, 'binary', (a, b))
            return Value(('b', 1), None, '%s(%s)' % ('all' if '=' in word and '!' not in word else 'any', text), 'call')
        if a.kind[0] == 'm' or b.kind[0] == 'm':
            return self.matrix(word, a, b)
        need(a.kind[0] == b.kind[0] or word in ('<<', '>>') and {a.kind[0], b.kind[0]} == {'i', 'u'},
             'Mixed shader operands')
        need(a.kind[1] == b.kind[1] or 1 in (a.kind[1], b.kind[1]), 'Mismatched shader vector sizes')
        kind = (a.kind[0], max(a.kind[1], b.kind[1]))
        precision = wider(a.precision, b.precision)
        form = {'*': 'product', '+': 'sum', '-': 'difference'}.get(word, 'binary')

        def text(p):
            return '%s %s %s' % (a.at(p), word, b.at(p))
        lazy = precision is None and kind[0] == 'f'
        return Value(kind, precision, text if lazy else text(precision), form, (a, b, word))

    def matrix(self, word, a, b):
        pair = a.kind, b.kind
        if a.kind[0] == b.kind[0] == 'm':
            need(word == '*' and a.kind[1][0] == b.kind[1][1] or word in '+-' and a.kind == b.kind, 'Matrix sizes')
            kind = ('m', (b.kind[1][0], a.kind[1][1])) if word == '*' else a.kind
        elif 1 in (a.kind[1], b.kind[1]):
            need(word in '*/' and 'f' in (a.kind[0], b.kind[0]), 'Matrix operands')
            kind = a.kind if a.kind[0] == 'm' else b.kind
        elif a.kind[0] == 'm':
            need(word == '*' and pair[1] == ('f', a.kind[1][0]), 'Matrix operands')
            kind = ('f', a.kind[1][1])
        else:
            need(word == '*' and pair[0] == ('f', b.kind[1][1]), 'Matrix operands')
            kind = ('f', b.kind[1][0])
        return Value(kind, 'h', '%s %s %s' % (a.at('h'), word, b.at('h')), 'matrix')

    def unary(self):
        word = self.tokens[self.at][1]
        if word in ('-', '+', '!', '~') and self.tokens[self.at][0] == 'o':
            self.take()
            value = self.unary()
            if word == '!' or word == '~':
                return Value(value.kind, None, word + value.text, 'unary')
            if word == '+':
                return value
            if value.form == 'number' and value.kind[0] == 'f' and value.parts[0][0] != '-':
                # -0.5 is one literal in a constructor and one argument of half()
                number = '-' + value.parts[0]
                return Value(value.kind, None, number_text(number), 'number', (number,))
            if value.precision is None and value.kind[0] == 'f':
                return Value(value.kind, None, lambda p: '-' + value.at(p), 'negative', (value,))
            return Value(value.kind, value.precision, '-' + value.at(None), 'negative', (value,))
        if word in ('++', '--'):
            self.take()
            value = self.unary()
            return Value(value.kind, value.precision, word + value.text, 'unary')
        return self.postfix(self.primary())

    def primary(self):
        kind, word = self.tokens[self.at]
        if kind == 'n':
            self.at += 1
            word = word.rstrip('fF')
            return Value(('f', 1), None, number_text(word), 'number', (word,))
        if kind == 'i':
            self.at += 1
            return Value(('u' if word[-1] in 'uU' else 'i', 1), None, word, 'number', (word,))
        if word == '(':
            self.take()
            value = self.expression()
            self.take(')')
            if value.precision is None and value.kind[0] == 'f':
                return Value(value.kind, None, lambda p: '(' + value.at(p) + ')', 'group', (value,))
            return Value(value.kind, value.precision, '(' + value.at(None) + ')', 'group', (value,))
        need(kind == 'w', 'Unexpected shader token %r' % word)
        self.at += 1
        if word in ('true', 'false'):
            return Value(('b', 1), None, word, 'name')
        if word in TYPES:
            return self.construct(word)
        if self.peek('(') and word not in ('gl_Position',):
            self.take('(')
            args = []
            while not self.accept(')'):
                args.append(self.assignment())
                need(self.accept(',') or self.peek(')'), 'Expected , or ) in a call')
            return self.call(word, args)
        symbol = self.find(word)
        return Value(symbol.kind, symbol.precision, symbol.text, 'name', symbol=symbol)

    def postfix(self, value):
        while True:
            if self.accept('.'):
                word = self.take()
                if word == 'length' and value.kind[0] == 'a':
                    self.take('(')
                    self.take(')')
                    count = str(value.kind[1][1])
                    value = Value(('i', 1), None, count, 'number', (count,))
                elif value.kind[0] == 'S':
                    kind, precision = self.structs[value.kind[1]][word]
                    value = Value(kind, precision, '%s.%s' % (value.text, word), 'name', symbol=value.symbol)
                else:
                    value = self.swizzle(value, word)
            elif self.accept('['):
                index = self.expression()
                self.take(']')
                need(index.kind[0] in 'iu' and index.kind[1] == 1, 'Expected an integer index')
                base, inner = value.kind
                if base == 'a':
                    kind = inner[0]
                elif base == 'm':
                    kind = ('f', inner[1])
                else:
                    need(base in 'fiub' and inner > 1, 'Unexpected shader index')
                    kind = (base, 1)
                value = Value(kind, value.precision, '%s[%s]' % (value.tight(None), index.text), 'name',
                              symbol=value.symbol)
            elif self.peek('++') or self.peek('--'):
                value = Value(value.kind, value.precision, value.text + self.take(), 'unary')
            else:
                return value

    def swizzle(self, value, word):
        base, size = value.kind
        need(base in 'fiub' and size > 1 and 0 < len(word) < 5 and all(COMPONENTS.get(c, 9) < size for c in word),
             'Unknown shader component ' + word)
        word = ''.join('xyzw'[COMPONENTS[c]] for c in word)
        return Value((base, len(word)), value.precision or ('h' if base == 'f' else None),
                     '%s.%s' % (value.tight(None), word), 'name', symbol=value.symbol)

    # constructors and calls

    def construct(self, word):
        kind = TYPES[word]
        if self.accept('['):
            count = None if self.peek(']') else self.number()
            self.take(']')
            self.take('(')
            items = []
            while not self.accept(')'):
                items.append(self.assignment())
                self.accept(',')
            need(count in (None, len(items)) and all(v.kind == kind for v in items), 'Array constructor')
            return Value(('a', (kind, len(items))), None,
                         lambda p: '{' + ', '.join(v.at(p) for v in items) + '}', 'array')
        self.take('(')
        args = []
        while not self.accept(')'):
            args.append(self.assignment())
            need(self.accept(',') or self.peek(')'), 'Expected , or ) in a constructor')
        need(args, 'Empty shader constructor')
        base, size = kind
        if base == 'm':
            return self.matrix_of(kind, args)
        need(all(v.kind[0] in 'fiub' for v in args), 'Unsupported shader constructor')
        given = sum(v.kind[1] for v in args)
        if len(args) == 1:
            value = args[0]
            if value.kind[1] > size:
                value = self.swizzle(value, 'xyzw'[:size])
            if value.kind == kind and base != 'f' and size > 1:
                return value
            need(value.kind[1] in (1, size), 'Constructor sizes')
            if base != 'f':
                return Value(kind, None, '%s(%s)' % (type_name(kind), value.at(None)), 'call')
            precision = value.precision if value.kind[0] == 'f' else None
            inside = value.parts[0] if value.form == 'number' and value.kind[0] == 'f' else None

            def one(p):
                if inside is not None:
                    return '%s(%s)' % (type_name(kind, p), inside)
                if value.kind == kind:
                    return value.at(p)
                return '%s(%s)' % (type_name(kind, p), value.at(p if value.kind[0] == 'f' else None))
            whole = value.kind != kind and value.kind[0] == 'f' and value.kind[1] == 1
            return Value(kind, precision, one if precision is None else one(precision), 'splat' if whole else 'call',
                         (value,))
        need(given >= size and given - args[-1].kind[1] < size, 'Constructor sizes')
        if given > size:
            left = size - given + args[-1].kind[1]
            args[-1] = self.swizzle(args[-1], 'xyzw'[:left])
        precision = wider(*[v.precision for v in args if v.kind[0] == 'f']) if base == 'f' else None

        def part(value, p):
            if value.kind[0] == 'f' and value.precision is None and value.form == 'number':
                return value.parts[0]
            if value.kind[0] == base:
                return value.at(p)
            return '%s(%s)' % (type_name((base, value.kind[1]), p), value.at(None))

        def text(p):
            return '%s(%s)' % (type_name(kind, p), ', '.join(part(v, p) for v in args))
        return Value(kind, precision, text if base == 'f' and precision is None else text(precision), 'call')

    def matrix_of(self, kind, args):
        columns, rows = kind[1]
        name = type_name(kind)
        if len(args) == 1 and args[0].kind[0] == 'm':
            value = args[0]
            need(value.kind[1][0] >= columns and value.kind[1][1] >= rows and value.form == 'name', 'Matrix conversion')
            if value.kind == kind:
                return value
            cut = '' if value.kind[1][1] == rows else '.' + 'xyzw'[:rows]
            text = ', '.join('%s[%d]%s' % (value.text, i, cut) for i in range(columns))
            return Value(kind, 'h', '%s(%s)' % (name, text), 'call')
        if len(args) == 1:
            need(args[0].kind == ('f', 1), 'Matrix constructor')
            return Value(kind, 'h', '%s(%s)' % (name, args[0].at('h')), 'call')
        sizes = [v.kind for v in args]
        need(sizes == [('f', rows)] * columns or sizes == [('f', 1)] * (columns * rows), 'Matrix constructor')
        text = [v.at('h') for v in args]
        if len(text) > columns:
            text = ['float%d(%s)' % (rows, ', '.join(text[i:i + rows])) for i in range(0, len(text), rows)]
        return Value(kind, 'h', '%s(%s)' % (name, ', '.join(text)), 'call')

    def call(self, name, args):
        if name in self.functions:
            return self.own(name, args)
        kinds = [v.kind for v in args]
        first = args[0] if args else None
        if first is not None and first.kind[0] == 't':
            return self.sample(name, args)
        if name in COMPARE:
            need(kinds[0] == kinds[1], 'Mismatched shader comparison')
            p = wider(first.precision, args[1].precision)
            return Value(('b', kinds[0][1]), None,
                         '(%s%s%s)' % (first.tight(p), COMPARE[name], args[1].tight(p)), 'call')
        if name in ('any', 'all'):
            return Value(('b', 1), None, '%s(%s)' % (name, first.text), 'call')
        if name == 'not':
            return Value(first.kind, None, '!(%s)' % first.text, 'call')
        if name in ('isnan', 'isinf'):
            return Value(('b', kinds[0][1]), None, '%s(%s)' % (name, first.at(None)), 'call')
        if name in ('floatBitsToInt', 'floatBitsToUint', 'intBitsToFloat', 'uintBitsToFloat'):
            base = {'I': 'i', 'U': 'u', 'F': 'f'}[name.rsplit('To', 1)[1][0]]
            kind = (base, kinds[0][1])
            return Value(kind, 'h' if base == 'f' else None,
                         'as_type<%s>(%s)' % (type_name(kind), first.at('h')), 'call')
        if name == 'unpackHalf2x16':
            return Value(('f', 2), 'm', 'as_type<half2>(%s)' % first.text, 'call')
        if name == 'bitfieldExtract':
            text = []
            for v in args[1:]:
                one = Value(v.kind, None, v.text)
                text.append(one.text if v.kind[0] == 'u' and v.kind[1] == 1 else 'uint(%s)' % one.text)
            return Value(kinds[0], None, 'extract_bits(%s, %s)' % (first.text, ', '.join(text)), 'call')
        if name == 'transpose':
            columns, rows = kinds[0][1]
            return Value(('m', (rows, columns)), 'h', 'transpose(%s)' % first.text, 'call')
        if name == 'inverse':
            need(kinds[0][1][0] == kinds[0][1][1], 'Matrix inverse')
            self.helpers.add('glslInverse')
            return Value(kinds[0], 'h', 'glslInverse(%s)' % first.text, 'call')
        if name == 'determinant':
            return Value(('f', 1), 'h', 'determinant(%s)' % first.text, 'call')

        need(all(k[0] in 'fiu' and k[0] == kinds[0][0] for k in kinds) or name == 'mix' and kinds[-1][0] == 'b',
             'Unknown shader function ' + name)
        precision = wider(*[v.precision for v in args])
        base, size = kinds[0][0], max(k[1] for k in kinds)
        lazy = precision is None and base == 'f'

        def made(kind, write):
            return Value(kind, precision, write if lazy else write(precision), 'call')

        def even(word):
            return made((base, size), lambda p: '%s(%s)' % (word, ', '.join(v.spread(size, p) for v in args)))

        def alike(word, kind):
            need(all(k == kinds[0] for k in kinds), 'Mismatched shader arguments')
            return made(kind, lambda p: '%s(%s)' % (word, ', '.join(v.at(p) for v in args)))

        if name in UNARY and len(args) == 1:
            return alike(UNARY[name], kinds[0])
        if name == 'atan':
            return alike('atan' if len(args) == 1 else 'atan2', kinds[0])
        if name in ('radians', 'degrees'):
            factor = '0.0174532925' if name == 'radians' else '57.2957795'
            return made(kinds[0], lambda p: '(%s * %s)' % (first.tight(p), number_text(factor)(p)))
        if name in ('min', 'max', 'pow', 'step'):
            return even(name)
        if name == 'clamp':
            low, high = args[1:]
            if size == 1 and [v.parts[0] if v.form == 'number' else '' for v in (low, high)] == ['0.0', '1.0']:
                return made(kinds[0], lambda p: 'clamp(%s, %s)' % (
                    first.at(p), '0.0h, 1.0h' if p == 'm' else '0.0f, 1.0f'))
            return even('clamp')
        if name == 'smoothstep':
            self.helpers.add('glslSmoothstep')
            return made((base, size), lambda p: 'glslSmoothstep<%s>(%s)' % (
                type_name((base, size), p), ', '.join(v.spread(size, p) for v in args)))
        if name == 'mod':
            self.helpers.add('glslMod')
            return made((base, size), lambda p: 'glslMod<%s, %s>(%s)' % (
                type_name(kinds[0], p), type_name(kinds[1], p), ', '.join(v.at(p) for v in args)))
        if name == 'mix':
            if kinds[-1][0] == 'b':
                precision = wider(args[0].precision, args[1].precision)
                lazy = precision is None and base == 'f'
                return made((base, size), lambda p: 'select(%s, %s, %s)' % (args[0].at(p), args[1].at(p), args[2].text))
            return even('mix')
        if name == 'dot':
            if size == 1:
                return made((base, 1), lambda p: '((%s) * (%s))' % tuple(v.at(p) for v in args))
            return alike('dot', (base, 1))
        if name == 'length':
            return alike('abs' if size == 1 else 'length', (base, 1))
        if name == 'distance':
            if size == 1:
                return made((base, 1), lambda p: 'abs((%s) - (%s))' % tuple(v.at(p) for v in args))
            return alike('distance', (base, 1))
        if name == 'normalize':
            return alike('sign' if size == 1 else 'normalize', kinds[0])
        if name in ('cross', 'reflect', 'faceforward'):
            return alike(name, kinds[0])
        if name == 'refract':
            return made(kinds[0], lambda p: 'refract(%s)' % ', '.join(v.at(p) for v in args))
        raise ShaderError('Unknown shader function ' + name)

    def sample(self, name, args):
        texture, rest = args[0], args[1:]
        shape = texture.kind[1]
        need(texture.form == 'name', 'Unsupported shader texture')
        if name == 'textureSize':
            level = 'uint(%s)' % rest[0].text
            text = ['%s.get_width(%s)' % (texture.text, level), '%s.get_height(%s)' % (texture.text, level)]
            if shape == '2d_array':
                text.append('%s.get_array_size()' % texture.text)
            return Value(('i', len(text)), None, 'int%d(%s)' % (len(text), ', '.join(text)), 'call')
        if name == 'texelFetch':
            point = rest[0]
            if shape == '2d_array':
                where = 'uint2((%s).xy), uint((%s).z)' % (point.text, point.text)
            else:
                need(shape == '2d', 'Unsupported shader texel read')
                where = 'uint2(%s)' % point.text
            return Value(('f', 4), texture.precision,
                         '%s.read(%s, uint(%s))' % (texture.text, where, rest[1].text), 'call')
        need(name in ('texture', 'textureLod', 'textureGrad'), 'Unknown shader function ' + name)
        point = rest[0]
        need(point.kind == ('f', 2 if shape == '2d' else 3), 'Texture coordinates')
        where = point.at('h')
        if shape == '2d_array':
            m = re.fullmatch(r'(.*\.)([xyzw])([xyzw])([xyzw])', where)
            where = ('%s%s%s, round(%s%s)' % (m[1], m[2], m[3], m[1], m[4]) if m and point.form == 'name'
                     else '(%s).xy, round((%s).z)' % (where, where))
        option = ''
        if name == 'textureLod':
            option = ', level(%s)' % rest[1].at('h')
        elif name == 'textureGrad':
            need(shape in ('2d', 'cube'), 'Texture gradient')
            option = ', gradient%s(%s, %s)' % (shape, rest[1].at('h'), rest[2].at('h'))
        elif self.stage == VERTEX:
            option = ', level(0.0)'
        elif len(rest) > 1:
            option = ', bias(%s)' % rest[1].at('h')
        return Value(('f', 4), texture.precision,
                     '%s.sample(sampler%s, %s%s)' % (texture.text, texture.text, where, option), 'call')

    def own(self, name, args):
        found = [f for f in self.functions[name]
                 if [k for k, *_ in f.params] == [v.kind for v in args]]
        need(len(found) == 1, 'No matching shader function ' + name)
        function = found[0]
        text = []
        for value, (kind, precision, way) in zip(args, function.params):
            if 'out' not in way:
                text.append(value.at(precision))
                continue
            need(value.symbol is not None and not value.symbol.constant, 'Output argument')
            whole = '.' not in value.text.rsplit(']', 1)[-1].replace('output.', '').replace('input.', '')
            if whole and value.precision == precision and '[' not in value.text:
                text.append(value.text)
                continue
            # MSL has no reference to a vector component, or to a half as a float.
            need(self.before is not None, 'Output argument in this place')
            self.temporary += 1
            hold = 'glslHold%d' % self.temporary
            first = ' = ' + value.at(precision) if 'in' in way else ''
            self.before.append('%s%s;' % (self.written(kind, precision, hold), first))
            back = Value(kind, precision, hold, 'name')
            self.after.append('%s = %s;' % (value.text, back.at(value.precision)))
            text.append(hold)
        for owner, symbol in function.uses.items():
            self.used[owner] = symbol
            text += self.handed(owner)
        return Value(function.result, function.precision, '%s(%s)' % (function.name, ', '.join(text)), 'call')

    def handed(self, owner):
        if owner[0] == 'texture':
            return [owner[1], 'sampler' + owner[1]]
        return [owner[1]]

    # statements

    def simple(self, indent, end=';'):
        """A declaration or an expression up to `end`, as finished lines."""
        self.before, self.after = [], []
        if self.is_type() and not (self.tokens[self.at + 1][1] in ('(', '[') and self.tokens[self.at][1] in TYPES
                                   and self.tokens[self.at][1] != 'const' and self.tokens[self.at + 1][1] == '('):
            found, precision, _ = self.qualifiers()
            kind, precision = self.type(precision)
            items = []
            while True:
                name = self.take()
                full = self.array(kind)
                value = None
                if self.accept('='):
                    value = self.assignment()
                    if full[0] == 'a' and full[1][1] == 0:
                        full = (full[0], (full[1][0], value.kind[1][1]))
                    need(value.kind == full, 'Mismatched shader initializer')
                symbol = self.declare(name, full, precision, constant='const' in found)
                text = ('const ' if 'const' in found else '') + self.written(full, precision, symbol.text)
                if value is not None:
                    text += ' = ' + (value.at(precision) if full[0] != 'a' else value.text(precision or 'h'))
                items.append(text)
                if not self.accept(','):
                    break
            if len(items) > 1 and end != ';':
                need(False, 'Several declarations in a loop head')
            lines = [t + ';' for t in items]
        else:
            lines = [self.expression().text + ';'] if not self.peek(end) else ['']
        self.take(end)
        out = [indent + t for t in self.before + lines + self.after]
        self.before = self.after = None
        return out

    def body(self, indent):
        """A statement used as a branch or loop body, always in braces."""
        self.scopes.append({})
        if self.accept('{'):
            lines = []
            while not self.accept('}'):
                lines += self.statement(indent + '    ')
        else:
            lines = self.statement(indent + '    ')
        self.scopes.pop()
        return lines

    def statement(self, indent):
        word = self.tokens[self.at][1]
        if word == '{':
            return [indent + '{'] + self.body(indent) + [indent + '}']
        if word == ';':
            self.take()
            return []
        if word == 'if':
            self.take()
            self.take('(')
            test = self.expression()
            need(test.kind == ('b', 1), 'Expected a condition')
            self.take(')')
            lines = [indent + 'if(%s){' % test.text] + self.body(indent)
            if self.accept('else'):
                if self.peek('if'):
                    more = self.statement(indent)
                    return lines + [indent + '} else ' + more[0].lstrip()] + more[1:]
                lines += [indent + '} else {'] + self.body(indent)
            return lines + [indent + '}']
        if word == 'while':
            self.take()
            self.take('(')
            test = self.expression()
            self.take(')')
            return [indent + 'while(%s){' % test.text] + self.body(indent) + [indent + '}']
        if word == 'for':
            self.take()
            self.take('(')
            self.scopes.append({})
            first = self.simple('')
            need(len(first) == 1, 'Unsupported loop head')
            test = self.expression().text if not self.peek(';') else ''
            self.take(';')
            step = self.expression().text if not self.peek(')') else ''
            self.take(')')
            lines = [indent + 'for(%s %s; %s){' % (first[0], test, step)] + self.body(indent) + [indent + '}']
            self.scopes.pop()
            return lines
        if word in ('break', 'continue', 'discard'):
            self.take()
            self.take(';')
            return [indent + ('discard_fragment();' if word == 'discard' else word + ';')]
        if word == 'return':
            self.take()
            if self.accept(';'):
                return [indent + ('return output;' if self.returns is None else 'return;')]
            self.before, self.after = [], []
            value = self.expression()
            self.take(';')
            need(self.returns and value.kind == self.returns[0], 'Mismatched shader result')
            held = self.before, self.after
            self.before = self.after = None
            if not held[1]:
                return [indent + t for t in held[0]] + [indent + 'return %s;' % value.at(self.returns[1])]
            lines = held[0] + ['%s = %s;' % (self.written(*self.returns, 'glslResult'), value.at(self.returns[1]))]
            return [indent + t for t in lines + held[1] + ['return glslResult;']]
        return self.simple(indent)

    # the whole stage

    def varying(self, name):
        return _PREFIX.sub('', name)

    def top(self):
        """Read one declaration at file level."""
        if self.accept(';'):
            return
        if self.accept('precision'):
            precision = PRECISION[self.take()]
            kind = TYPES[self.take()]
            if kind[0] in 'f' or kind == ('t', '2d'):
                self.default[kind[0]] = precision
            self.take(';')
            return
        if self.accept('struct'):
            name = self.take()
            self.take('{')
            fields = {}
            while not self.accept('}'):
                _, precision, _ = self.qualifiers()
                kind, precision = self.type(precision)
                field = self.take()
                fields[field] = self.array(kind), precision
                self.take(';')
            self.structs[name] = fields
            self.take(';')
            return
        found, precision, location = self.qualifiers()
        if 'buffer' in found:
            block = self.take()
            self.take('{')
            word = self.take()
            need(word in self.structs, 'Unsupported shader buffer')
            name = self.take()
            self.take('[')
            self.take(']')
            self.take(';')
            self.take('}')
            self.take(';')
            self.structs[block] = self.structs.pop(word)
            self.buffers.append(block)
            self.declare(name, ('a', (('S', block), 0)), None, block, ('buffer', block), True)
            return
        kind, precision = self.type(precision)
        while True:
            name = self.take()
            if self.peek('('):
                return self.function(name, kind, precision)
            full = self.array(kind)
            if 'uniform' in found:
                self.uniform(name, full, precision)
            elif 'in' in found or 'out' in found:
                self.link(name, full, precision, 'in' in found, 'flat' in found, location)
            elif 'const' in found:
                self.take('=')
                value = self.assignment()
                need(value.kind == full, 'Mismatched shader constant')
                need(not self.used, 'Shader constant that is not constant')
                symbol = self.declare(name, full, precision, constant=True)
                text = value.text(precision or 'h') if full[0] == 'a' else value.at(precision)
                self.constants.append('constant %s = %s;' % (self.written(full, precision, symbol.text), text))
            else:
                need(not self.peek('='), 'Initialized shader global')
                text = name + '_1' if name in RESERVED else name
                self.declare(name, full, precision, text, ('global', text))
                self.globals.append((text, full, precision))
            if not self.accept(','):
                break
        self.take(';')

    def uniform(self, name, kind, precision):
        if kind[0] == 't':
            self.textures.append((name, kind[1], precision))
            self.declare(name, kind, precision, name, ('texture', name), True)
        elif name == 'unity_BaseInstanceID':
            self.draw.append(name)
            self.declare(name, kind, precision, 'UnityDrawCallInfo.' + name, ('draw', 'UnityDrawCallInfo'), True)
        else:
            self.uniforms.append((name, kind, precision))
            self.declare(name, kind, precision, '%s.%s' % (self.block, name), ('block', self.block), True)

    def link(self, name, kind, precision, inward, flat, location):
        need(kind[0] in 'fiu', 'Unsupported shader input')
        short = self.varying(name)
        rows = self.inputs if inward else self.outputs
        rows.append((short, kind, precision, flat, location))
        side = 'input' if inward else 'output'
        self.declare(name, kind, precision, '%s.%s' % (side, short), (side, side), inward)

    def function(self, name, kind, precision):
        self.take('(')
        self.scopes.append({})
        params, heads = [], []
        while not self.accept(')'):
            if self.accept('void'):
                continue
            found, wanted, _ = self.qualifiers()
            each, wanted = self.type(wanted)
            word = self.take()
            each = self.array(each)
            need(each[0] in 'fiubm', 'Unsupported shader parameter')
            way = 'inout' if 'inout' in found else 'out' if 'out' in found else 'in'
            symbol = self.declare(word, each, wanted, constant='const' in found)
            params.append((each, wanted, way))
            heads.append(('thread %s& %s' if 'out' in way else 'const %s %s' if 'const' in found else '%s %s')
                         % (type_name(each, wanted), symbol.text))
            self.accept(',')
        if self.accept(';'):
            self.scopes.pop()
            return
        self.used = {}
        self.returns = None if name == 'main' else (kind, precision)
        function = None
        if name != 'main':
            text = name + '_1' if name in RESERVED | METAL_FUNCTIONS else name
            function = Function(text, kind, precision, params)
        self.take('{')
        lines = []
        while not self.accept('}'):
            lines += self.statement('    ')
        self.scopes.pop()
        uses = self.used = dict(sorted(self.used.items(), key=lambda item: self.rank(item[0])))
        if function is None:
            self.main = lines, uses
            return
        function.uses = uses
        for owner in uses:
            heads += self.received(owner)
        self.functions.setdefault(name, []).append(function)
        returned = 'void' if kind[0] == 'v' else type_name(kind, precision)
        self.bodies.append('%s %s(%s)\n{\n%s\n}\n' % (returned, function.name, ', '.join(heads), '\n'.join(lines)))
        self.used = {}

    def rank(self, owner):
        order = ('block', 'draw', 'buffer', 'instance', 'pixel', 'texture', 'input', 'output', 'global')
        within = [t[0] for t in self.textures] if owner[0] == 'texture' else [g[0] for g in self.globals]
        return order.index(owner[0]), within.index(owner[1]) if owner[1] in within else 0

    def received(self, owner):
        what, name = owner
        if what in ('block', 'draw'):
            return ['constant %s_Type& %s' % (name, name)]
        if what == 'buffer':
            return ['const device %s_Type *%s' % (name, name)]
        if what == 'texture':
            _, shape, precision = next(t for t in self.textures if t[0] == name)
            return [self.texture_type(shape, precision) + ' ' + name, 'sampler sampler' + name]
        if what in ('input', 'output'):
            word = 'Mtl_%s%s' % ('Vertex' if self.stage == VERTEX else 'Fragment', 'In' if what == 'input' else 'Out')
            return ['thread %s& %s' % (word, name)]
        if what == 'global':
            _, kind, precision = next(g for g in self.globals if g[0] == name)
            need(kind[0] != 'a', 'Shader array shared between functions')
            return ['thread %s& %s' % (type_name(kind, precision), name)]
        return ['uint mtl_InstanceID' if what == 'instance' else 'float4 mtl_FragCoord']

    @staticmethod
    def texture_type(shape, precision):
        return 'texture%s<%s, access::sample >' % (shape, 'half' if precision == 'm' else 'float')

    def builtins(self):
        if self.stage == VERTEX:
            self.declare('gl_Position', ('f', 4), 'h', 'output.mtl_Position', ('output', 'output'))
            self.declare('gl_InstanceID', ('i', 1), None, 'int(mtl_InstanceID)', ('instance', 'mtl_InstanceID'), True)
        else:
            self.declare('gl_FragCoord', ('f', 4), 'h', 'mtl_FragCoord', ('pixel', 'mtl_FragCoord'), True)

    def run(self):
        self.builtins()
        while self.tokens[self.at][0] != 'e':
            self.top()
        need(self.main, 'Shader without a main function')
        lines, uses = self.main
        need(len({o for o in uses if o[0] == 'texture'}) <= 16, 'Too many shader textures')
        stage = Stage(self)
        stage.write(lines, uses)
        return stage


# Unity hands Metal programs matrices for its clip space: depth runs from 1 at the
# near plane to 0 at the far one, and the image of a render texture starts at its
# top row. What a program takes from those matrices needs no change; what it
# writes or compares on its own does.

_OFFSET = re.compile(r'(gl_Position\.z = )(\w+(?:\.\w)?)( \* [\d.]+ \+ \w+\.z;)')
_FLOOR = 'gl_Position = vec4(floorXZ/1.200000000e+01, 0.0, 1.0);'
_OUTSIDE = re.compile(r'vec4\(2\.0?, ?2\.0?, ?2\.0?, ?1\.0?\)')
_CONTACT = 'highp vec2 inv = vec2(1./c.w - 1./c.z,1./c.z);'


def clip_space(source):
    # The outline offset, mirrored as in the stock Metal outline programs.
    source = _OFFSET.sub(r'\1(-\2)\3', source)
    # The performer shadow is drawn from world positions, without a camera matrix.
    source = source.replace(_FLOOR, 'gl_Position = vec4(floorXZ/vec2(1.200000000e+01, -1.200000000e+01), 0.0, 1.0);')
    for value in re.findall(r'\bgl_Position\s*=\s*(vec4\([^;]*);', source):
        need(_OUTSIDE.fullmatch(value) or '-1.200000000e+01' in value, 'Clip position without a camera matrix: ' + value)
    return source


def depth_space(source):
    # The two terms of _ZBufferParams that turn a depth value into 1 / distance.
    changed = source.replace(_CONTACT, 'highp vec2 inv = vec2(1./c.z - 1./c.w,1./c.w);')
    need(changed != source or not re.search(r'\babs\s*\(\s*_ZBufferParams', source), 'Unknown depth comparison')
    return changed


def number_text(number):
    return lambda p: 'half(%s)' % number if p == 'm' else number


# --------------------------------------------------- one stage and its tables

UNIFORM_TYPE = {('f', 'h'): 0, ('i', None): 1, ('b', None): 2, ('f', 'm'): 3}


class Stage:
    """The finished text of a stage with the tables Unity needs to feed it."""

    def __init__(self, t):
        self.t = t
        self.channels, self.groups, self.binds = [], [], []

    def write(self, lines, uses):
        t = self.t
        vertex = t.stage == VERTEX
        word = 'Vertex' if vertex else 'Fragment'
        # As in GL, a uniform that no function reads does not exist.
        text = '\n'.join(t.bodies + lines)
        names = set(re.findall(r'\b%s\.(\w+)' % t.block, text))
        uniforms = [u for u in t.uniforms if u[0] in names]
        textures = [x for x in t.textures if ('texture', x[0]) in uses]
        # Unity's own headers declare unity_Lightmap first, so its sampler comes first.
        samplers = sorted(textures, key=lambda x: not x[0].startswith('unity_'))
        out = [HEAD]
        params = []
        if not vertex:
            out.append(REMAP)
        if uniforms:
            rows, size = layout(uniforms)
            self.groups.append((t.block, size, rows))
            self.binds.append((t.block, 1, 0, 0))
            out.append('struct %s_Type\n{\n%s\n};\n\n' % (t.block, '\n'.join(
                '    %s;' % t.written(kind, precision, name) for name, kind, precision in uniforms)))
            params.append('constant %s_Type& %s [[ buffer(0) ]]' % (t.block, t.block))
        slot = len(params)
        if ('draw', 'UnityDrawCallInfo') in uses:
            self.groups.append(('UnityDrawCallInfo', 8, [('unity_BaseInstanceID', 1, 1, 1, 0, 0, 0)]))
            self.binds.append(('UnityDrawCallInfo', 1, slot, 0))
            out.append('struct UnityDrawCallInfo_Type\n{\n    int unity_BaseInstanceID;\n    int unity_InstanceCount;\n};\n\n')
            params.append('constant UnityDrawCallInfo_Type& UnityDrawCallInfo [[ buffer(%d) ]]' % slot)
            slot += 1
        start = []
        for name in t.buffers:
            if ('buffer', name) not in uses:
                continue
            self.binds.append((name, 2, slot, 0))
            out.append('struct %s_Type\n{\n%s\n};\n\n' % (name, '\n'.join(
                '    %s;' % t.written(kind, precision, field) for field, (kind, precision) in t.structs[name].items())))
            params.append('const device %s_Type *%s [[ buffer(%d) ]]' % (name, name, slot))
            # Unity's Metal compute buffers start with a counter.
            start.append('    {0} = reinterpret_cast<const device {0}_Type *> (reinterpret_cast<device const '
                         'atomic_uint *> ({0}) + 1);'.format(name))
            slot += 1
        if ('instance', 'mtl_InstanceID') in uses:
            params.append('uint mtl_InstanceID [[ instance_id ]]')
        if ('pixel', 'mtl_FragCoord') in uses:
            params.append('float4 mtl_FragCoord [[ position ]]')
        if textures:
            params += ['sampler sampler%s [[ sampler (%d) ]]' % (x[0], i) for i, x in enumerate(samplers)]
            params += ['%s %s [[ texture(%d) ]] ' % (t.texture_type(x[1], x[2]), x[0], i)
                       for i, x in enumerate(textures)]
            self.binds = [(x[0], 0, i, samplers.index(x), DIMENSION[x[1]] << 1)
                          for i, x in enumerate(textures)] + self.binds
        # A fragment input that its vertex program does not write fails to link, read or not.
        inputs = [x for x in t.inputs if vertex or re.search(r'\binput\.%s\b' % x[0], text)]
        if inputs:
            rows = []
            for i, (name, kind, precision, flat, _) in enumerate(inputs):
                tag = 'attribute(%d)' % i if vertex else 'user(%s)' % name
                rows.append('    %s %s [[ %s ]] %s;' % (type_name(kind, precision), name, tag, '[[ flat ]]' if flat else ''))
                if vertex:
                    self.channels.append((attribute(name), 13 + i))
            out.append('struct Mtl_%sIn\n{\n%s\n};\n\n' % (word, '\n'.join(rows)))
            params.append('Mtl_%sIn input [[ stage_in ]]' % word)
        rows = ['    float4 mtl_Position [[ position ]];'] if vertex else []
        for i, (name, kind, precision, flat, location) in enumerate(t.outputs):
            tag = 'user(%s)' % name if vertex else 'color(xlt_remap_o[%d])' % (location or 0)
            rows.append('    %s %s [[ %s ]]%s;' % (type_name(kind, precision), name, tag, ' [[ flat ]]' if flat else ''))
        out.append('struct Mtl_%sOut\n{\n%s\n};\n\n' % (word, '\n'.join(rows)))
        out += [HELPERS[name] + '\n' for name in sorted(t.helpers)]
        out += [line + '\n' for line in t.constants]
        out += ['\n'] if t.constants else []
        out += [body + '\n' for body in t.bodies]
        out.append('%s Mtl_%sOut xlatMtlMain(\n    %s)\n{\n    Mtl_%sOut output;\n' % (
            word.lower(), word, ',\n    '.join(params), word))
        out += [line + '\n' for line in start]
        out += ['    %s;\n' % t.written(kind, precision, name) for name, kind, precision in t.globals
                if ('global', name) in uses]
        out += [line + '\n' for line in lines]
        if not lines or lines[-1] != '    return output;':
            out.append('    return output;\n')
        out.append('}\n')
        self.text = ''.join(out)


SEMANTICS = {'POSITION0': 0, 'NORMAL0': 1, 'TANGENT0': 2, 'COLOR0': 3, 'BLENDWEIGHTS0': 12, 'BLENDINDICES0': 13}


def attribute(name):
    m = re.fullmatch(r'TEXCOORD([0-7])', name)
    need(m or name in SEMANTICS, 'Unknown vertex attribute ' + name)
    return 4 + int(m[1]) if m else SEMANTICS[name]


def channel_mask(channels):
    """The vertex values a program reads, one bit for each.

    Unity's Metal device looks up every bit in the channel table and hands Metal attribute -1 for one that is
    not there, which ends the game. GLES never compares the two, and some of our stages keep a program that was
    written over one with more inputs, so the mask of the Android program cannot be trusted.
    """
    return sum(1 << source for source in {source for source, _ in channels})


def layout(uniforms):
    """Offsets of the members of a Metal constant structure, vectors before matrices."""
    at = 0
    vectors, matrices = [], []
    for name, kind, precision in uniforms:
        count = 0
        if kind[0] == 'a':
            kind, count = kind[1]
        need((kind[0], precision) in UNIFORM_TYPE, 'Unsupported uniform ' + name)
        one = 2 if precision == 'm' else 4
        full = one * (4 if kind[1] == 3 else kind[1])
        at += -at % full
        what = UNIFORM_TYPE[kind[0], precision]
        if name.startswith('hlslcc_mtx4x4'):
            need(kind == ('f', 4) and count and count % 4 == 0, 'Unsupported matrix ' + name)
            matrices.append((name[13:], what, 4, 4, 1, count // 4 if count > 4 else 0, at))
        else:
            vectors.append((name, what, 1, kind[1], 0, count, at))
        size = full * count if count else one * kind[1] if kind[1] != 3 else full
        at += size
    return vectors + matrices, at


# ------------------------------------------------------------- whole programs

_done = {}


def stage_source(source, stage):
    """The part of a Unity GLES program that belongs to one stage."""
    # Unity writes the two stages one after the other. Many variants share one of them.
    cut = source.find('#ifdef FRAGMENT\n')
    if source.startswith('#ifdef VERTEX\n') and cut > 0:
        return source[:cut] if stage == VERTEX else source[cut:]
    return source


def translate(source, stage):
    """MSL text and tables for one stage of a Unity GLES program (cached)."""
    key = stage_source(source, stage), stage
    if key not in _done:
        if len(_done) >= 500:   # about 100 MB; a phone installs many stages in one go
            _done.clear()
        _done[key] = Translator(*key).run()
    return _done[key]


def names_of(indices):
    return {index: name for name, index in indices}


def convert_pass(item, old, blob):
    """Convert the programs of one pass in place; `blob` collects the new ones."""
    words = names_of(item['m_NameIndices'])
    for stage in STAGES[2:]:
        need(not item[stage]['m_SubPrograms'], 'Unsupported shader stage')
    names = {}

    def index(name):
        return names.setdefault(name, len(names))

    # GLES keeps the linked pair in the vertex program. The fragment program of the
    # same variant is empty.
    pairs = {}
    for sub in item['progVertex']['m_SubPrograms']:
        code = old[sub['m_BlobIndex']].code
        need(code, 'Empty shader program')
        pairs[tuple(sub['m_KeywordIndices']), sub['m_ShaderHardwareTier']] = code.decode('utf-8')
    for stage, kind in zip(STAGES, (VERTEX, FRAGMENT)):
        for sub in item[stage]['m_SubPrograms']:
            keywords = [words[k] for k in sub['m_KeywordIndices']]
            before = old[sub['m_BlobIndex']]
            need(sub['m_GpuProgramType'] in (3, 4), 'Not a GLES3 program')
            source = pairs.get((tuple(sub['m_KeywordIndices']), sub['m_ShaderHardwareTier']))
            need(source is not None, 'Fragment program without its vertex program')
            new = translate(source, kind)
            code = METAL_HEADER + new.text.encode('utf-8')
            program = Program(kind, code, before.keywords, new.channels, channel_mask(new.channels),
                              [('', 0, [])] + new.groups, new.binds, before.stats)
            for key in ('m_VectorParams', 'm_MatrixParams', 'm_TextureParams', 'm_BufferParams',
                        'm_ConstantBuffers', 'm_ConstantBufferBindings', 'm_UAVParams', 'm_Samplers'):
                need(not sub[key], 'Unexpected GLES shader parameters')
            sub['m_GpuProgramType'] = kind
            sub['m_Channels']['m_Channels'] = [{'source': a, 'target': b} for a, b in new.channels]
            sub['m_Channels']['m_SourceMap'] = channel_mask(new.channels)
            sub['m_TextureParams'] = [
                {'m_NameIndex': index(row[0]), 'm_Index': row[2], 'm_SamplerIndex': row[3],
                 'm_MultiSampled': bool(row[4] & 1), 'm_Dim': row[4] >> 1} for row in new.binds if row[1] == 0]
            sub['m_ConstantBufferBindings'] = [{'m_NameIndex': index(name), 'm_Index': slot}
                                               for name, what, slot, *_ in new.binds if what == 1]
            for name, size, rows in new.groups:
                block = {'m_NameIndex': index(name), 'm_MatrixParams': [], 'm_VectorParams': [], 'm_StructParams': [],
                         'm_Size': size}
                for param, scalar, height, columns, matrix, count, offset in rows:
                    row = {'m_NameIndex': index(param), 'm_Index': offset, 'm_ArraySize': count, 'm_Type': scalar}
                    if matrix:
                        block['m_MatrixParams'].append(dict(row, m_RowCount=height))
                    else:
                        block['m_VectorParams'].append(dict(row, m_Dim=columns))
                sub['m_ConstantBuffers'].append(block)
            sub['m_BufferParams'] = [{'m_NameIndex': index(name), 'm_Index': slot}
                                     for name, what, slot, *_ in new.binds if what == 2]
            sub['m_KeywordIndices'] = [index(k) for k in keywords]
            sub['m_BlobIndex'] = blob.setdefault(program.pack(), len(blob))
    item['m_NameIndices'] = sorted(names.items())


def convert(tree):
    """Return the iOS form of a GLES3 Shader's typetree. The input is left alone."""
    need(list(tree['platforms']) == [GLES3], 'Not a GLES3 shader')
    programs = parse_blob(platform_blob(tree, GLES3))[0] if tree['compressedBlob'] else []
    out = {key: value if key == 'compressedBlob' else copy.deepcopy(value) for key, value in tree.items()}
    blob = {}
    for shader in out['m_ParsedForm']['m_SubShaders']:
        for item in shader['m_Passes']:
            convert_pass(item, programs, blob)
    return _with_programs(out, list(blob))


def _with_programs(out, parts):
    """Store packed Metal programs as the only platform of a typetree."""
    import lz4.block
    at = 4 + 8 * len(parts)
    table = []
    for part in parts:
        table.append(struct.pack('<II', at, len(part)))
        at += len(part)
    raw = struct.pack('<I', len(parts)) + b''.join(table) + b''.join(parts)
    packed = lz4.block.compress(raw, mode='high_compression', compression=12, store_size=False)
    out.update(platforms=[METAL], offsets=[0], compressedLengths=[len(packed)], decompressedLengths=[len(raw)],
               compressedBlob=type(out['compressedBlob'])(packed))
    return out


def repair(tree):
    """The iOS form of a shader an earlier version converted with wrong masks, or None if they are right."""
    if METAL not in tree['platforms'] or not tree['compressedBlob']:
        return None
    programs = parse_blob(platform_blob(tree, METAL))[0]
    if all(program.source_map == channel_mask(program.channels) for program in programs):
        return None
    need(list(tree['platforms']) == [METAL], 'Not a converted shader')
    out = {key: value if key == 'compressedBlob' else copy.deepcopy(value) for key, value in tree.items()}
    blob = {}
    for shader in out['m_ParsedForm']['m_SubShaders']:
        for item in shader['m_Passes']:
            for stage in STAGES:
                for sub in item[stage]['m_SubPrograms']:
                    program = programs[sub['m_BlobIndex']]
                    program.source_map = sub['m_Channels']['m_SourceMap'] = channel_mask(program.channels)
                    sub['m_BlobIndex'] = blob.setdefault(program.pack(), len(blob))
    return _with_programs(out, list(blob))


def metal_shader(raw, nodes):
    """Turn the serialized body of one GLES3 Shader into the iOS body; `nodes` is its type tree."""
    from UnityPy.helpers.TypeTreeHelper import read_typetree, write_typetree
    from UnityPy.streams import EndianBinaryReader, EndianBinaryWriter
    tree = read_typetree(nodes, EndianBinaryReader(raw, endian='<'), byte_size=len(raw))
    out = EndianBinaryWriter(endian='<')
    write_typetree(convert(tree), nodes, out)
    return bytes(out.bytes)


def convert_bundle(bundle):
    """Turn a plain Android bundle into the iOS one. Shaders that have Metal programs stay."""
    import UnityPy
    from UnityPy.files import SerializedFile
    env = UnityPy.load(bytes(bundle))
    files = [f for f in env.file.files.values() if isinstance(f, SerializedFile)]
    need(files, 'Not a Unity bundle')
    for file in files:
        for item in file.objects.values():
            if item.type.name == 'Shader' and METAL not in item.read_typetree()['platforms']:
                item.set_raw_data(metal_shader(item.get_raw_data(), item.serialized_type.node))
        file._m_target_platform = IOS_TARGET  # UnityPy writes this number, not target_platform
        file.mark_changed()
    return bytes(env.file.save(packer='original'))


def main(arguments):
    if len(arguments) != 2:
        print(__doc__.strip())
        return 2
    with open(arguments[0], 'rb') as stream:
        data = convert_bundle(stream.read())
    with open(arguments[1], 'wb') as stream:
        stream.write(data)
    print('%s %d %s' % (arguments[1], len(data), hashlib.sha256(data).hexdigest()))
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
