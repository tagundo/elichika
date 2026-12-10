"""Exercise the Android camera ownership and cleanup code against managed-call doubles."""
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest


HEADER = Path(__file__).with_name('android_mv_source_diffusion.h')
FUNCTIONS = ('command_handle', 'expected_order', 'stop_rendering', 'within', 'read_controls',
             'clone_materials', 'apply_export', 'release_export')


def function(text, name):
    match = re.search(r'^\w+ ' + name + r'\([^\n]+\) \{|^\w+ ' + name + r'\(\) \{', text, re.M)
    assert match, name
    pos = match.end()
    braces = 1
    while braces:
        braces += (text[pos] == '{') - (text[pos] == '}')
        pos += 1
    return text[match.start():pos]


HARNESS = r'''
#include <cassert>
#include <cmath>
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <limits>
using std::isfinite;
constexpr int32_t after_everything = 20;
constexpr char source_step[] = "step", source_tone[] = "tone", source_exponent[] = "exponent";
struct Vector { float x, y, z, w; };
struct Field { size_t offset; };
struct Method { int info; void *owner; };
struct Buffer { uintptr_t native; };
struct Controls { float step, power; Vector tone; };
struct Material { void *source = nullptr; int32_t flags = 0; };
int material_class;
Material copies[12];
unsigned allocated;
struct Retained {
 void *value = nullptr;
 void *get() const { return value; }
 bool retain(void *object) { value = object; return value != nullptr; }
 void reset() { value = nullptr; }
};
struct {
 Field command_pointer{offsetof(Buffer,native)};
 int remove_commands = 1, command_dispose = 2, get_float = 3, get_vector = 4;
 Method material_copy{7, &material_class}, material_hide_flags{8, &material_class}, execute_commands{9, nullptr};
} api;
struct { int command_clear = 5, camera_commands = 6, rt_created = 10; } m;
struct {
 void *string_new(const char *name) { return const_cast<char *>(name); }
 void *object_new(void *owner) { assert(owner == &material_class && allocated < 12); return &copies[allocated++]; }
} e;
struct DepthPasses {};
struct {
 Retained commands, camera, stock_commands, source, target[3];
 bool attached = false;
 float step_scale = 0;
 int32_t width = 0, height = 0;
 Retained material[4], authored[4];
 DepthPasses dof{};
} session;
struct {
 Retained commands, material[4], target[3], output;
 uint64_t frames = 0;
} export_passes;
struct Array { void *entries[3]; uint32_t count; };
Array camera_commands;
bool fail_removal, fail_execute;
unsigned removed, cleared, disposed, destroyed, executed;
void *retired;
void *reference(int method, void *camera, void **args) {
 assert(method == m.camera_commands && camera && *static_cast<int32_t *>(args[0]) == 20);
 return &camera_commands;
}
uint32_t length(void *array, uint32_t max) {
 uint32_t count = static_cast<Array *>(array)->count;
 return count <= max ? count : UINT32_MAX;
}
void *element(void *array, uint32_t index) { return static_cast<Array *>(array)->entries[index]; }
template<class T> T load(void *object, size_t offset) {
 T value; std::memcpy(&value, static_cast<char *>(object) + offset, sizeof(value)); return value;
}
bool field_object(void *object, const Field &) { return object != nullptr; }
bool alive(void *object) { return object && object != retired; }
void destroy(Retained &item) { if (item.get()) ++destroyed; item.reset(); }
void release_depth(DepthPasses &) {}
namespace dof { void release_capture() {} }
bool invoke_void(int method, void *object, void **args = nullptr) {
 assert(object);
 if (method == api.remove_commands) {
  assert(*static_cast<int32_t *>(args[0]) == 20 && args[1] == session.commands.get());
  ++removed; return !fail_removal;
 }
 if (method == api.command_dispose) {
  ++disposed; assert(object == session.commands.get() || object == export_passes.commands.get());
 }
 else if (method == m.command_clear) { ++cleared; assert(object == session.commands.get()); }
 else assert(false);
 return true;
}
bool invoke_void(const Method &method, void *object, void **args) {
 if (method.info == api.execute_commands.info) {
  assert(!object && args[0] == export_passes.commands.get());
  ++executed; return !fail_execute;
 }
 auto &material = *static_cast<Material *>(object);
 if (method.info == api.material_copy.info) {
  assert(!material.source && args[0] != object);
  material.source = args[0];
 } else {
  assert(method.info == api.material_hide_flags.info && material.source);
  material.flags = *static_cast<int32_t *>(args[0]);
 }
 return true;
}
bool value(int method, void *object, float *output, void **args) {
 assert(method == api.get_float);
 auto &material = *static_cast<Controls *>(object);
 *output = args[0] == source_step ? material.step : material.power;
 return true;
}
bool value(int method, void *object, Vector *output, void **) {
 assert(method == api.get_vector);
 *output = static_cast<Controls *>(object)->tone;
 return true;
}
bool value(int method, void *object, uint8_t *output) {
 assert(method == m.rt_created);
 *output = alive(object);
 return true;
}
constexpr int ANDROID_LOG_INFO = 4;
void __android_log_print(int, const char *, const char *, unsigned long long frames) { assert(frames == 1); }

ACTUAL_FUNCTIONS

int main() {
 Buffer stock{1}, stock_wrapper{1}, owned{2}, owned_wrapper{2}, another{3}, disposed_wrapper{0};
 int camera, render_source, scratch;
 camera_commands = {{&stock_wrapper, nullptr, nullptr}, 1};
 assert(expected_order(&camera, &stock));
 assert(!expected_order(&camera, &disposed_wrapper));
 assert(!expected_order(&camera, &stock, &owned));
 camera_commands = {{&stock_wrapper, &owned_wrapper, nullptr}, 2};
 assert(expected_order(&camera, &stock, &owned));
 assert(!expected_order(&camera, &stock, &another));
 camera_commands = {{&owned_wrapper, &stock_wrapper, nullptr}, 2};
 assert(!expected_order(&camera, &stock, &owned));
 camera_commands = {{&stock_wrapper, &stock, nullptr}, 2};
 assert(!expected_order(&camera, &stock, &stock));
 camera_commands = {{&stock_wrapper, &owned_wrapper, &another}, 3};
 assert(!expected_order(&camera, &stock, &owned));

 session = {{&owned}, {&camera}, {&stock}, {&render_source}, {{&scratch},{&scratch},{&scratch}}, true, 3, 1280, 720, {}, {}};
 fail_removal = true;
 assert(!stop_rendering());
 assert(removed == 1 && cleared == 1 && disposed == 0 && destroyed == 0 && session.attached);
 assert(!session.width && !session.height);
 fail_removal = false;
 assert(stop_rendering());
 assert(removed == 2 && cleared == 1 && disposed == 1 && destroyed == 3 && !session.attached);
 assert(!session.camera.get() && !session.source.get() && !session.commands.get());
 assert(!session.width && !session.height && stop_rendering());
 assert(removed == 2 && disposed == 1 && destroyed == 3);
 session = {{&owned}, {&camera}, {&stock}, {&render_source}, {{&scratch},{&scratch},{&scratch}}, true, 3, 1280, 720, {}, {}};
 retired = &camera;
 assert(stop_rendering());
 assert(removed == 2 && disposed == 2 && destroyed == 6);

 Material authored[4];
 for (size_t i = 0; i < 4; ++i) assert(session.authored[i].retain(&authored[i]));
 assert(clone_materials(session.material));
 for (size_t i = 0; i < 4; ++i) {
  const auto *copy = static_cast<Material *>(session.material[i].get());
  assert(copy != &authored[i] && copy->source == &authored[i] && copy->flags == 32 && !authored[i].flags);
 }
 void *first = session.material[0].get();
 assert(stop_rendering() && destroyed == 10);
 assert(!session.material[0].get() && session.authored[0].get() == &authored[0]);
 assert(clone_materials(session.material) && session.material[0].get() != first);
 assert(stop_rendering() && destroyed == 14);
 retired = &authored[2];
 assert(!clone_materials(session.material) && allocated == 10);
 assert(stop_rendering() && destroyed == 16);
 assert(session.authored[2].get() == &authored[2] && !session.material[2].get());

 Controls x{3, 0, {}}, y{3, 0, {}}, composite{0, 3, {1, 1, 1, .3f}};
 bool enabled = false;
 assert(read_controls(&x, &y, &composite, &enabled) && enabled && session.step_scale == 3);
 y.step = 2;
 assert(!read_controls(&x, &y, &composite, &enabled));
 y.step = x.step;
 composite.tone.w = 0;
 assert(read_controls(&x, &y, &composite, &enabled) && !enabled);
 composite.tone.w = .3f;
 composite.power = std::numeric_limits<float>::quiet_NaN();
 assert(!read_controls(&x, &y, &composite, &enabled));

 int output;
 void *readback = &render_source;
 assert(apply_export(&readback) && readback == &render_source && !executed);
 assert(export_passes.commands.retain(&owned) && export_passes.output.retain(&output));
 for (auto &target : export_passes.target) assert(target.retain(&scratch));
 for (auto &material : export_passes.material) assert(material.retain(&authored[0]));
 retired = &scratch;
 assert(!apply_export(&readback) && readback == &render_source && !executed);
 retired = nullptr;
 fail_execute = true;
 assert(!apply_export(&readback) && readback == &render_source && executed == 1);
 fail_execute = false;
 assert(apply_export(&readback) && readback == &output && executed == 2 && export_passes.frames == 1);
 release_export();
 assert(disposed == 3 && destroyed == 24 && !export_passes.frames);
 readback = &render_source;
 assert(apply_export(&readback) && readback == &render_source && executed == 2);
 assert(!session.commands.get() && session.authored[0].get() == &authored[0]);
 return 0;
}
'''


