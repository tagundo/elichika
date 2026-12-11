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


def hook(text, name):
    start = text.index('extern "C" void ' + name + '(')
    pos = text.index('{', start) + 1
    braces = 1
    while braces:
        braces += (text[pos] == '{') - (text[pos] == '}')
        pos += 1
    return text[start:pos]


DOF_CONSTANTS = ('dof_step', 'dof_blur', 'dof_camera_params', 'dof_near', 'dof_far', 'dof_children',
                 'dof_blur_control')


def dof_constants(text):
    lines = [re.search(r'^constexpr [^\n]*?[ *]' + name + r'\[\] = [^\n]+;$', text, re.M)
             for name in DOF_CONSTANTS]
    assert all(lines)
    return '\n'.join(line.group(0) for line in lines)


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


DOF_DIFFUSION_FUNCTIONS = ('within', 'range_valid', 'ranges_ordered', 'position_api', 'depth_children',
                           'depth_controls')
DOF_FUNCTIONS = ('animated', 'blur_valid', 'update_ranges', 'valid', 'record', 'capture_depth')

# The static check exactly as it was before the animated children existed.
LEGACY_DEPTH_CONTROLS = r'''
bool legacy_depth_controls(void *composite) {
    Vector near{}, far{};
    void *near_args[] = {e.string_new(dof_near)}, *far_args[] = {e.string_new(dof_far)};
    if (!near_args[0] || !far_args[0] || !value(api.get_vector, composite, &near, near_args) ||
        !value(api.get_vector, composite, &far, far_args)) return false;
    for (const Vector &range : {near, far}) {
        if (!within(range.x, 0, 100000) || !within(range.y, range.x, 100000) ||
            !within(range.z, 0, 1) || range.w != 0 || (range.z > 0 && range.y - range.x < 0.0001f)) return false;
    }
    return (near.z > 0 || far.z > 0) && (near.z == 0 || far.z == 0 || near.y <= far.x);
}
bool legacy_range(const Vector &range) {
    return !(!within(range.x, 0, 100000) || !within(range.y, range.x, 100000) ||
             !within(range.z, 0, 1) || range.w != 0 || (range.z > 0 && range.y - range.x < 0.0001f));
}
'''

