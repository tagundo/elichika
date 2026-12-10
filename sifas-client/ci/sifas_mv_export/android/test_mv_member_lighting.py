"""Exercise performer shader replacement on multiple costumes and rollback."""
from pathlib import Path
import unittest

import test_mv_source_diffusion as harness


HEADER = Path(__file__).with_name("android_mv_member_lighting.h")
FUNCTIONS = ("same_keywords", "restore_state", "texture_id", "clear_slots", "clear", "add", "apply", "light_key",
             "reject", "update")
HARNESS = r"""
#include <cassert>
#include <cstdint>
#include <cstdio>
#include <cstring>
constexpr size_t max_members = 12, max_materials = 512;
constexpr char carrier_path[] = "ElichikaStageRig/ElichikaPerformerLighting";
constexpr char stage_shader_prefix[] = "Elichika/Member/stage_";
enum class Status { pending, absent, ready, rejected };
struct Array { size_t size = 0; const char16_t *items[2]{}; };
struct Retained {
    void *object = nullptr;
    bool handle = false;
    void *get() const { return object; }
    bool retain(void *value) { handle = value != nullptr; object = value; return handle; }
    void reset() { object = nullptr; handle = false; }
};
struct Slot {
    Retained material, original_shader, original_keywords;
    int32_t texture_id = 0, queue = 0;
    bool changed = false;
};
struct Material { void *shader; Array *keywords; int32_t queue; int32_t *texture; };
struct Result { bool ok = false; void *value = nullptr; };
enum Op { Shader, SetShader, Keywords, SetKeywords, Queue, SetQueue, Texture, ID, Transform, Find };
struct {
    Op shader = Shader, set_shader = SetShader, keywords = Keywords, set_keywords = SetKeywords;
    Op queue = Queue, set_queue = SetQueue, texture = Texture, id = ID;
} api;
namespace diffusion {
struct { Op transform = Transform, transform_find = Find; } api;
}
struct {
    Retained owner, stage, shader, models[max_members];
    Slot slots[max_materials];
    size_t count = 0;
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
int region = 1, stock_shader, stage_shader, scene, live, marker, first_id = 2, second_id = 4;
constexpr int ANDROID_LOG_WARN = 1, ANDROID_LOG_INFO = 2;
Array original{2, {u"CHEEK", u"RIM"}}, reordered{2, {u"RIM", u"CHEEK"}}, empty;
Material body{&stock_shader, &original, 2400, &first_id};
Material dress{&stock_shader, &reordered, 2450, &second_id};
Material shadow{&stock_shader, &empty, 1800, nullptr};
void *outfit = &body;
bool has_carrier = false, fail_set = false;
int writes = 0;
double clock_value = 0;
double now() { return clock_value; }
bool alive(void *v) { return v; }
void __android_log_print(int, const char *, const char *, ...) {}
uint32_t length(void *arr, uint32_t cap) {
    const size_t count = arr ? static_cast<Array *>(arr)->size : 0;
    return count <= cap ? static_cast<uint32_t>(count) : UINT32_MAX;
}
void *element(void *arr, uint32_t index) {
    return const_cast<char16_t *>(static_cast<Array *>(arr)->items[index]);
}
Result invoke(Op method, void *self, void **args = nullptr) {
    switch (method) {
        case Shader: return {true, static_cast<Material *>(self)->shader};
        case Keywords: return {true, static_cast<Material *>(self)->keywords};
        case Texture: return {true, static_cast<Material *>(self)->texture};
        case Transform: return {true, self};
        case Find:
            assert(self == &scene && args && !strcmp(static_cast<char *>(args[0]), carrier_path));
            return {true, has_carrier ? &marker : nullptr};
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
        ++writes;
        if (fail_set && args[0] == &stage_shader && self == &dress) return false;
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
bool carrier_shader(void *value) { assert(value == &marker); return session.shader.retain(&stage_shader); }
bool models_for(void *, void *(&models)[max_members]) { models[0] = outfit; return true; }
bool add(void *material, void *shader);
bool collect(void *const (&models)[max_members]) {
    return add(models[0], &stock_shader);
}

ACTUAL_FUNCTIONS

int main() {
    char key[32]{};
    assert(light_key("Elichika/Member/stage_9300401_0000000000000000_tone_balanced", key, sizeof(key)));
    assert(!strcmp(key, "_0000000000000000_tone_balanced"));
    assert(!light_key("Elichika/Member/stage_9300401_", key, sizeof(key)));
    assert(!light_key("Elichika/Member/stage_9300401_0000z00000000000_balanced", key, sizeof(key)));
    assert(same_keywords(&original, &reordered));
    assert(!same_keywords(&original, &empty));
    assert(update(&live, &scene) == Status::absent && writes == 0);
    const int supported = region;
    has_carrier = true;
    for (int unsupported : {0, 3}) {
        region = unsupported;
        assert(update(&live, &scene) == Status::absent && writes == 0);
    }
    region = supported;

    clear();
    has_carrier = true;
    assert(update(&live, &scene) == Status::ready && writes == 1);
    assert(body.shader == &stage_shader && body.queue == 2400 && body.keywords == &original && body.texture == &first_id);
    assert(shadow.shader == &stock_shader && dress.shader == &stock_shader);
    clock_value = 1;
    assert(update(&live, &scene) == Status::ready && writes == 1);

    outfit = &dress;
    clock_value = 2;
    assert(update(&live, &scene) == Status::ready && writes == 3);
    assert(body.shader == &stock_shader && body.queue == 2400 && body.keywords == &original);
    assert(dress.shader == &stage_shader && dress.queue == 2450 && dress.keywords == &reordered && dress.texture == &second_id);
    assert(update(&live, &scene, true) == Status::ready && dress.shader == &stage_shader && writes == 5);
    assert(update(&live, nullptr) == Status::pending && dress.shader == &stock_shader && writes == 6);

    fail_set = true;
    assert(update(&live, &scene) == Status::rejected && dress.shader == &stock_shader && writes == 7);
    assert(!session.count && !session.models[0].handle && dress.queue == 2450 && dress.keywords == &reordered);
}
"""


class MemberLightingTest(unittest.TestCase):
    def test_stage_shader_follows_loaded_costume_and_restores_game_material(self):
        source = HEADER.read_text()
        methods = "\n".join(harness.function(source, name) for name in FUNCTIONS)
        prefix = "#include <string>\n"
        # GL is region 1 and JP is region 2; both clients bind the same named game APIs.
        for region in (1, 2):
            with self.subTest(region=region):
                program = HARNESS.replace("int region = 1,", f"int region = {region},", 1)
                self.assertIn(f"int region = {region},", program)
                harness.SourceDiffusionTest().compile_and_run(prefix + program.replace("ACTUAL_FUNCTIONS", methods))


if __name__ == "__main__":
    unittest.main()
