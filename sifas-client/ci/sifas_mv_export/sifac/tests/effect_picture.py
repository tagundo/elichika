"""Draw the recorded full-screen passes of a stage with its GLES and its Metal programs.

    render_test passes ... (device OpenGLES3) -> D88's picture
    render_test passes ... (device Metal)     -> ours

The test scene is made up: a colour ramp with lamps, from the near plane to 120 m.
The passes, sizes, formats and values are the recorded ones, the programs come from
the stage's own bundle, and each device gets the depth its own buffer would hold.
metal_compare.py runs the programs on this computer; no GPU takes part.
"""
from pathlib import Path
import re
import subprocess
import sys

MAIN = r'''
#include <cstdio>
#include <iostream>
#include <map>
#include <sstream>
#include <string>
#include <vector>
struct Image { int w = 0, h = 0, format = 0; std::vector<float> texel; };    // row 0 is v = 0
struct Number { float v[4], f; };
static std::map<int, Image> images;
static std::map<std::string, Number> numbers;
static std::map<std::string, int> textures;
static float uv[2];
static const Image *bound[8];
float shim_number(const char *name, int, int part) {
    if (!strcmp(name, "uv")) return uv[part & 1];
    auto at = numbers.find(name);
    if (at == numbers.end()) { fprintf(stderr, "no value for %s\n", name); exit(1); }
    return at->second.v[part] + (part ? 0 : at->second.f);
}
const uint *shim_block() { return nullptr; }
static bool look(int id, float u, float v, float *out) {
    const Image &i = *bound[id];
    const auto at = [&](int x, int y) { return &i.texel[4 * (std::clamp(y, 0, i.h - 1) * size_t(i.w) + std::clamp(x, 0, i.w - 1))]; };
    if (i.format == 1 || i.format == 14) {      // depth is read without a filter
        memcpy(out, at(int(floorf(u * i.w)), int(floorf(v * i.h))), 16);
        return true;
    }
    const float x = u * i.w - .5f, y = v * i.h - .5f, left = floorf(x), low = floorf(y), a = x - left, b = y - low;
    const float *p = at(int(left), int(low)), *q = at(int(left) + 1, int(low)), *r = at(int(left), int(low) + 1), *s = at(int(left) + 1, int(low) + 1);
    for (int c = 0; c < 4; c++) out[c] = (p[c] * (1 - a) + q[c] * a) * (1 - b) + (r[c] * (1 - a) + s[c] * a) * b;
    return true;
}
bool (*shim_texel)(int, float, float, float *) = look;
struct Program { const char *name; void (*metal)(float *), (*gl)(float *); std::vector<std::string> textures; };
extern const std::vector<Program> programs;
static float distance_at(float x, float y) { return .3f * powf(400.f, .5f * (x + y)) + (fmodf(x * 7, 1) < .3f ? 1.5f : 0); }
int main(int, char **args) {
    const bool metal = !strcmp(args[1], "metal"), reversed = !strcmp(args[2], "reversed");
    std::string line;
    int depth = 0;
    while (std::getline(std::cin, line)) {
        std::istringstream in(line);
        std::string what, name;
        in >> what;
        if (what == "colour" || what == "light" || what == "depth") {
            int id, w, h, format;
            in >> id >> w >> h >> format;
            if (what == "depth") depth = id;
            Image &i = images[id] = {w, h, format, std::vector<float>(4 * size_t(w) * h)};
            for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
                float *p = &i.texel[4 * (y * size_t(w) + x)], u = (x + .5f) / w, v = (y + .5f) / h;
                const double n = .3f, f = 500, z = std::min(499.f, std::max(.31f, distance_at(u, v)));
                const bool lamp = (x / 8) % 16 == 3 && (y / 8) % 12 == 5;
                if (what == "depth") p[0] = p[1] = p[2] = float(reversed ? n * (f - z) / (z * (f - n)) : f * (z - n) / (z * (f - n))), p[3] = 1;
                else {
                    p[0] = .15f + .6f * u; p[1] = .1f + .5f * v; p[2] = (x / 40 + y / 40) % 2 ? .6f : .2f; p[3] = 1;
                    if (lamp) for (int c = 0; c < 3; c++) p[c] = what == "light" ? 3.5f - c : 1;
                }
            }
        } else if (what == "pass") {
            static int source, target, w, h, format;
            in >> name >> source >> target >> w >> h >> format;
            numbers.clear();
            textures = {{"_MainTex", source}, {"_CameraDepthTexture", depth}};
            const Program *program = nullptr;
            for (auto &p : programs) if (name == p.name) program = &p;
            if (!program) { fprintf(stderr, "no program %s\n", name.c_str()); return 1; }
            while (std::getline(std::cin, line) && line != "draw") {
                std::istringstream row(line);
                std::string key;
                Number n;
                int texture;
                row >> key >> key >> n.v[0] >> n.v[1] >> n.v[2] >> n.v[3] >> n.f >> texture;
                numbers[key] = n;
                if (texture) textures[key] = texture;
            }
            static const Image empty{1, 1, 0, {0, 0, 0, 0}};
            for (size_t k = 0; k < program->textures.size(); k++) {
                auto at = textures.find(program->textures[k]);
                auto from = at == textures.end() ? images.end() : images.find(at->second);   // absent: never read
                bound[k] = from == images.end() ? &empty : &from->second;
            }
            Image drawn{w, h, format, std::vector<float>(4 * size_t(w) * h)};
            for (int y = 0; y < h; y++) for (int x = 0; x < w; x++) {
                uv[0] = (x + .5f) / w, uv[1] = (y + .5f) / h;
                float *p = &drawn.texel[4 * (y * size_t(w) + x)];
                (metal ? program->metal : program->gl)(p);
                if (!format) for (int c = 0; c < 4; c++) p[c] = roundf(std::clamp(p[c], 0.f, 1.f) * 255) / 255;
            }
            images[target] = std::move(drawn);
            Image &last = images[target];
            if (!format && w == images[depth].w && !name.compare(name.size() - 9, 9, "Composite")) {
                std::vector<uint8_t> bytes;
                for (float c : last.texel) bytes.push_back(uint8_t(c * 255 + .5f));
                fwrite(bytes.data(), 1, bytes.size(), stdout);
            }
        }
    }
}
'''


