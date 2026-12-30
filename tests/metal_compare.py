"""Run translated MSL on this computer and compare it with a second route.

clang compiles the MSL text against metal_shim.h. The second route is the GLSL
original through glslangValidator and spirv-cross, or the stock iOS program of
the same shader. Both get the same uniforms, attributes and textures.
"""
import concurrent.futures
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import sifac_metal_shaders as metal  # noqa: E402

TOOLS = ('clang++', 'glslangValidator', 'spirv-cross')
FLAGS = ['-std=c++20', '-O1', '-w', '-ffp-contract=off', '-ftrivial-auto-var-init=zero',
         '-Wno-everything', '-I', str(HERE)]
_ATTRIBUTE = re.compile(r'\[\[[^\[\]]*(?:\[[^\]]*\])?[^\[\]]*\]\]')
_NUMBER = re.compile(r'(?<![\w.])((?:\d+\.\d*|\.\d+)(?:[eE][-+]?\d+)?|\d+[eE][-+]?\d+)(?![\w.])')
_LITERAL = re.compile(r'\b(\w+)(?:\.([xyzwrgba]))?\s*(?:==|!=|<=|>=|<|>)\s*(-?\d+\.\d*)')


def missing_tools():
    return [t for t in TOOLS if not shutil.which(t)]


def host_text(msl):
    """MSL as C++ for the shim. Only spelling changes, no expression does."""
    text = '\n'.join(l for l in msl.split('\n') if not l.startswith(('#include', '#pragma', 'using namespace')))
    names = sorted(set(re.findall(r'\bbool[234] (\w+);', text)))
    text = re.sub(r'\bvec<bool,', 'vec<int,', _ATTRIBUTE.sub('', text))
    if names:
        text = re.sub(r'^(\s*)((%s)(\.\w+)?) = (.*);$' % '|'.join(names),
                      r'\1\2 = shim_bool<decltype(shim_value(\2))>(\5);', text, flags=re.M)
    text = re.sub(r'\bbool([234])\(', r'shim_bool<bool\1>(', text)
    text = re.sub(r'\b((?:float|half|u?int)[234])\(', r'shim_make<\1>(', text)
    return _NUMBER.sub(r'\1f', text)


def members(msl, name):
    found = re.search(r'struct %s\s*\{(.*?)\n\}' % re.escape(name), msl, re.S)
    out = []
    for line in found[1].split('\n') if found else ():
        m = re.match(r'\s*([\w<>:, ]+?)\s+(\w+)((?:\[\d+\])*)\s*;', _ATTRIBUTE.sub('', line))
        if m:
            out.append((m[1], m[2], [int(x) for x in re.findall(r'\d+', m[3])]))
    return out


def short(name):
    return re.sub(r'^(?:vs|in|gs)_(?=[A-Z]+\d+$)', '', {'gl_Position': 'mtl_Position'}.get(name, name))


def signature(msl):
    m = re.search(r'\b(?:vertex|fragment)\s+(\w+)\s+(xlatMtlMain|main0)\((.*?)\)\n\{', msl, re.S)
    rows = []
    depth, start = 0, 0
    text = _ATTRIBUTE.sub(lambda a: '@' + re.sub(r'\W+', '_', a[0]).strip('_') + ' ', m[3]) + ','
    for i, c in enumerate(text):
        depth += (c == '<') - (c == '>')
        if c == ',' and not depth:
            if text[start:i].strip():
                rows.append(text[start:i].strip())
            start = i + 1
    return m[1], m[2], rows