DOF_HARNESS = r'''
#include <cassert>
#include <cmath>
#include <cstdarg>
#include <cstddef>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <initializer_list>
#include <limits>
using std::isfinite;
constexpr int ANDROID_LOG_INFO = 4, ANDROID_LOG_WARN = 5;
DOF_CONSTANTS
struct Vector { float x, y, z, w; };
struct Position { float x, y, z; };
struct Method { int id; };
struct Result { bool ok; void *value; };
struct RenderTargetIdentifier { int id; };
struct Retained {
 uint32_t handle = 0;
 void *value = nullptr;
 void *get() const { return handle ? value : nullptr; }
 bool retain(void *object) { value = object; handle = object != nullptr; return handle != 0; }
 void reset() { handle = 0; value = nullptr; }
};
struct DepthPasses {
 Retained material[4], target[3], output;
 Vector projection{};
 Vector range[3]{};
};
enum Id { LOCAL_POSITION = 1, GET_VECTOR, TRANSFORM_FIND, MAIN_CAMERA, EXECUTE, RT_CREATED, CAMERA_MANAGER,
          CORE_CAMERA, RT_GET, RT_SET, CLEAR };
struct {
 Method local_position{0}, get_vector{GET_VECTOR}, transform_find{TRANSFORM_FIND}, main_camera{MAIN_CAMERA},
        execute_commands{EXECUTE};
 bool position_attempted = false, position_supported = false;
} api;
struct {
 Method rt_created{RT_CREATED}, camera_manager{CAMERA_MANAGER}, core_camera{CORE_CAMERA}, rt_active_get{RT_GET},
        rt_active_set{RT_SET}, command_clear{CLEAR};
} m;
struct { void *string_new(const char *name) { return const_cast<char *>(name); } } e;
struct {
 Retained owner, authored_dof[4], dof_child[3];
 Vector dof_authored[3]{};
 bool dof_rejection_logged = false, attached = false;
 DepthPasses dof;
} session;
struct {
 DepthPasses dof;
 Retained depth_snapshot, depth_copy, depth_commands;
 int32_t width = 0, height = 0;
 uint64_t frames = 0, depth_frames = 0;
} export_passes;

struct Node { Position position; bool readable = true; unsigned reads = 0; };
struct Material { Vector near{}, far{}, blur{}, camera{}; bool has_blur = false, writable = true; unsigned range_writes = 0; };
struct Marker { Node *child[3]; unsigned finds = 0; };
Material authored[4], pool[64];
unsigned pool_used;
int objects[64], director, manager, core, camera_object, depth_texture, previous_target, buffer_object, source_object;
unsigned objects_used;
void *dead[8];
unsigned dead_count, alive_calls, method_calls, infos, warns, executed;
bool bind_position = true, camera_ready = true, depth_ready = true;
char last_log[512];

void kill(void *object) { dead[dead_count++] = object; }
bool alive(void *object) {
 ++alive_calls;
 if (!object) return false;
 for (unsigned index = 0; index < dead_count; ++index) if (dead[index] == object) return false;
 return true;
}
int __android_log_print(int priority, const char *, const char *format, ...) {
 va_list args;
 va_start(args, format);
 vsnprintf(last_log, sizeof(last_log), format, args);
 va_end(args);
 ++(priority == ANDROID_LOG_WARN ? warns : infos);
 return 0;
}
void *klass(const char *space, const char *name) {
 assert(!strcmp(space, "UnityEngine") && !strcmp(name, "Transform"));
 return &objects[63];
}
bool method(Method *out, void *owner, const char *name, bool is_static, const char *result, int count) {
 ++method_calls;
 assert(owner == &objects[63] && !strcmp(name, "get_localPosition") && !is_static &&
        !strcmp(result, "UnityEngine.Vector3") && count == 0);
 out->id = LOCAL_POSITION;
 return bind_position;
}
Result invoke(const Method &method, void *self, void **args = nullptr) {
 if (method.id == RT_GET) { assert(!self); return {true, &previous_target}; }
 assert(method.id == TRANSFORM_FIND);
 auto *marker = static_cast<Marker *>(self);
 ++marker->finds;
 for (size_t index = 0; index < 3; ++index)
  if (!strcmp(static_cast<const char *>(args[0]), dof_children[index])) return {true, marker->child[index]};
 assert(false);
 return {false, nullptr};
}
bool invoke_void(const Method &method, void *self, void **args = nullptr) {
 if (method.id == CLEAR) { assert(self == export_passes.depth_commands.get()); return true; }
 if (method.id == EXECUTE) { assert(!self && args[0] == export_passes.depth_commands.get()); ++executed; return true; }
 assert(method.id == RT_SET && !self && args[0] == &previous_target);
 return true;
}
void *reference(const Method &method, void *self, void ** = nullptr) {
 if (method.id == CAMERA_MANAGER) { assert(self == &director); return &manager; }
 if (method.id == MAIN_CAMERA) { assert(self == &manager); return &core; }
 assert(method.id == CORE_CAMERA && self == &core);
 return &camera_object;
}
bool property(void *material, const char *name) {
 assert(!strcmp(name, dof_blur_control));
 return static_cast<Material *>(material)->has_blur;
}
bool value(const Method &method, void *object, Vector *out, void **args) {
 assert(method.id == GET_VECTOR);
 const auto *material = static_cast<Material *>(object);
 const char *name = static_cast<const char *>(args[0]);
 if (!strcmp(name, dof_near)) *out = material->near;
 else if (!strcmp(name, dof_far)) *out = material->far;
 else { assert(!strcmp(name, dof_blur_control) && material->has_blur); *out = material->blur; }
 return true;
}
bool value(const Method &method, void *object, Position *out) {
 assert(method.id == LOCAL_POSITION && api.position_supported);
 auto *node = static_cast<Node *>(object);
 ++node->reads;
 if (!node->readable) return false;
 *out = node->position;
 return true;
}
bool value(const Method &method, void *object, uint8_t *out) {
 assert(method.id == RT_CREATED);
 *out = alive(object);
 return true;
}
bool set_vector(void *material, const char *name, Vector vector) {
 auto *target = static_cast<Material *>(material);
 if (!target->writable) return false;
 if (!strcmp(name, dof_camera_params)) { target->camera = vector; return true; }
 if (!strcmp(name, dof_step)) return true;
 ++target->range_writes;
 if (!strcmp(name, dof_near)) target->near = vector;
 else if (!strcmp(name, dof_far)) target->far = vector;
 else { assert(!strcmp(name, dof_blur_control) && target->has_blur); target->blur = vector; }
 return true;
}
bool set_texture(void *, const char *, void *) { return true; }
bool clone_materials(Retained (&material)[4], Retained (&source)[4]) {
 for (size_t pass = 0; pass < 4; ++pass) {
  // Unity's Material(Material) copy keeps the authored property values.
  pool[pool_used] = *static_cast<Material *>(source[pass].get());
  pool[pool_used].range_writes = 0;
  if (!material[pass].retain(&pool[pool_used++])) return false;
 }
 return true;
}
bool create_target(Retained &texture, int32_t, int32_t, int32_t, int32_t, int32_t = 1) {
 return texture.retain(&objects[objects_used++]);
}
bool rt_id(void *, RenderTargetIdentifier *target) { target->id = 1; return true; }
bool blit(void *, void *, RenderTargetIdentifier &, void *) { return true; }
bool projection(void *camera, float mode, Vector *values) {
 assert(camera == &camera_object && mode == 2.f);
 if (camera_ready) *values = {.3f, 1000, 0, 2};
 return camera_ready;
}
void *main_depth(int32_t width, int32_t height) {
 assert(width == 64 && height == 32);
 return depth_ready ? &depth_texture : nullptr;
}

DIFFUSION_FUNCTIONS
namespace dof {
DOF_FUNCTIONS
}
LATE_FUNCTION
LEGACY_FUNCTIONS

bool same(const Vector &a, const Vector &b) { return a.x == b.x && a.y == b.y && a.z == b.z && a.w == b.w; }
Material *composite(DepthPasses &passes) { return static_cast<Material *>(passes.material[3].get()); }
void stage(Node *near, Node *far, Node *blur, Vector near_range, Vector far_range, bool has_blur, Vector blur_value = {}) {
 for (auto &child : session.dof_child) child.reset();
 for (auto &range : session.dof_authored) range = {};
 session.dof_rejection_logged = session.attached = false;
 session.dof = {};
 export_passes.dof = {};
 export_passes.frames = 0;
 dead_count = 0;
 authored[3] = {};
 authored[3].near = near_range;
 authored[3].far = far_range;
 authored[3].has_blur = has_blur;
 authored[3].blur = blur_value;
 for (size_t pass = 0; pass < 4; ++pass) session.authored_dof[pass].retain(&authored[pass]);
 Marker marker{{near, far, blur}};
 depth_children(&marker, &authored[3]);
 // Without the Transform binding the lookup stops at the first child found.
 assert(marker.finds == (bind_position ? 3u : 1u));
}
bool attach(DepthPasses &passes) { return dof::record(&buffer_object, &source_object, 64, 32, passes); }
void prepare_export() {
 assert(attach(export_passes.dof));
 export_passes.depth_snapshot.retain(&objects[objects_used++]);
 export_passes.depth_copy.retain(&objects[objects_used++]);
 export_passes.depth_commands.retain(&objects[objects_used++]);
 export_passes.width = 64;
 export_passes.height = 32;
 session.owner.retain(&director);
}

int main() {
 const float nan = std::numeric_limits<float>::quiet_NaN(), inf = std::numeric_limits<float>::infinity();
 const Vector near_range{1, 2, .5f, 0}, far_range{10, 20, .7f, 0}, off{0, 0, 0, 0};
 Node near{{0, 3, .25f}}, far{{6, 9, .5f}}, blur{{.5f, 1, 0}};

 // The static range rule is the one the client has always applied.
 const float coords[] = {nan, -inf, -1, -0.f, 0, .5f, 1, 1.00005f, 1.0001f, 2, 3, 100000, 100001, inf};
 const float rates[] = {nan, -.5f, -0.f, 0, .25f, 1, 1.5f}, ws[] = {0, -0.f, 1, nan};
 for (float x : coords) for (float y : coords) for (float z : rates) for (float w : ws)
  assert(range_valid({x, y, z, w}) == legacy_range({x, y, z, w}));
 Vector ranges[32];
 unsigned count = 0;
 for (float x : {0.f, 1.f, 2.f, 3.f}) for (float y : {0.f, 1.f, 2.f, 3.f}) for (float z : {0.f, .5f})
  if (y >= x) ranges[count++] = {x, y, z, 0};
 for (Vector bad : {Vector{nan, 1, .5f, 0}, Vector{2, 1, .5f, 0}, Vector{1, 1, .5f, 0}, Vector{0, 1, 1.5f, 0},
                    Vector{0, 1, .5f, 1}, Vector{-1, 1, 0, 0}}) ranges[count++] = bad;
 assert(count == 26);

 // 1. No children: the load, the copies and every frame stay exactly as before.
 stage(nullptr, nullptr, nullptr, near_range, far_range, true, {1, 0, 0, 0});
 assert(!dof::animated() && !api.position_attempted && !method_calls && !infos && !warns);
 for (unsigned a = 0; a < count; ++a) for (unsigned b = 0; b < count; ++b) {
  authored[3].near = ranges[a];
  authored[3].far = ranges[b];
  assert(depth_controls(&authored[3]) == legacy_depth_controls(&authored[3]));
 }
 authored[3].near = off;
 authored[3].far = off;
 assert(!depth_controls(&authored[3]) && !legacy_depth_controls(&authored[3]));
 authored[3].near = near_range;
 authored[3].far = far_range;
 assert(depth_controls(&authored[3]) && same(session.dof_authored[0], near_range) && same(session.dof_authored[1], far_range));
 assert(attach(session.dof));
 Material *live = composite(session.dof);
 assert(same(session.dof.range[0], near_range) && same(session.dof.range[1], far_range) && same(live->near, near_range));
 session.attached = true;
 unsigned checks = alive_calls;
 for (int frame = 0; frame < 3; ++frame) {
  assert(dof::update_ranges(session.dof));
  late_update();
 }
 assert(!live->range_writes && alive_calls == checks && same(live->far, far_range) && !warns);
 prepare_export();
 Material *mp4 = composite(export_passes.dof);
 assert(dof::capture_depth(false) && !mp4->range_writes && same(mp4->camera, {.3f, 1000, 0, 2}) && !infos);
 assert(dof::capture_depth(true) && !mp4->range_writes && same(mp4->camera, off) && !infos);
 assert(same(mp4->near, near_range) && same(mp4->far, far_range) && export_passes.depth_frames == 1);

 // 2. Near, Far and Blur present: every frame takes the animated values.
 stage(&near, &far, &blur, off, off, true);
 assert(dof::animated() && method_calls == 1 && api.position_supported && infos == 1);
 assert(strstr(last_log, "near 1 far 1 blur 1"));
 assert(session.dof_child[0].get() == &near && session.dof_child[1].get() == &far && session.dof_child[2].get() == &blur);
 // Animated ranges may start closed; the old rule still rejects that state.
 assert(depth_controls(&authored[3]) && !legacy_depth_controls(&authored[3]));
 for (unsigned a = 0; a < count; ++a) for (unsigned b = 0; b < count; ++b) {
  authored[3].near = ranges[a];
  authored[3].far = ranges[b];
  const bool closed = range_valid(ranges[a]) && range_valid(ranges[b]) && !ranges[a].z && !ranges[b].z;
  assert(depth_controls(&authored[3]) == (legacy_depth_controls(&authored[3]) || closed));
 }
 authored[3].near = authored[3].far = off;
 assert(depth_controls(&authored[3]) && attach(session.dof));
 live = composite(session.dof);
 assert(same(live->near, off) && same(live->far, off) && same(session.dof.range[2], off));
 session.attached = true;
 for (int frame = 0; frame < 120; ++frame) {
  const float focus = 4 + frame * .25f;
  near.position = {0, focus - 1, .7f};
  far.position = {focus + 1, focus + 5, .7f};
  blur.position = {frame < 60 ? 1.f : .5f, static_cast<float>(frame / 30 % 2), 0};
  if (frame % 2) late_update();
  else assert(dof::update_ranges(session.dof));
  assert(same(live->near, {0, focus - 1, .7f, 0}) && same(live->far, {focus + 1, focus + 5, .7f, 0}));
  assert(same(live->blur, {blur.position.x, blur.position.y, 0, 0}));
 }
 unsigned writes = live->range_writes;
 assert(dof::update_ranges(session.dof) && live->range_writes == writes && !warns);
 // The MP4 path reads the same frame's values before its composite runs.
 prepare_export();
 mp4 = composite(export_passes.dof);
 assert(same(mp4->near, off) && same(mp4->far, off));
 near.position = {0, 2, .4f};
 far.position = {3, 8, .6f};
 blur.position = {1, 0, 0};
 assert(dof::capture_depth(false) && same(mp4->camera, {.3f, 1000, 0, 2}));
 assert(same(mp4->near, {0, 2, .4f, 0}) && same(mp4->far, {3, 8, .6f, 0}) && same(mp4->blur, {1, 0, 0, 0}));
 assert(strstr(last_log, "MP4 frame 0 near 0 2 0.400000006 far 3 8 0.600000024 blur 1 0"));
 const unsigned logs = infos;
 export_passes.frames = 1;
 near.position = {0, 1, .3f};
 assert(dof::capture_depth(true) && same(mp4->camera, off) && same(mp4->near, {0, 1, .3f, 0}) && infos == logs);
 export_passes.frames = 60;
 assert(dof::capture_depth(false) && infos == logs + 1 && strstr(last_log, "MP4 frame 60 "));

 // 3. Partial children: each missing child keeps its authored value.
 stage(nullptr, &far, nullptr, near_range, off, true, {1, 0, 0, 0});
 assert(!session.dof_child[0].handle && session.dof_child[1].get() == &far && !session.dof_child[2].handle);
 assert(depth_controls(&authored[3]) && attach(session.dof));
 live = composite(session.dof);
 near.reads = blur.reads = 0;
 far.position = {3, 6, .5f};
 assert(dof::update_ranges(session.dof) && live->range_writes == 1);
 assert(same(live->near, near_range) && same(live->far, {3, 6, .5f, 0}) && same(live->blur, {1, 0, 0, 0}));
 assert(!near.reads && !blur.reads);
 // An animated Far alone may also start closed.
 authored[3].near = off;
 assert(depth_controls(&authored[3]));
 stage(&near, nullptr, nullptr, off, far_range, false);
 assert(session.dof_child[0].get() == &near && !session.dof_child[1].handle && depth_controls(&authored[3]));
 assert(attach(session.dof));
 live = composite(session.dof);
 near.position = {0, 5, .25f};
 assert(dof::update_ranges(session.dof) && same(live->near, {0, 5, .25f, 0}) && same(live->far, far_range));
 // Blur alone animates no range, so a closed first state is still rejected.
 stage(nullptr, nullptr, &blur, off, off, true);
 assert(dof::animated() && !depth_controls(&authored[3]) && !legacy_depth_controls(&authored[3]));
 stage(nullptr, nullptr, &blur, near_range, far_range, true, {1, 0, 0, 0});
 assert(depth_controls(&authored[3]) && attach(session.dof));
 live = composite(session.dof);
 blur.position = {.25f, 1, 0};
 assert(dof::update_ranges(session.dof) && live->range_writes == 1 && same(live->blur, {.25f, 1, 0, 0}));
 assert(same(live->near, near_range) && same(live->far, far_range));
 // A composite without the Blur control never reads the Blur child.
 stage(nullptr, nullptr, &blur, near_range, far_range, false);
 assert(!dof::animated() && depth_controls(&authored[3]) && attach(session.dof));
 const unsigned blur_reads = blur.reads;
 assert(dof::update_ranges(session.dof) && blur.reads == blur_reads && !composite(session.dof)->range_writes);

 // 4. Unusable frame values keep the previous value of that field only.
 stage(&near, &far, &blur, {0, 1, .5f, 0}, {5, 9, .5f, 0}, true);
 assert(depth_controls(&authored[3]) && attach(session.dof));
 live = composite(session.dof);
 session.attached = true;
 near.position = {0, 2, .5f};
 far.position = {4, 8, .5f};
 blur.position = {1, 1, 0};
 assert(dof::update_ranges(session.dof) && !warns);
 const Vector kept_near{0, 2, .5f, 0}, kept_blur{1, 1, 0, 0};
 near.position = {3, 2, .5f};
 far.position = {4, 9, .5f};
 assert(dof::update_ranges(session.dof) && same(live->near, kept_near) && same(live->far, {4, 9, .5f, 0}) && warns == 1);
 for (Position bad : {Position{0, 2, 1.5f}, Position{nan, 2, .5f}, Position{-1, 2, .5f}, Position{0, inf, .5f},
                      Position{1, 1.00005f, .5f}}) {
  near.position = bad;
  assert(dof::update_ranges(session.dof) && same(live->near, kept_near));
 }
 near.position = {2, 2, 0};
 assert(dof::update_ranges(session.dof) && same(live->near, {2, 2, 0, 0}));
 near.position = {0, 5, .5f};
 far.position = {4, 9, .25f};
 assert(dof::update_ranges(session.dof) && same(live->near, {2, 2, 0, 0}) && same(live->far, {4, 9, .5f, 0}));
 for (Position bad : {Position{1, .5f, 0}, Position{1, 1, 2}, Position{nan, 1, 0}}) {
  blur.position = bad;
  assert(dof::update_ranges(session.dof) && same(live->blur, kept_blur));
 }
 const unsigned reads = near.reads;
 kill(&near);
 near.position = {0, 3, .5f};
 far.position = {5, 9, .25f};
 assert(dof::update_ranges(session.dof) && same(live->near, {2, 2, 0, 0}) && same(live->far, {5, 9, .25f, 0}));
 assert(near.reads == reads);
 dead_count = 0;
 near.readable = false;
 assert(dof::update_ranges(session.dof) && same(live->near, {2, 2, 0, 0}) && near.reads == reads + 1);
 near.readable = true;
 assert(dof::update_ranges(session.dof) && same(live->near, {0, 3, .5f, 0}) && warns == 1);
 // A lost private copy fails, so the camera attachment is rebuilt.
 live->writable = false;
 far.position = {6, 9, .25f};
 assert(!dof::update_ranges(session.dof));
 live->writable = true;
 // LateUpdate only refreshes an attached depth pass with a live composite.
 far.position = {7, 9, .25f};
 session.attached = false;
 late_update();
 assert(same(live->far, {5, 9, .25f, 0}));
 session.attached = true;
 kill(live);
 late_update();
 assert(same(live->far, {5, 9, .25f, 0}));
 dead_count = 0;
 late_update();
 assert(same(live->far, {7, 9, .25f, 0}));

 // 5. Without the Transform binding the children are ignored and the old rule holds.
 api.position_attempted = api.position_supported = false;
 bind_position = false;
 const unsigned before = method_calls;
 stage(&near, &far, &blur, off, off, true);
 assert(!dof::animated() && method_calls == before + 1 && warns == 2);
 assert(!depth_controls(&authored[3]) && !legacy_depth_controls(&authored[3]));
 stage(&near, &far, &blur, off, off, true);
 assert(method_calls == before + 1);
 return 0;
}
'''

