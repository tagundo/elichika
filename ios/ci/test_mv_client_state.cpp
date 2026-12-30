// Runs the split-camera check and the pause guard of SIFASMVExportBindings.mm
// against small stand-ins for the game objects they read.
#include <cassert>
#include <cmath>
#include <cstdarg>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <iostream>
#include <string>
#include "../../ci/sifas_mv_export/android/mv_capture_camera.h"
#define NSLog(...) ((void)0)

namespace {
struct StaticClass { const char *name; uintptr_t raw_type; bool value_type; };
struct Method { const StaticClass *owner; int id; };
struct Result { bool ok; void *value; };
const StaticClass behaviourClass{"Behaviour", 1, false};
struct Texture { bool created = true; };
struct Camera { bool behaviour = true, on = true; Texture *target = nullptr; int clear = 4; };
struct CameraSnapshot { void *camera; bool stage_source; };
struct {
    Method behaviour_enabled{&behaviourClass, 0}, core_camera{nullptr, 1}, camera_target{nullptr, 2}, rt_created{nullptr, 3},
        camera_clear_set{nullptr, 4}, camera_render{nullptr, 5};
} m;
struct { void *entry[8]; } original;
constexpr int WIDTH = 0, HEIGHT = 1;
int32_t windowWidth = 1000, windowHeight = 500, saved_width = 1000, saved_height = 500;
CameraSnapshot render_cameras[8];
size_t render_camera_count, core_camera_count;
void *split_camera_snapshot[4], *split_effect_snapshot, *overlay_camera;
bool active, frame_ready;
uint64_t pending_frame;
double clockNow = 100;
std::string failure;
int renders, clearAtRender;
uint8_t code[32];
intptr_t slide;

template<class T> T load(void *p, size_t off) { T v; std::memcpy(&v, static_cast<uint8_t *>(p) + off, sizeof(v)); return v; }
template<class T> void put(void *p, size_t off, T v) { std::memcpy(static_cast<uint8_t *>(p) + off, &v, sizeof(v)); }
double now() { return clockNow; }
bool static_instance(void *object, const StaticClass *type) {
    if (!object) return false;
    if (type == &behaviourClass) return static_cast<Camera *>(object)->behaviour;
    return true;
}
bool alive(void *object) { return object != nullptr; }
uint8_t isActive(void *camera, const void *) { return static_cast<Camera *>(camera)->on; }
template<class F> F native(uintptr_t) { return reinterpret_cast<F>(isActive); }
Result invoke(const Method &method, void *self, void ** = nullptr) {
    return method.id == 2 ? Result{true, static_cast<Camera *>(self)->target} : Result{false, nullptr};
}
void *reference(const Method &, void *self) { return self; }
template<class T> bool value(const Method &, void *self, T *out) { *out = static_cast<Texture *>(self)->created; return true; }
bool invoke_void(const Method &method, void *self, void **args = nullptr) {
    Camera *camera = static_cast<Camera *>(self);
    if (method.id == 4) camera->clear = *static_cast<int32_t *>(args[0]);
    else { renders++; clearAtRender = camera->clear; }
    return true;
}
struct { uint32_t (*gchandle_new)(void *, int); void *(*gchandle_get_target)(uint32_t); void (*gchandle_free)(uint32_t); } e;
void *handles[4];
uint32_t root(void *object) { handles[1] = object; return 1; }
void release(uint32_t *handle) { if (*handle) handles[*handle] = nullptr; *handle = 0; }
void *mv_scene;
#include "SIFASMVRegion.h"
#include "SIFASMVFrameCameras.hpp"
#include "SIFASMVAppPause.hpp"
void fail(const char *message) { failure = message; active = false; }

Camera stage, split[4], overlay, cutIn;
Texture textures[4], otherTexture;
void start(bool splits) {
    static uint8_t effect[128];
    void *mainCamera = &stage;
    std::memcpy(effect + frameCameras::splitMainOffset, &mainCamera, sizeof(mainCamera));
    split_effect_snapshot = splits ? effect : nullptr;
    render_cameras[0] = {&stage, true}; render_cameras[1] = {&overlay, false}; core_camera_count = 1; render_camera_count = 2;
    stage = overlay = Camera{};
    for (int i = 0; i < 4; i++) {
        split[i] = Camera{}; split[i].target = &textures[i]; textures[i] = Texture{}; split[i].on = false;
        split_camera_snapshot[i] = splits ? &split[i] : nullptr;
        if (splits) render_cameras[render_camera_count++] = {&split[i], true};
    }
    overlay_camera = &overlay; windowWidth = 1000; windowHeight = 500;
    failure.clear(); active = true; frame_ready = false; renders = 0; pending_frame = 7;
    frameCameras::begin();
}

void plainStage() {
    start(false);
    assert(!frameCameras::ready());
    frameCameras::rendered(&overlay);
    assert(!frameCameras::ready());
    frameCameras::rendered(&stage);
    assert(frameCameras::ready());
    frameCameras::expect();
    assert(!frameCameras::ready());
}
void cutInStage() {
    start(false);
    render_cameras[render_camera_count++] = {&cutIn, true}; // A stage camera that is not a core camera.
    assert(!frameCameras::coreOutput());
    frameCameras::rendered(&stage);
    assert(frameCameras::ready() && frameCameras::coreOutput());
    frameCameras::rendered(&cutIn);
    assert(frameCameras::ready() && !frameCameras::coreOutput());
    frameCameras::expect();
    frameCameras::rendered(&cutIn); frameCameras::rendered(&stage);
    assert(frameCameras::ready() && frameCameras::coreOutput());
    frameCameras::expect();
    assert(!frameCameras::ready() && !frameCameras::coreOutput());
}
void splitStage() {
    start(true);
    frameCameras::rendered(&stage);
    assert(frameCameras::ready() && frameCameras::coreOutput()); // No split view is on: the stage is enough.
    split[0].on = split[2].on = true;
    frameCameras::expect();
    frameCameras::rendered(&stage); frameCameras::rendered(&split[0]);
    assert(!frameCameras::ready());
    frameCameras::rendered(&split[2]);
    assert(!frameCameras::ready()); // An earlier pass does not count for this one.
    frameCameras::rendered(&stage); frameCameras::rendered(&split[0]); frameCameras::rendered(&split[2]);
    assert(frameCameras::ready() && frameCameras::splitMask == 5 && frameCameras::mainActive && !frameCameras::coreOutput());
    assert(frameCameras::renderOverlay() && renders == 1 && clearAtRender == 4);
    // A texture replaced after the camera rendered shows an old picture.
    split[2].target = &otherTexture;
    assert(!frameCameras::ready());
}
void fullSplit() {
    start(true);
    stage.on = false;
    for (auto &camera : split) camera.on = true;
    frameCameras::expect();
    for (auto &camera : split) frameCameras::rendered(&camera);
    assert(frameCameras::ready() && frameCameras::splitMask == 15 && !frameCameras::mainActive);
    assert(frameCameras::renderOverlay() && clearAtRender == 3 && overlay.clear == 4);
    textures[1].created = false;
    frameCameras::expect();
    for (auto &camera : split) frameCameras::rendered(&camera);
    assert(!frameCameras::ready());
}
void windowChanges() {
    start(false);
    assert(frameCameras::window(1000, 500));
    frameCameras::rendered(&stage);
    windowWidth = 1200;
    assert(frameCameras::window(1200, 500)); // The pending picture has to be rendered again.
    assert(!frameCameras::ready());
    frameCameras::rendered(&stage);
    assert(frameCameras::ready());
    assert(!frameCameras::window(0, 0));
    frameCameras::rendered(&stage);
    assert(!frameCameras::activeCamerasRendered());
    assert(frameCameras::window(1200, 500));
    frameCameras::rendered(&stage);
    assert(frameCameras::ready() && failure.empty());
}
void silence() {
    start(true);
    split[3].on = true;
    frameCameras::expect();
    clockNow += 3600; // One long pause of the app is not five seconds of silence.
    assert(!frameCameras::ready() && active);
    for (int i = 0; i < 40 && active; i++) { clockNow += .25; frameCameras::ready(); }
    assert(!active && failure == "Not all active MV cameras rendered frame 7 (split mask 0x8, main required 1)");
    start(true);
    split[1].behaviour = false;
    assert(!frameCameras::ready() && failure == "Could not check which MV split cameras are active");
}
void appPauses() {
    static uint8_t scene[128], core[128], manager[128];
    void *corePointer = core, *managerPointer = manager;
    std::memcpy(scene + appPause::coreOffset, &corePointer, sizeof(void *));
    std::memcpy(core + appPause::managerOffset, &managerPointer, sizeof(void *));
    mv_scene = scene;
    auto state = [&](int32_t *next = nullptr) {
        if (next) put<int32_t>(manager, appPause::stateOffset, *next);
        return load<int32_t>(manager, appPause::stateOffset);
    };
    for (int32_t initial : {0, 1, 2, 3, 4}) {
        state(&initial);
        appPause::hold();
        assert(state() == (initial == 1 || initial == 2 ? 3 : initial));
        appPause::restore();
        assert(state() == initial && !handles[1]);
        appPause::restore(); // Nothing is held any more.
        assert(state() == initial);
    }
    int32_t playing = 1, finished = 5;
    state(&playing); appPause::hold(); state(&finished); appPause::restore();
    assert(state() == finished); // The game moved on by itself.
    void *none = nullptr;
    std::memcpy(core + appPause::managerOffset, &none, sizeof(void *));
    appPause::hold(); appPause::restore();
    assert(state() == finished);
}
}

int main() {
    static_assert(sizeof(frameCameras::activeCode) == sizeof(code), "one full code sample");
    std::memcpy(code, frameCameras::activeCode, sizeof(code));
    slide = reinterpret_cast<intptr_t>(code) - static_cast<intptr_t>(frameCameras::activeAddress);
    original.entry[WIDTH] = reinterpret_cast<void *>(+[](const void *) -> int32_t { return windowWidth; });
    original.entry[HEIGHT] = reinterpret_cast<void *>(+[](const void *) -> int32_t { return windowHeight; });
    e.gchandle_get_target = [](uint32_t handle) { return handles[handle]; };
    plainStage(); cutInStage(); splitStage(); fullSplit(); windowChanges(); silence(); appPauses();
    std::cout << "MV client state tests passed\n";
}