def driver(msl, textures, outputs):
    """C++ that fills the arguments of the entry point by name and stores the results."""
    result, entry, rows = signature(msl)
    before, args = [], []
    for i, row in enumerate(rows):
        tag = re.search(r'@(\w+)', row)[1]
        row = re.sub(r'\s*@\w+\s*', '', row).strip()
        kind, name = re.fullmatch(r'(.*?[\s&*])(\w+)', row, re.S).groups()
        kind = kind.strip()
        plain = re.sub(r'\b(?:constant|const|device)\b|[&*]', '', kind).strip()
        if tag == 'stage_in':
            before.append('%s a%d;' % (plain, i))
            before += ['shim_fill(a%d.%s, "%s");' % (i, n, short(n)) for _, n, _ in members(msl, plain)]
        elif tag.startswith('buffer') and 'device' in kind:
            pointer = 'reinterpret_cast<const %s *>(shim_block() - %d)' % (plain, '*' in kind)
            before.append('auto a%d = %s;' % (i, pointer))
            args.append('a%d' % i if '*' in kind else '*a%d' % i)
            continue
        elif tag.startswith('buffer'):
            before.append('%s a%d;' % (plain, i))
            for _, n, _ in members(msl, plain):
                before.append('shim_fill(a%d.%s, "%s");' % (i, n, n))
        elif tag.startswith('texture'):
            before.append('%s a%d; a%d.id = %d;' % (plain, i, i, textures.index(name)))
        elif tag.startswith('sampler'):
            before.append('metal::sampler a%d;' % i)
        elif tag == 'instance_id':
            before.append('uint a%d = shim_whole("mtl_InstanceID", 0) & 3;' % i)
        elif tag == 'position':
            before.append('float4 a%d; shim_fill(a%d, "gl_FragCoord");' % (i, i))
        else:
            raise ValueError('Unknown entry parameter ' + row)
        args.append('a%d' % i)
    after = ['shim_store(out + %d, o.%s);' % (4 * outputs.index(short(n)), n) for _, n, _ in members(msl, result)
             if short(n) in outputs]
    return 'static void shim_run(float *out) {\n    %s\n    auto o = %s(%s);\n    %s\n}\n' % (
        '\n    '.join(before), entry, ', '.join(args), '\n    '.join(after))


MAIN = r'''
#include <random>
Shim shim;
bool (*shim_texel)(int, float, float, float *) = nullptr;
struct Pick { const char *name; int part; float value; };
static const Pick *picks; static int pick_count;
'''
SUPPORT = r'''
#include "metal_shim.h"
#include <algorithm>
extern float shim_number(const char *name, int item, int part);
inline int shim_whole(const char *name, int item) { return (int)(shim_number(name, item, 0) * 4) & 7; }
template <class T> T shim_value(T);
template <class T> void shim_fill(T &v, const char *name, int item = 0) {
    if constexpr (std::is_array_v<T>) for (int i = 0; i < (int)std::extent_v<T>; i++) shim_fill(v[i], name, i);
    else if constexpr (std::is_integral_v<T>) v = shim_whole(name, item);
    else if constexpr (shape<T>::vector) for (int i = 0; i < shape<T>::n; i++) v[i] = shim_number(name, item, i);
    else v = shim_number(name, item, 0);
}
template <class T> void shim_store(float *out, T v) {
    if constexpr (shape<T>::vector) for (int i = 0; i < shape<T>::n; i++) out[i] = v[i];
    else out[0] = v;
}
extern const uint *shim_block();
'''


def picks(glsl):
    """Values around which the program changes its way."""
    out = {}
    for name, part, value in _LITERAL.findall(glsl):
        at = metal.COMPONENTS.get(part, 0)
        for step in (0, .25, -.25, 1, -1):
            out.setdefault((short(name), at), set()).add(float(value) + step)
    return sorted((n, p, v) for (n, p), values in out.items() for v in values)