LATE_HOOK_HARNESS = r'''
#include <cassert>
#include <cstdint>
enum Slot { TIME, LIVE, MUSIC, MEMBER, OVERLAY, WIDTH, HEIGHT, LATE, POST, SLOTS };
struct { uintptr_t entry[SLOTS]{}; } original;
bool same_thread = true, active, advancing;
uint32_t reentry;
uint64_t tick;
void *members;
int order, stock_at, late_at, spring_at;
namespace diffusion { void late_update() { late_at = ++order; } }
void stock(void *, const void *) { stock_at = ++order; }
bool own_thread() { return same_thread; }
bool original_call(Slot slot, void *) { assert(slot == LATE); spring_at = ++order; return true; }
void fail(const char *) { assert(false); }

ACTUAL_FUNCTIONS

int self, other;
void run(void *object) {
 order = stock_at = late_at = spring_at = 0;
 amv_game_member_late_update(object, nullptr);
}
int main() {
 original.entry[LATE] = reinterpret_cast<uintptr_t>(stock);
 // Playback: the stock LateUpdate first, then this frame's animated DoF values.
 members = &other;
 run(&self);
 assert(stock_at == 1 && late_at == 2 && !spring_at);
 // Export keeps its own spring step and never refreshes the realtime pass.
 active = advancing = true;
 tick = 1;
 members = &self;
 run(&self);
 assert(!stock_at && !late_at && spring_at == 1);
 run(&other);
 assert(stock_at == 1 && !late_at && !spring_at);
 active = false;
 same_thread = false;
 run(&self);
 assert(stock_at == 1 && !late_at);
 same_thread = true;
 reentry = 1u << LATE;
 run(&self);
 assert(stock_at == 1 && !late_at);
 return 0;
}
'''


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

    def test_animated_depth_of_field_children(self):
        diffusion = HEADER.read_text()
        dof = HEADER.with_name('android_mv_source_dof.h').read_text()
        self.assertIn('constexpr const char *dof_children[] = {"Near", "Far", "Blur"};', diffusion)
        # GL and JP share the carrier; the only region gate stays at stage discovery.
        self.assertIn('if (region != 1 && region != 2) return CarrierStatus::absent;',
                      function(diffusion, 'prepare_stage'))
        for name in DOF_DIFFUSION_FUNCTIONS + ('late_update',):
            self.assertNotIn('region', function(diffusion, name))
        for name in DOF_FUNCTIONS:
            self.assertNotIn('region', function(dof, name))
        source = (DOF_HARNESS.replace('DOF_CONSTANTS', dof_constants(diffusion))
                  .replace('DIFFUSION_FUNCTIONS', '\n'.join(function(diffusion, name)
                                                            for name in DOF_DIFFUSION_FUNCTIONS))
                  .replace('DOF_FUNCTIONS', '\n'.join(function(dof, name) for name in DOF_FUNCTIONS))
                  .replace('LATE_FUNCTION', function(diffusion, 'late_update'))
                  .replace('LEGACY_FUNCTIONS', LEGACY_DEPTH_CONTROLS))
        self.compile_and_run(source)

    def test_member_late_update_refreshes_dof_only_during_playback(self):
        source_text = HEADER.with_name('android_mv_game_bindings.cpp').read_text()
        late = hook(source_text, 'amv_game_member_late_update')
        self.compile_and_run(LATE_HOOK_HARNESS.replace('ACTUAL_FUNCTIONS', late))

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