WORKER_BINDER_HARNESS = r"""
#include <cassert>
#include <cstdint>
enum Slot { TIME, LIVE, MUSIC, MEMBER, OVERLAY, WIDTH, HEIGHT, LATE, POST, SLOTS };
struct Sidecar {
 uint32_t ready = 0, region = 1;
 uintptr_t original[SLOTS]{}, callback[SLOTS]{};
};
struct Image { uintptr_t bias; Sidecar *side; };
struct Found { Image il, unity; };
struct { bool string_new = true; } e;
struct { uintptr_t entry[SLOTS]{}; } original;
uint32_t region;
bool editor_diffusion_bound;
void editor_diffusion_live_update(void *, const void *) {}
void editor_diffusion_time_update(void *) {}

ACTUAL_FUNCTIONS

int main() {
 Sidecar il, unity;
 Found found{{0x1000,&il},{0x2000,&unity}};
 il.original[LIVE] = 0x20;
 unity.original[TIME] = 0x40;
 il.region = 2;
 assert(!install_editor_diffusion(found));
 assert(!il.ready && !unity.ready && !editor_diffusion_bound);
 il.region = 1;
 e.string_new = false;
 assert(!install_editor_diffusion(found));
 assert(!il.ready && !unity.ready && !editor_diffusion_bound);
 e.string_new = true;
 assert(install_editor_diffusion(found));
 assert(il.ready == 1 && unity.ready == 1 && region == 1 && editor_diffusion_bound);
 assert(original.entry[LIVE] == 0x1020 && original.entry[TIME] == 0x2040);
 for (unsigned slot = 0; slot < SLOTS; ++slot) {
  assert((il.callback[slot] != 0) == (slot == LIVE));
  assert((unity.callback[slot] != 0) == (slot == TIME));
  if (slot != TIME && slot != LIVE) assert(!original.entry[slot]);
 }
 assert(il.callback[LIVE] == reinterpret_cast<uintptr_t>(editor_diffusion_live_update));
 assert(unity.callback[TIME] == reinterpret_cast<uintptr_t>(editor_diffusion_time_update));
 return 0;
}
"""