def build(tools, bundle, folder):
    """A program that replays passes with the screen effect programs of `bundle`."""
    sys.path.insert(0, str(tools))
    import metal_compare as compare
    folder, pieces, rows = Path(folder), [], []
    metal, found = compare.metal, {}
    for tree in compare.shader_trees(bundle).values():
        form = tree['m_ParsedForm']
        if re.match(r'Hidden/Elichika/Sifac(Diffusion|DepthOfField)/', form['m_Name']):
            # A GLES program has both stages and belongs to the vertex side. The blob also
            # holds programs of the shader it was made from; the pass names its own.
            used, = {program['m_BlobIndex'] for level in form['m_SubShaders'] for step in level['m_Passes']
                     for program in step['progVertex']['m_SubPrograms']}
            code = metal.parse_blob(metal.platform_blob(tree, metal.GLES3))[0][used].code
            found[form['m_Name']] = metal.stage_source(code.decode(), metal.FRAGMENT)
    for i, (shader, glsl) in enumerate(sorted(found.items())):
        texts = [metal.translate(glsl, metal.FRAGMENT).text,
                 compare.reference(glsl, metal.FRAGMENT, folder, 'program', adapt=False)]
        textures = sorted({re.search(r'(\w+)\s*(?:@|$)', row)[1] for text in texts
                           for row in compare.signature(text)[2] if row.startswith('texture')})
        for letter, text in zip('mg', texts):
            pieces.append('namespace p%d%s {\n%s\n%s}\n#undef XLT_REMAP_O\n' % (
                i, letter, compare.host_text(text), compare.driver(text, textures, ['SV_Target0'])))
        rows.append('{"%s", p%dm::shim_run, p%dg::shim_run, {%s}}' % (shader, i, i, ', '.join(f'"{t}"' for t in textures)))
    source, program = folder / 'picture.cpp', folder / 'picture'
    source.write_text(compare.SUPPORT + 'using namespace metal;\nShim shim;\n' + ''.join(pieces) +
                      MAIN + 'const std::vector<Program> programs = {%s};\n' % ',\n'.join(rows))
    subprocess.run(['clang++', *[f for f in compare.FLAGS if f != '-O1'], '-O2', '-I', str(tools), str(source), '-o', str(program)], check=True)
    return program, sorted(found)


def draw(program, passes, route, depth):
    """{'screen': RGBA8 bytes, 'mp4': RGBA8 bytes}"""
    result = {}
    for part in passes.split('picture ')[1:]:
        what, rest = part.split('\n', 1)
        run = subprocess.run([str(program), route, depth], input=rest.encode(), capture_output=True)
        if run.returncode:
            raise RuntimeError(run.stderr.decode(errors='replace')[-2000:])
        result[what] = run.stdout
    return result