def reference(glsl, stage, folder, name, adapt=True):
    """The program through glslang and spirv-cross, as MSL.

    With `adapt` the few lines that depend on the clip space are changed first as
    the converter does it, because both routes then get the same matrices.
    """
    word = 'VERTEX' if stage == metal.VERTEX else 'FRAGMENT'
    text = re.sub(r'^#version.*$', '', glsl, flags=re.M)
    if adapt:
        text = metal.clip_space(text) if stage == metal.VERTEX else metal.depth_space(text)
    text = re.sub(r'\bgl_InstanceID\b', 'gl_InstanceIndex', text)
    base = Path(folder) / name
    source = base.with_suffix('.vert' if stage == metal.VERTEX else '.frag')
    source.write_text('#version 310 es\n#extension GL_OES_texture_3D : enable\n#define %s\n%s' % (word, text))
    spv = base.with_suffix('.spv')
    run = subprocess.run(['glslangValidator', '-V', '-R', '--aml', '--amb', str(source), '-o', str(spv)],
                         capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError('glslang: ' + run.stdout[-1500:])
    run = subprocess.run(['spirv-cross', '--msl', '--msl-version', '20100',
                          '--msl-force-native-arrays', str(spv)], capture_output=True, text=True)
    if run.returncode:
        raise RuntimeError('spirv-cross: ' + run.stderr[-1500:])
    source.unlink()
    spv.unlink()
    return run.stdout


def unit(pairs, special=''):
    """One C++ file for [(name, glsl, stage, own msl, other msl)]."""
    out = [SUPPORT, 'using namespace metal;\n']
    table = []
    for i, (name, glsl, stage, own, other) in enumerate(pairs):
        textures = sorted({re.search(r'(\w+)\s*(?:@|$)', r)[1] for text in (own, other)
                           for r in signature(text)[2] if r.startswith('texture')})
        fields = [members(text, signature(text)[0]) for text in (own, other)]
        outputs = [short(n) for _, n, _ in fields[0]]
        assert sorted(outputs) == sorted(short(n) for _, n, _ in fields[1]), (name, outputs, fields[1])
        for letter, text in zip('ab', (own, other)):
            out.append('namespace p%d%s {\n%s\n%s}\n' % (i, letter, host_text(text), driver(text, textures, outputs)))
            out.append('#undef XLT_REMAP_O\n')
        rows = picks(glsl)
        out.append('static const Pick picks%d[] = {%s{0, 0, 0}};\n' % (
            i, ''.join('{"%s", %d, %.9gf}, ' % r if r[2] % 1 else '{"%s", %d, %.1ff}, ' % r for r in rows)))
        table.append('{p%da::shim_run, p%db::shim_run, picks%d, %d, %d, %d}' % (
            i, i, i, len(rows), len(outputs), stage == metal.VERTEX))
    return ''.join(out), table


HARNESS = r'''
#include <csetjmp>
#include <csignal>
struct Case { void (*own)(float *); void (*other)(float *); const Pick *picks; int pick_count, outputs, vertex_stage; };
static uint32_t word(const char *name, int item, int part) {
    uint32_t h = 2166136261u ^ shim.trial * 0x9e3779b1u;
    for (; *name; name++) h = (h ^ (unsigned char)*name) * 16777619u;
    return shim_hash(h ^ item * 0x85ebca77u ^ part * 0xc2b2ae3du);
}
static float unit(uint32_t h) { return (h >> 8) / 16777216.f; }
static const Pick *current; static int current_count;
bool shim_special(const char *name, int item, int part, uint32_t h, float *v);
static float drawn(const char *name, int item, int part);
float shim_number(const char *name, int item, int part) {
    float v = drawn(name, item, part);
    if (!shim.nudge || v == 0) return v;
    return nextafterf(v, shim_hash(word(name, item, part) ^ shim.nudge * 0x632be5abu) & 1 ? INFINITY : -INFINITY);
}
static float drawn(const char *name, int item, int part) {
    uint32_t h = word(name, item, part);
    float v;
    if (shim_special(name, item, part, h, &v)) return v;
    bool color = !strcmp(name, "COLOR0"); // stored as bytes, 0 to 1
    if (!color && strncmp(name, "hlslcc_mtx", 10) && shim_hash(word(name, item, 77)) % 12 == 0) return 0; // all parts at once
    if (h & 1) {
        int n = 0;
        for (int i = 0; i < current_count; i++) n += !strcmp(current[i].name, name) && current[i].part == part;
        if (n) {
            int k = shim_hash(h) % n;
            for (int i = 0; i < current_count; i++)
                if (!strcmp(current[i].name, name) && current[i].part == part && !k--)
                    return color ? std::min(std::max(current[i].value, 0.f), 1.f) : current[i].value;
        }
    }
    float u = unit(shim_hash(h ^ 0x51ed270bu));
    if (color) return h & 2 ? (int)(u * 50) / 255.f : u;
    switch (shim.trial % 4) {
        case 0: return u;
        case 1: return u * 2 - 1;
        case 2: return u * 12 - 6;
        default: return (float)((int)(u * 9) - 4) * 0.5f;
    }
}
const uint *shim_block() {
    static uint block[4097];
    for (int i = 0; i < 4096; i++) { float v = shim_number("block", i, 0); memcpy(block + 1 + i, &v, 4); }
    return block + 1;
}
static double gap(float a, float b) {
    if (memcmp(&a, &b, 4) == 0 || a == b || (a != a && b != b)) return 0;
    if (a != a || b != b || std::isinf(a) || std::isinf(b)) return 1e30;
    double d = fabs((double)a - b), m = std::max(1.0, std::max(fabs((double)a), fabs((double)b)));
    return d / m;
}
// An integer division by zero has no defined result on the GPU but stops this program.
static sigjmp_buf stop;
static void divided(int) { siglongjmp(stop, 1); }
int main(int argc, char **argv) {
    signal(SIGFPE, divided);
    unsigned trials = argc > 1 ? atoi(argv[1]) : 256;
    for (int c = 0; c < (int)(sizeof(cases) / sizeof(*cases)); c++) {
        const Case &x = cases[c];
        current = x.picks; current_count = x.pick_count;
        double worst = 0; unsigned at = 0, off = 0, wrong = 0, killed = 0, changed = 0;
        volatile unsigned undefined = 0, unstable = 0; int out_at = 0;
        float first[64] = {}, a[64], b[64], wa = 0, wb = 0;
        for (unsigned t = 0; t < trials; t++) {
            shim = Shim(); shim.trial = t;
            shim.gain = t % 7 == 3 ? 0.f : t % 7 == 5 ? 1.8f : 1.f;
            shim.offset = t % 7 == 3 ? (t & 1) : t % 7 == 5 ? -0.4f : 0.f;
            for (int i = 0; i < 64; i++) a[i] = b[i] = -77.25f;
            if (sigsetjmp(stop, 1)) { undefined++; continue; }
            shim.discarded = false; x.own(a); bool da = shim.discarded; int ra = shim.reads;
            shim.discarded = false; shim.reads = 0; shim.second = true; x.other(b); bool db = shim.discarded;
            if (!t) memcpy(first, a, sizeof(a));
            if (memcmp(first, a, sizeof(a))) changed++;
            if (da != db) { wrong++; if (worst < 1e30) worst = 1e30, at = t, out_at = -1; continue; }
            if (da) { killed++; continue; }
            double here = 0;
            for (int i = 0; i < x.outputs * 4; i++) {
                double g = gap(a[i], b[i]);
                here = std::max(here, g);
                if (g > worst) worst = g, at = t, out_at = i, wa = a[i], wb = b[i];
            }
            off += here > 0;
            if (here > TOLERANCE) {
                // Not an error of the route when the last bit of an input does as much.
                double own = 0;
                for (shim.nudge = 1; shim.nudge <= 64; shim.nudge++) {
                    float c[64];
                    for (float &v : c) v = -77.25f;
                    shim.second = shim.discarded = false;
                    x.own(c);
                    for (int i = 0; i < x.outputs * 4; i++) own = std::max(own, gap(a[i], c[i]));
                }
                shim.nudge = 0;
                (own * 4 > here ? unstable : wrong)++;
            }
        }
        printf("%d %.9g %u %d %.9g %.9g %u %u %u %u %u %u\n", c, worst, at, out_at, wa, wb, wrong, off, killed, changed,
               (unsigned)undefined, (unsigned)unstable);
    }
}
'''
# Lamps that reach the points of the test: position and range, axis and cone, colour.
SPECIAL = r'''
bool shim_special(const char *name, int item, int part, uint32_t h, float *v) {
    float u = unit(shim_hash(h ^ 0x2545f491u));
    // Never a matrix without an inverse.
    if (!strcmp(name, "hlslcc_mtx4x4unity_MatrixVP")) { *v = u * 5 - 2.5f; return true; }
    if (!strcmp(name, "_Sf59Count")) { static const float n[] = {0, 1, 4, 17, 48, 60}; *v = n[h % 6]; return true; }
    if (!strcmp(name, "_Sf59Lamp")) {
        if (item % 3 == 0) *v = part == 3 ? 1 + u * 12 : u * 8 - 4;
        else if (item % 3 == 1) *v = part == 3 ? (h & 1 ? 1.f : u * 1.6f - .8f) : u * 1.2f - .6f;
        else *v = u * 1.5f;
        return true;
    }
    return false;
}
'''


# The live panels keep their particle lists in rows of _MainTex. Random bytes would
# point outside of the lists, so these programs get small lists that make sense.
PANEL = r'''
static uint panel_halves(float a, float b) {
    _Float16 v[2] = {(_Float16)a, (_Float16)b};
    uint w; memcpy(&w, v, 4); return w;
}
static int panel_tick() { return 400 + shim.trial * 37 % 3000; }
static uint panel_record(int field, uint h, int layers, bool twin) {
    float a = unit(h) * 2 - 1, b = unit(shim_hash(h)) * 2 - 1;
    switch (field) {
        case 0: return (h % layers) << 16 | (uint)(panel_tick() - (int)(h >> 8) % (twin ? 26 : 300) + 1);
        case 1: return panel_halves(a * 700, b * 400);
        case 2: return panel_halves(a, b);
        case 3: return twin ? panel_halves(300 + a * 280, 300 + b * 280) : panel_halves(500 + a * 450, b * .1f);
        case 4: return twin ? panel_halves((float)(h % 8), 0) : panel_halves(200 + a * 180, .9f + b * .8f);
        case 6: if (!twin) return panel_halves(a * .002f, b * .002f);
    }
    return h;
}
static uint panel_word(int a) {
    uint h = shim_hash(a * 0x9e3779b1u ^ shim.trial * 0x85ebca77u);
    uint list = h % 2000 | ((h >> 12) % MAX_PER_CELL + 2) << 24, ids = h % 60 | (h >> 9) % 60 << 16;
    float x = unit(h), y = unit(shim_hash(h));
    if (a < LIST) return list;
    if (a < RECORDS) return ids;
    if (a < KEYS) return panel_record((a - RECORDS) % 7, h, LAYERS, false);
    if (a < TWIN_HEADER) return panel_halves(x * 1.4f, y);
    if (a < TWIN_ORDER) return list;
    if (a < TWIN_REC) return ids;
    if (a < TWIN_CURVE) return panel_record((a - TWIN_REC) % 7, h, 4, true);
    return panel_halves(x * 1.4f, .3f + y);
}
static bool panel_texel(int, float x, float y, float *out) {
    if (x < 0 || y < META_ROW || y >= SPRITE_ROW) return false;
    uint w = panel_word(((int)y - META_ROW) * 3840 + (int)x);
    for (int i = 0; i < 4; i++) out[i] = (w >> i * 8 & 255) / 255.f;
    return true;
}
bool shim_special(const char *name, int item, int part, uint32_t h, float *v) {
    static const float mask[] = {1, 2, 4, 9, 10, 12, 1, 2, 4, 3, -1};
    shim_texel = panel_texel;
    if (strcmp(name, "v_GroupScreen")) return shim_more(name, item, part, h, v);
    *v = part ? mask[h % 11] : (panel_tick() + unit(h)) / 60;
    return true;
}
'''


def panel(glsl):
    names = 'MAX_PER_CELL LIST RECORDS KEYS TWIN_HEADER TWIN_ORDER TWIN_REC TWIN_CURVE META_ROW SPRITE_ROW'.split()
    found = dict(re.findall(r'const highp int (\w+) = (\d+);', glsl), LAYERS=re.search(r'glowParams\[(\d+)\]', glsl)[1])
    return (SPECIAL.replace('shim_special', 'shim_more') + 'enum { %s };' %
            ', '.join('%s = %s' % (n, found.get(n, 1 << 30)) for n in names + ['LAYERS']) + PANEL)


def compare(pairs, folder, *, trials=256, tolerance=1e-4, special=SPECIAL, group=24, jobs=2, half=False, flags=()):
    """Return {name: result row} for the pairs; needs clang++."""
    folder = Path(folder)
    results = {}

    alone = [p for p in pairs if 'particleWord(' in p[1]]
    others = [p for p in pairs if 'particleWord(' not in p[1]]
    parts = [[p] for p in alone] + [others[k:k + group] for k in range(0, len(others), group)]

    def work(k):
        part = parts[k]
        body, table = unit(part)
        source = folder / ('unit%d.cpp' % k)
        head = '#define TOLERANCE %g\n' % tolerance + ('#define SHIM_HALF\n' if half else '')
        cpp = head + body.replace('using namespace metal;\n', 'using namespace metal;\n' + MAIN, 1)
        cpp += 'struct Case;\n' + HARNESS.replace(
            'static uint32_t word', 'static const Case cases[] = {%s};\nstatic uint32_t word' % ',\n'.join(table), 1)
        cpp += panel(part[0][1]) if part[0] in alone else special
        source.write_text(cpp)
        program = source.with_suffix('')
        run = subprocess.run(['clang++', *FLAGS, *flags, str(source), '-o', str(program)], capture_output=True, text=True)
        if run.returncode:
            return part, run.stderr
        try:
            done = subprocess.run([str(program), str(trials)], capture_output=True, text=True, timeout=900)
        except subprocess.TimeoutExpired as e:
            return part, 'timeout ' + str(e.stdout or b'')[-300:]
        if done.returncode:
            return part, 'exit %d %s' % (done.returncode, done.stdout[-300:])
        program.unlink()
        source.unlink()
        return part, done.stdout

    with concurrent.futures.ThreadPoolExecutor(jobs) as pool:
        for part, text in pool.map(work, range(len(parts))):
            lines = text.split('\n')
            if re.match(r'\d+ \S+ \d+ ', text):
                for line in lines:
                    if line:
                        f = line.split()
                        results[part[int(f[0])][0]] = dict(
                            worst=float(f[1]), trial=int(f[2]), output=int(f[3]), own=float(f[4]), other=float(f[5]),
                            wrong=int(f[6]), inexact=int(f[7]), discarded=int(f[8]), changed=int(f[9]),
                            undefined=int(f[10]), unstable=int(f[11]))
            else:
                for row in part:
                    results[row[0]] = dict(error=text[:3000])
    return results


# ------------------------------------------------------------- real shaders

def shader_trees(bundle):
    """{path id: typetree} of the Shader objects in a plain bundle."""
    import UnityPy
    env = UnityPy.load(bundle if isinstance(bundle, bytes) else str(bundle))
    return {o.path_id: o.read_typetree() for o in env.objects if o.type.name == 'Shader'}


def programs_of(bundles):
    """[(name, GLSL, stage)] for every different stage of the GLES programs in plain bundles."""
    found = {}
    for bundle in bundles:
        for tree in shader_trees(bundle).values():
            if metal.GLES3 in tree['platforms'] and tree['compressedBlob']:
                for program in metal.parse_blob(metal.platform_blob(tree, metal.GLES3))[0]:
                    for stage in (metal.VERTEX, metal.FRAGMENT) if program.code else ():
                        found.setdefault((metal.stage_source(program.code.decode('utf-8'), stage), stage),
                                         tree['m_ParsedForm']['m_Name'])
    return [('%s|%d|%d' % (name, i, stage), glsl, stage) for i, ((glsl, stage), name) in enumerate(found.items())]


def with_reference(programs, folder):
    """Rows for `compare`: our text against glslangValidator and spirv-cross."""
    return [(name, glsl, stage, metal.translate(glsl, stage).text, reference(glsl, stage, folder, 'r'))
            for name, glsl, stage in programs]


def summary(results):
    good = [r for r in results.values() if 'error' not in r]
    return {'programs': len(results), 'not_run': len(results) - len(good),
            'bit_exact': sum(r['worst'] == 0 for r in good), 'wrong': sum(r['wrong'] > 0 for r in good),
            'worst': max((r['worst'] for r in good), default=0),
            'trials_without_result': sum(r['undefined'] + r['unstable'] for r in good)}


def _slots(text):
    """Sampler lines without their slot, in one order: the slots are free as long as the tables agree."""
    return re.sub(r'(?:    sampler \w+ \[\[ sampler \(\d+\) \]\],\n)+',
                  lambda m: ''.join(sorted(re.sub(r'\(\d+\)', '(n)', line) for line in m[0].splitlines(True))), text)


# Ways of writing the same thing in which the stock text differs from ours.
NOTATION = (
    ('float3 uniforms are swizzled through a padded float4',
     lambda t: re.sub(r'(\w+\.\w+)\.xxyz\.yzw', r'float3(\1.x, \1.y, \1.z)', re.sub(r'\.xyzx\.(?=[xyz])', '.', t))),
    ('sampler slots in another order', _slots),
    ('integers in hexadecimal', lambda t: re.sub(r'\b(0x[0-9a-fA-F]+)(u?)\b', lambda m: str(int(m[1], 16)) + m[2], t)),
    ('discard on one line', lambda t: re.sub(r'\{\s*discard_fragment\(\);\s*\}', '{discard_fragment();}', t)),
    ('dot() is stored in a half without a cast', lambda t: re.sub(r'= half\((dot\(.*\))\);', r'= \1;', t)),
    ('float2(x) is written float2(x, x)',
     lambda t: re.sub(r'\b(float|half)([234])\(([-\w.]+)(?:, \3)+\)', r'\1\2(\3)', t)),
)


def _named(value, names):
    if isinstance(value, dict):
        return {k: names[v] if k == 'm_NameIndex' else [names[i] for i in v] if k == 'm_KeywordIndices' else _named(v, names)
                for k, v in value.items() if k != 'm_SamplerIndex'}
    return [_named(v, names) for v in value] if isinstance(value, list) else value


def stock_report(folder):
    """Convert the Android shaders of stock pairs and count what equals the iOS ones."""
    folder = Path(folder)
    count = dict.fromkeys(('shaders', 'programs', 'blob_round_trip', 'names_equal', 'tables_equal', 'sampler_slots_equal'), 0)
    text = {'different': 0, 'exact': 0, 'notation': 0, 'other': 0, 'classes': {name: 0 for name, _ in NOTATION}}
    other, everything, seen, done = [], [], set(), set()
    for ios in sorted(folder.glob('i_*.unity')):
        android = shader_trees(folder / ('a' + ios.name[1:]))
        for path, stock in shader_trees(ios).items():
            if path in seen:
                continue
            seen.add(path)
            count['shaders'] += 1
            raw = metal.platform_blob(stock, metal.METAL)
            programs, order = metal.parse_blob(raw)
            count['blob_round_trip'] += metal.pack_blob(programs, order) == raw
            new = metal.convert(android[path])
            ours, _ = metal.parse_blob(metal.platform_blob(new, metal.METAL))
            old = metal.parse_blob(metal.platform_blob(android[path], metal.GLES3))[0]
            same = True
            for one, two, three in zip(*(t['m_ParsedForm']['m_SubShaders'] for t in (new, stock, android[path]))):
                for a, b, c in zip(one['m_Passes'], two['m_Passes'], three['m_Passes']):
                    same &= a['m_NameIndices'] == b['m_NameIndices']
                    na, nb = metal.names_of(a['m_NameIndices']), metal.names_of(b['m_NameIndices'])
                    sources = {tuple(s['m_KeywordIndices']): old[s['m_BlobIndex']].code for s in c['progVertex']['m_SubPrograms']}
                    for stage in metal.STAGES[:2]:
                        for x, y, z in zip(*(t[stage]['m_SubPrograms'] for t in (a, b, c)), strict=True):
                            count['programs'] += 1
                            p, q = ours[x['m_BlobIndex']], programs[y['m_BlobIndex']]
                            count['tables_equal'] += (
                                _named(x, na) == _named(y, nb) and x['m_BlobIndex'] == y['m_BlobIndex'] and
                                (p.kind, p.keywords, p.channels, p.source_map, p.groups, p.stats) ==
                                (q.kind, q.keywords, q.channels, q.source_map, q.groups, q.stats))
                            count['sampler_slots_equal'] += p.binds == q.binds
                            key = p.code, q.code
                            if key in done:
                                continue
                            done.add(key)
                            text['different'] += 1
                            mine, theirs = metal.metal_source(p.code), metal.metal_source(q.code)
                            glsl = sources[tuple(z['m_KeywordIndices'])].decode('utf-8')
                            row = '%s %d' % (stock['m_ParsedForm']['m_Name'], len(done)), glsl, p.kind, mine, theirs
                            everything.append(row)
                            if mine == theirs:
                                text['exact'] += 1
                                continue
                            used = []
                            for name, change in NOTATION:
                                before = mine, theirs
                                mine, theirs = change(mine), change(theirs)
                                if before != (mine, theirs):
                                    used.append(name)
                            if mine != theirs:
                                text['other'] += 1
                                other.append(row)
                                continue
                            text['notation'] += 1
                            for name in used:
                                text['classes'][name] += 1
            count['names_equal'] += same
    return dict(count, text=text, other=other, everything=everything)


def main(arguments):
    """Convert every GLES program of plain bundles and compare it with its original."""
    trials = 256
    if arguments[:1] == ['--trials']:
        trials, arguments = int(arguments[1]), arguments[2:]
    if not arguments or missing_tools():
        print('metal_compare.py [--trials N] BUNDLE...   needs ' + ', '.join(TOOLS))
        return 2
    with tempfile.TemporaryDirectory() as folder:
        rows = with_reference(programs_of(arguments), folder)
        strict = compare([(n, g, s, own, own) for n, g, s, own, _ in rows], folder, trials=1, half=True, flags=('-O0',))
        results = compare(rows, folder, trials=trials)
    print(json.dumps(dict(summary(results), trials=trials, types_fit=sum('error' not in r for r in strict.values())), indent=1))
    bad = {n: r for n, r in list(results.items()) + list(strict.items()) if 'error' in r or r['wrong']}
    for name, row in bad.items():
        print(name, row)
    return 1 if bad else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