class SourceDiffusionTest(unittest.TestCase):
    def compile_and_run(self, source):
        with tempfile.TemporaryDirectory() as folder:
            cpp = Path(folder, 'test.cpp')
            cpp.write_text(source)
            executable = Path(folder, 'test')
            subprocess.run([os.environ.get('CXX', 'c++'), '-std=c++17', '-Wall', '-Wextra', '-Werror',
                str(cpp), '-o', str(executable)], check=True)
            subprocess.run([str(executable)], check=True)


    def test_command_order_detach_and_authored_controls(self):
        source_text = HEADER.read_text()
        methods = '\n'.join(function(source_text, name) for name in FUNCTIONS)
        self.compile_and_run(HARNESS.replace('ACTUAL_FUNCTIONS', methods))

    def test_worker_binds_only_live_and_clock_sweep(self):
        source_text = HEADER.with_name('android_mv_game_bindings.cpp').read_text()
        install = function(source_text, 'install_editor_diffusion')
        self.compile_and_run(WORKER_BINDER_HARNESS.replace('ACTUAL_FUNCTIONS', install))

    def test_stock_gles_can_read_forward_depth_when_unity_strips_the_direction(self):
        source_text = HEADER.with_name('android_mv_source_dof.h').read_text()
        read_depth = function(source_text, 'reversed_depth')
        self.compile_and_run(r'''
#include <cassert>
#include <cstdint>
struct Method { bool info; };
struct { Method reversed_depth, graphics_device_type; } api{{false}, {true}};
int32_t device = 11;
bool value(Method method, void *, int32_t *value) { *value = device; return method.info; }
bool value(Method method, void *, uint8_t *value) { *value = 1; return method.info; }
ACTUAL_FUNCTIONS
int main() {
 uint8_t reversed = 1;
 assert(reversed_depth(&reversed) && reversed == 0);
 device = 21; // Vulkan cannot inherit OpenGLES3's depth convention.
 assert(!reversed_depth(&reversed));
 api.reversed_depth.info = true;
 assert(reversed_depth(&reversed) && reversed == 1);
 api.reversed_depth.info = api.graphics_device_type.info = false;
 assert(!reversed_depth(&reversed));
}
'''.replace('ACTUAL_FUNCTIONS', read_depth))


if __name__ == '__main__':
    unittest.main()
