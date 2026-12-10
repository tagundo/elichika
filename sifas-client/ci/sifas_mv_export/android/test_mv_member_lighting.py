"""Exercise performer shader replacement, per-member skipping and rollback."""
from pathlib import Path
import re
import unittest

import test_mv_source_diffusion as harness


HEADER = Path(__file__).with_name("android_mv_member_lighting.h")
FUNCTIONS = ("light_key", "same_keywords", "restore_state", "texture_id", "restore", "clear_slots", "skip",
             "clear", "add", "apply", "attached_prop", "collect", "reject", "update")
HARNESS = r"""
#include <cassert>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <string>
#include <vector>
constexpr size_t max_members = 12, max_materials = MAX_MATERIALS;
constexpr char carrier_path[] = "ElichikaStageRig/ElichikaPerformerLighting";
constexpr char stage_shader_prefix[] = "Elichika/Member/stage_";
enum class Status { pending, absent, ready, rejected };
enum class Added { ok, full, failed };
void *refuse_retain = nullptr; // A GC handle that cannot be allocated.
void *refuse_retain_once = nullptr; // The same, for one attempt only.
struct Retained {
    void *object = nullptr;
    bool handle = false;
    void *get() const { return object; }
    bool retain(void *value) {
        if (value && value == refuse_retain) return false;
        if (value && value == refuse_retain_once) {
            refuse_retain_once = nullptr;
            return false;
        }
        handle = value != nullptr;
        object = value;
        return handle;
    }
    void reset() { object = nullptr; handle = false; }
};
struct ScopedRef : Retained {};
struct Slot {
    Retained material, original_shader, original_keywords;
    int32_t texture_id = 0, queue = 0;
    bool changed = false;
    uint16_t members = 0;
};
enum Kind { KScene, KMarker, KShader, KMaterial, KRenderer, KTransform, KModel };
struct Object { Kind kind; };
struct Array { size_t size; const void *items[72]; };
struct Shader : Object { const char *name; };
struct Material : Object { const char *label; void *shader; Array *keywords; int32_t queue; int32_t *texture; };
struct Transform : Object { const char *name; Transform *parent; };
struct Renderer : Object { Transform *transform; Array *materials; };
struct Model : Object { Transform *transform; Array *renderers; };
struct Result { bool ok = false; void *value = nullptr; };
enum Op { GetShader, SetShader, Keywords, SetKeywords, Queue, SetQueue, Texture, ID, TransformOf, Find,
          ModelTransform, Parent, Shared };
struct {
    Op shader = GetShader, set_shader = SetShader, keywords = Keywords, set_keywords = SetKeywords;
    Op queue = Queue, set_queue = SetQueue, texture = Texture, id = ID;
    Op model_transform = ModelTransform, parent = Parent, shared = Shared;
    void *renderer_type = nullptr;
} api;
namespace diffusion {
struct { Op transform = TransformOf, transform_find = Find; } api;
}
struct {
    Retained owner, stage, shader, models[max_members];
    Slot slots[max_materials];
    size_t count = 0;
    uint16_t skipped = 0;
    double refresh_after = 0;
    Status status = Status::pending;
    char light_key[32]{};
} session;
struct {
    void *string_new(const char *s) { return const_cast<char *>(s); }
    const uint16_t *string_chars(void *value) { return static_cast<const uint16_t *>(value); }
    int32_t string_length(void *value) {
        const char16_t *s = static_cast<const char16_t *>(value);
        return static_cast<int32_t>(std::char_traits<char16_t>::length(s));
    }
} e;
constexpr int ANDROID_LOG_WARN = 1, ANDROID_LOG_INFO = 2;
int region = 1;
Object scene{KScene}, marker{KMarker}, live{KScene};
Shader stock{{KShader}, "AS/Member"};
Shader stage_shader{{KShader}, "Elichika/Member/stage_9300401_0123456789abcdef_tone_balanced"};
Shader same_light{{KShader}, "Elichika/Member/s9300401_0001_0123456789abcdef_tone_balanced"};
Shader other_song{{KShader}, "Elichika/Member/s9300001_0001_fedcba9876543210_tone_balanced"};
Shader edited{{KShader}, "Custom/ToolEditedToon"};
Array original{2, {u"CHEEK", u"RIM"}}, empty{0, {}};
bool has_carrier = true, carrier_ok = true, cast_ok = true;
Material *fail_on = nullptr, *fail_restore = nullptr, *keywords_null_once = nullptr;
Model *cast[max_members]{};
std::vector<std::string> writes, logs;
double clock_value = 0;

double now() { return clock_value; }
bool alive(void *v) { return v; }
void __android_log_print(int priority, const char *, const char *format, ...) {
    char line[256];
    va_list args;
    va_start(args, format);
    vsnprintf(line, sizeof(line), format, args);
    va_end(args);
    logs.push_back(std::string(priority == ANDROID_LOG_WARN ? "W " : "I ") + line);
}
uint32_t length(void *arr, uint32_t cap) {
    const size_t count = arr ? static_cast<Array *>(arr)->size : 0;
    return count <= cap ? static_cast<uint32_t>(count) : UINT32_MAX;
}
void *element(void *arr, uint32_t index) { return const_cast<void *>(static_cast<Array *>(arr)->items[index]); }
Result invoke(Op method, void *self, void **args = nullptr) {
    switch (method) {
        case GetShader: return {true, static_cast<Material *>(self)->shader};
        case Keywords:
            if (self == keywords_null_once) {
                keywords_null_once = nullptr;
                return {true, nullptr};
            }
            return {true, static_cast<Material *>(self)->keywords};
        case Texture: return {true, static_cast<Material *>(self)->texture};
        case TransformOf:
            if (static_cast<Object *>(self)->kind == KRenderer) return {true, static_cast<Renderer *>(self)->transform};
            return {true, self};
        case Find:
            assert(self == &scene && args && !strcmp(static_cast<char *>(args[0]), carrier_path));
            return {true, has_carrier ? &marker : nullptr};
        case ModelTransform: return {true, static_cast<Model *>(self)->transform};
        case Parent: return {true, static_cast<Transform *>(self)->parent};
        case Shared: return {true, static_cast<Renderer *>(self)->materials};
        default: assert(false); return {};
    }
}
void *reference(Op method, void *self) { return invoke(method, self).value; }
bool value(Op method, void *self, int32_t *out) {
    assert(method == Queue || method == ID);
    *out = method == Queue ? static_cast<Material *>(self)->queue : *static_cast<int32_t *>(self);
    return true;
}
bool invoke_void(Op method, void *self, void **args) {
    auto &material = *static_cast<Material *>(self);
    if (method == SetShader) {
        const bool to_stage = args[0] == &stage_shader;
        writes.push_back(std::string(to_stage ? "stage " : "stock ") + material.label);
        if (&material == (to_stage ? fail_on : fail_restore)) return false;
        material.shader = args[0];
        material.queue = 4000;
        material.keywords = &empty;
        return true;
    }
    if (method == SetQueue) material.queue = *static_cast<int32_t *>(args[0]);
    else if (method == SetKeywords) material.keywords = static_cast<Array *>(args[0]);
    else assert(false);
    return true;
}
bool name_of(void *object, char *name, size_t capacity) {
    auto *o = static_cast<Object *>(object);
    const char *text = o->kind == KShader ? static_cast<Shader *>(object)->name
                     : o->kind == KTransform ? static_cast<Transform *>(object)->name : nullptr;
    return text && snprintf(name, capacity, "%s", text) < static_cast<int>(capacity);
}
void *components(void *object, void *) { return static_cast<Model *>(object)->renderers; }
bool carrier_shader(void *value) {
    assert(value == &marker);
    snprintf(session.light_key, sizeof(session.light_key), "%s", "_0123456789abcdef_tone_balanced");
    return carrier_ok && session.shader.retain(&stage_shader);
}
bool models_for(void *, void *(&models)[max_members]) {
    for (size_t i = 0; i < max_members; ++i) models[i] = cast[i];
    return cast_ok;
}

int32_t texture_ids[64];
Material *material(const char *label, Shader *shader = &stock, int32_t queue = 2450) {
    static size_t next = 0;
    texture_ids[next] = static_cast<int32_t>(next + 100);
    return new Material{{KMaterial}, label, shader, &original, queue, &texture_ids[next++]};
}
Array *list(std::vector<Material *> items) {
    auto *result = new Array{0, {}};
    for (Material *item : items) result->items[result->size++] = item;
    return result;
}
// Body renderers sit under the model root; prop renderers under ElichikaHandProp.
Model *model(std::vector<std::vector<Material *>> body, std::vector<std::vector<Material *>> props = {}) {
    auto *root = new Transform{{KTransform}, "Model", nullptr};
    auto *hand = new Transform{{KTransform}, "ElichikaHandProp", root};
    auto *renderers = new Array{0, {}};
    for (auto &items : body)
        renderers->items[renderers->size++] = new Renderer{{KRenderer}, new Transform{{KTransform}, "Body", root}, list(items)};
    for (auto &items : props)
        renderers->items[renderers->size++] = new Renderer{{KRenderer}, new Transform{{KTransform}, "Prop", hand}, list(items)};
    return new Model{{KModel}, root, renderers};
}
void clear();
bool lit(const Material *m) { return m->shader == &stage_shader && m->queue == 2450 && m->keywords == &original; }
bool untouched(const Material *m) { return m->shader != &stage_shader && m->queue == 2450 && m->keywords == &original; }
std::vector<std::string> warnings() {
    std::vector<std::string> result;
    for (auto &line : logs) if (line[0] == 'W') result.push_back(line);
    return result;
}
void reset_cast() {
    clear();
    for (auto &member : cast) member = nullptr;
    writes.clear();
    logs.clear();
    fail_on = fail_restore = keywords_null_once = nullptr;
    refuse_retain = refuse_retain_once = nullptr;
    clock_value += 10;
}

ACTUAL_FUNCTIONS

int main() {
#if MAX_MATERIALS == 512
    char key[32]{};
    assert(light_key("Elichika/Member/stage_9300401_0000000000000000_tone_balanced", key, sizeof(key)));
    assert(!strcmp(key, "_0000000000000000_tone_balanced"));
    assert(!light_key("Elichika/Member/stage_9300401_", key, sizeof(key)));
    assert(!light_key("Elichika/Member/stage_9300401_0000z00000000000_balanced", key, sizeof(key)));
    Array reordered{2, {u"RIM", u"CHEEK"}};
    assert(same_keywords(&original, &reordered));
    assert(!same_keywords(&original, &empty));

    // No carrier: nothing is touched.
    Material *a0 = material("a0"), *a1 = material("a1"), *shared = material("shared");
    cast[0] = model({{a0, a1}, {shared}});
    has_carrier = false;
    assert(update(&live, &scene) == Status::absent && writes.empty());

    // All members lightable: same materials, same order and the same single
    // log line as the all-or-nothing binder. A shared material is lit once, a
    // pre-lit costume of this light counts as lit, the hand prop stays stock.
    reset_cast();
    has_carrier = true;
    Material *b0 = material("b0"), *prop = material("prop"), *c0 = material("c0", &same_light);
    cast[0] = model({{a0, a1}, {shared}});
    cast[1] = model({{b0, shared}}, {{prop}});
    cast[2] = model({{c0}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage a1", "stage shared", "stage b0"}));
    assert((logs == std::vector<std::string>{"I Original MV stage performer lighting bound to 4 materials"}));
    assert(lit(a0) && lit(a1) && lit(shared) && lit(b0) && untouched(prop) && c0->shader == &same_light);
    clock_value += 1;
    writes.clear();
    assert(update(&live, &scene) == Status::ready && writes.empty());

    // Mixed deck: a song-scoped clone of another song and a tool-edited costume
    // keep their own shaders; everyone else is lit. One warning per member.
    reset_cast();
    Material *d0 = material("d0", &other_song), *e0 = material("e0", &edited), *e1 = material("e1", &edited);
    cast[0] = model({{a0}});
    cast[1] = model({{d0}});
    cast[2] = model({{b0}});
    cast[4] = model({{e0, e1}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage b0"}));
    assert(lit(a0) && lit(b0) && d0->shader == &other_song && e0->shader == &edited && e1->shader == &edited);
    assert((logs == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: no material uses AS/Member or this stage's light",
        "W Original MV stage performer lighting skipped member 4: no material uses AS/Member or this stage's light",
        "I Original MV stage performer lighting bound to 2 materials"}));
    // Same cast: no new scan, no new warning, nothing rewritten.
    clock_value += 1;
    logs.clear();
    writes.clear();
    assert(update(&live, &scene) == Status::ready && writes.empty() && logs.empty());
    // The skipped member changes costume: everyone is collected again.
    Material *d1 = material("d1");
    cast[1] = model({{d1}});
    clock_value += 1;
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stock b0", "stock a0", "stage a0", "stage d1", "stage b0"}));
    assert(warnings().size() == 1 && lit(d1) && lit(a0) && lit(b0) && e0->shader == &edited);
    assert(logs.back() == "I Original MV stage performer lighting bound to 3 materials");

    // A failure part-way through one member restores that member only.
    reset_cast();
    Material *f0 = material("f0"), *f1 = material("f1"), *f2 = material("f2");
    cast[0] = model({{a0}});
    cast[1] = model({{f0, f1, f2}});
    cast[2] = model({{b0}});
    fail_on = f1;
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage f0", "stage f1", "stock f0", "stage b0"}));
    assert(lit(a0) && lit(b0) && untouched(f0) && untouched(f1) && untouched(f2) && f0->shader == &stock);
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: the stage shader could not be applied to one of its materials"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 2 materials");

    // A material shared with a skipped member takes the other member along,
    // already-lit materials included, so nobody is half-lit.
    reset_cast();
    cast[0] = model({{a0, shared}});
    cast[1] = model({{shared, f1}});
    cast[2] = model({{b0}});
    fail_on = f1;
    assert(update(&live, &scene) == Status::ready);
    assert(untouched(a0) && untouched(shared) && untouched(f1) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: the stage shader could not be applied to one of its materials",
        "W Original MV stage performer lighting skipped member 0: it shares a material with a skipped member"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 1 materials");

    // A hand prop that draws a body material: only the two members involved.
    reset_cast();
    cast[0] = model({{a0}}, {{shared}});
    cast[1] = model({{b0}});
    cast[2] = model({{shared}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(a0) && untouched(shared) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: a hand prop shares a material with a performer body",
        "W Original MV stage performer lighting skipped member 2: a hand prop shares a material with a performer body"}));

    // A material that cannot be recorded skips its member only.
    reset_cast();
    Material *k0 = material("k0"), *k1 = material("k1");
    k0->keywords = nullptr;
    cast[0] = model({{a0}});
    cast[1] = model({{k0, k1}});
    cast[2] = model({{b0}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage b0"}));
    assert(lit(a0) && lit(b0) && k0->shader == &stock && k0->queue == 2450 && untouched(k1));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: one of its materials could not be recorded"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 2 materials");

    // A material whose keywords cannot be read once, or whose handle cannot
    // be allocated once, still marks the member that draws it, so a member
    // scanned later that draws it too stays unlit with it.
    reset_cast();
    Material *x0 = material("x0"), *x1 = material("x1");
    cast[0] = model({{x0, x1}});
    cast[1] = model({{x0}});
    cast[2] = model({{b0}});
    keywords_null_once = x0;
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(x0) && untouched(x1) && lit(b0));
    assert(session.count == 3 && session.slots[0].members == 3); // member 1 joined the slot of x0
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: one of its materials could not be recorded",
        "W Original MV stage performer lighting skipped member 1: it shares a material with a skipped member"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 1 materials");
    reset_cast();
    cast[0] = model({{x0, x1}});
    cast[1] = model({{x0}});
    cast[2] = model({{b0}});
    refuse_retain_once = x0;
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(x0) && untouched(x1) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: one of its materials could not be recorded",
        "W Original MV stage performer lighting skipped member 1: it shares a material with a skipped member"}));

    // A renderer that cannot be checked (more than 64 materials, or not under
    // the model) is not lit, but its materials are still noted: a member that
    // draws one of them stays unlit as well, and everyone else is lit.
    reset_cast();
    Material *h0 = material("h0"), *h1 = material("h1");
    cast[0] = model({{a1}, {h0}});
    static_cast<Renderer *>(element(cast[0]->renderers, 1))->materials->size = 65;
    cast[1] = model({{b0}});
    cast[2] = model({{h0}});
    cast[3] = model({{h1}});
    static_cast<Renderer *>(element(cast[3]->renderers, 0))->transform->parent = nullptr;
    cast[4] = model({{a0, h1}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(a1) && untouched(h0) && untouched(h1) && untouched(a0) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: a renderer has more materials than can be checked",
        "W Original MV stage performer lighting skipped member 3: a renderer's place in the model could not be read",
        "W Original MV stage performer lighting skipped member 2: it shares a material with a skipped member",
        "W Original MV stage performer lighting skipped member 4: it shares a material with a skipped member"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 1 materials");

    // Materials that cannot be read at all could be shared with anyone, so
    // nobody is lit for this cast. A new cast is collected again.
    reset_cast();
    Material *h2 = material("h2");
    cast[0] = model({{a1}, {h2}});
    static_cast<Renderer *>(element(cast[0]->renderers, 0))->materials = nullptr;
    cast[1] = model({{b0}});
    cast[11] = new Model{{KModel}, new Transform{{KTransform}, "Model", nullptr}, nullptr};
    assert(update(&live, &scene) == Status::ready && writes.empty());
    assert(untouched(a1) && untouched(h2) && untouched(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: a renderer's materials could not be read",
        "W Original MV stage performer lighting skipped member 11: its renderers could not be read",
        "W Original MV stage performer lighting skipped member 1: another member's materials could not all be read"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 0 materials");
    cast[0] = model({{a1}, {h2}});
    cast[11] = nullptr;
    clock_value += 1;
    assert(update(&live, &scene) == Status::ready && lit(a1) && lit(h2) && lit(b0));

    // The game's shader cannot be put back on a skipped member's material:
    // it is counted as lit, warned about, and put back at the next refresh.
    reset_cast();
    cast[0] = model({{a0}});
    cast[1] = model({{f0, f1}});
    fail_on = f1;
    fail_restore = f0;
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage f0", "stage f1", "stock f0"}));
    assert(lit(a0) && f0->shader == &stage_shader && untouched(f1));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: the stage shader could not be applied to one of its materials",
        "W Could not restore all original MV performer shaders"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 2 materials");
    fail_restore = nullptr;
    clock_value += 1;
    writes.clear();
    logs.clear();
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stock f0"}) && logs.empty());
    assert(lit(a0) && untouched(f0) && untouched(f1));
    clock_value += 1;
    writes.clear();
    assert(update(&live, &scene) == Status::ready && writes.empty());

    // A hand prop that draws a skipped member's body material: that material
    // is not lit anyway, so the prop holder is still lit.
    reset_cast();
    Material *z0 = material("z0");
    z0->keywords = nullptr;
    cast[0] = model({{x0, z0}});
    cast[1] = model({{b0}}, {{x0}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(x0) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: one of its materials could not be recorded"}));

    // The cast cannot be retained: nothing is changed, nothing is collected
    // (so no member warning), and the next refresh tries again instead of
    // latching.
    reset_cast();
    cast[0] = model({{a0}});
    cast[1] = model({{b0}});
    cast[2] = model({{d0}});
    refuse_retain = cast[1];
    assert(update(&live, &scene) == Status::pending && writes.empty() && !session.count);
    assert(untouched(a0) && untouched(b0));
    assert((logs == std::vector<std::string>{"W Original MV stage performer lighting could not retain the cast"}));
    refuse_retain = nullptr;
    clock_value += 1;
    assert(update(&live, &scene) == Status::ready && lit(a0) && lit(b0));
    assert(logs.back() == "I Original MV stage performer lighting bound to 2 materials");

    // Every member skipped: still bound, nothing changed, not latched.
    reset_cast();
    cast[0] = model({{d0}});
    assert(update(&live, &scene) == Status::ready && writes.empty());
    assert(logs.back() == "I Original MV stage performer lighting bound to 0 materials");
    cast[0] = model({{a0}});
    clock_value += 1;
    assert(update(&live, &scene) == Status::ready && lit(a0));

    // Stage-level failures still latch, exactly as before.
    reset_cast();
    session.owner.reset();
    carrier_ok = false;
    cast[0] = model({{a0}});
    assert(update(&live, &scene) == Status::rejected && writes.empty());
    assert((logs == std::vector<std::string>{"W Original MV stage performer lighting could not bind"}));
    carrier_ok = true;
    cast[0] = model({{b0}});
    clock_value += 1;
    assert(update(&live, &scene) == Status::rejected && writes.empty());

    // Losing the stage restores everything that was lit.
    reset_cast();
    cast[0] = model({{a0, a1}});
    assert(update(&live, &scene, true) == Status::ready && lit(a0) && lit(a1));
    assert(update(&live, nullptr) == Status::pending && untouched(a0) && untouched(a1) && !session.count);
#else
    // Four slots: the member that would overflow is skipped, earlier members
    // stay lit, a later member that needs no new slot is still lit, and a
    // later member that needs a new slot is skipped as well.
    Material *a0 = material("a0"), *a1 = material("a1"), *b0 = material("b0");
    Material *g0 = material("g0"), *g1 = material("g1"), *g2 = material("g2");
    cast[0] = model({{a0, a1}});
    cast[1] = model({{g0, g1, g2}});
    cast[2] = model({{a0}});
    cast[3] = model({{b0}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage a0", "stage a1"}));
    assert(lit(a0) && lit(a1) && untouched(g0) && untouched(g1) && untouched(g2) && untouched(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 1: the performer material limit is reached",
        "W Original MV stage performer lighting skipped member 3: the performer material limit is reached"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 2 materials");

    // An earlier member that shares a material with the member that overflows
    // is skipped with it, or that member would be half-lit.
    reset_cast();
    cast[0] = model({{a0, a1}});
    cast[1] = model({{b0}});
    cast[2] = model({{a1, g0, g1, g2}});
    assert(update(&live, &scene) == Status::ready);
    assert((writes == std::vector<std::string>{"stage b0"}));
    assert(untouched(a0) && untouched(a1) && untouched(g0) && lit(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 2: the performer material limit is reached",
        "W Original MV stage performer lighting skipped member 0: it shares a material with a skipped member"}));

    // More hand-prop materials than can be noted: one of them could be a body
    // material of anyone, so nobody is lit for this cast.
    reset_cast();
    Material *p0 = material("p0"), *p1 = material("p1"), *p2 = material("p2"), *p3 = material("p3");
    Material *p4 = material("p4");
    cast[0] = model({{a0}}, {{p0, p1, p2}, {p3, p4}});
    cast[1] = model({{p4}});
    cast[2] = model({{b0}});
    assert(update(&live, &scene) == Status::ready && writes.empty());
    assert(untouched(a0) && untouched(p4) && untouched(b0));
    assert((warnings() == std::vector<std::string>{
        "W Original MV stage performer lighting skipped member 0: it has more hand-prop materials than can be checked",
        "W Original MV stage performer lighting skipped member 1: another member's materials could not all be read",
        "W Original MV stage performer lighting skipped member 2: another member's materials could not all be read"}));
    assert(logs.back() == "I Original MV stage performer lighting bound to 0 materials");
#endif
}
"""


class MemberLightingTest(unittest.TestCase):
    def run_harness(self, max_materials):
        source = HEADER.read_text()
        methods = "\n".join(harness.function(source, name) for name in FUNCTIONS)
        prefix = f"#define MAX_MATERIALS {max_materials}\n"
        harness.SourceDiffusionTest().compile_and_run(prefix + HARNESS.replace("ACTUAL_FUNCTIONS", methods))

    def test_members_are_lit_or_left_untouched_one_by_one(self):
        self.run_harness(512)

    def test_full_tables_skip_members_without_half_lighting(self):
        self.run_harness(4)

    def test_harness_structs_match_the_header(self):
        source = HEADER.read_text()
        for field in ("uint16_t members = 0;", "uint16_t skipped = 0;", "enum class Added { ok, full, failed };",
                      "constexpr size_t max_members = 12;", "constexpr size_t max_materials = 512;"):
            self.assertIn(field, source)
        self.assertEqual(len(re.findall(r"return reject\(\);", source)), 3)


if __name__ == "__main__":
    unittest.main()
