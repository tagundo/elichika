#include "SIFASMVEditorShots.hpp"
namespace lens {
#include "SIFASMVEditorFovPins.hpp"
EditorShots edits;
struct Matrix { float m[16]; };
struct Preview {
    uint32_t cameraRoot{}, workRoot{};
    Matrix matrix{};
    float degrees{};
} preview;

bool supported() {
    static const bool ok = [] {
        for (auto pin : {main,work,correct,enabled,ortho,physical,readFov,writeFov,mode,readMatrix,writeMatrix,reset})
            if (!preimageMatches(pin)) return false;
        return true;
    }();
    return ok;
}
template<class T> T get(Entry entry, void *object) {
    return native<T (*)(void *, const void *)>(entry.address)(object, nullptr);
}
void matrixCall(Entry entry, void *camera, Matrix &matrix) {
    native<void (*)(void *, Matrix *, const void *)>(entry.address)(camera, &matrix, nullptr);
}
bool owns(void *camera) {
    if (!preview.cameraRoot || e.gchandle_get_target(preview.cameraRoot) != camera ||
        get<int32_t>(mode, camera) != kExplicit) return false;
    Matrix current{};
    matrixCall(readMatrix, camera, current);
    return !std::memcmp(&current, &preview.matrix, sizeof(current));
}
void restore() {
    if (!preview.cameraRoot) return;
    void *camera = e.gchandle_get_target(preview.cameraRoot);
    void *owner = e.gchandle_get_target(preview.workRoot);
    if (alive(camera) && owns(camera)) {
        get<void>(reset, camera);
        // Recompute from today's animated clipFov, never a snapshot from a previous cut.
        if (alive(owner) && load<void *>(owner, component) == camera &&
            !get<bool>(ortho, camera) && !get<bool>(physical, camera))
            get<void>(correct, owner);
    }
    release(&preview.cameraRoot);
    release(&preview.workRoot);
}
void clear() { restore(); edits = {}; }

bool cameraForShot(void *&camera, void *&owner) {
    void *manager = reference(m.camera_manager, director);
    if (!manager) return false;
    void *list = load<void *>(manager, f.camera_list.offset);
    const auto count = length(list, 128);
    if (!count || count > 128) return false;
    void *core = get<void *>(main, manager);
    if (!core || core != element(list, 0)) return false;
    camera = reference(m.core_camera, core);
    owner = get<void *>(work, core);
    return alive(camera) && alive(owner) && load<void *>(owner, component) == camera &&
        get<bool>(enabled, camera) && !get<bool>(ortho, camera) && !get<bool>(physical, camera) &&
        (get<int32_t>(mode, camera) == kImplicit || owns(camera));
}

bool apply(double seconds) {
    const float degrees = edits.at(seconds);
    if (!degrees) { restore(); return true; }
    void *camera = nullptr, *owner = nullptr;
    if (!cameraForShot(camera, owner)) { restore(); return false; }
    if (owns(camera) && preview.degrees == degrees && e.gchandle_get_target(preview.workRoot) == owner)
        return true;
    restore();
    Preview next{};
    next.cameraRoot = root(camera);
    next.workRoot = root(owner);
    if (!next.cameraRoot || !next.workRoot) {
        release(&next.cameraRoot); release(&next.workRoot); return false;
    }
    // CameraWork.LateUpdate can run after MemberLateUpdate. Have Unity derive the
    // projection (including aspect and clip planes), then keep that exact lens
    // through rendering. Never overwrite another component's explicit matrix.
    native<void (*)(void *, float, const void *)>(writeFov.address)(camera, degrees, nullptr);
    matrixCall(readMatrix, camera, next.matrix);
    if (!(fabsf(get<float>(readFov, camera) - degrees) < 0.001f &&
          next.matrix.m[0] > 0 && next.matrix.m[5] > 0 && next.matrix.m[15] == 0)) {
        get<void>(correct, owner);
        release(&next.cameraRoot); release(&next.workRoot); return false;
    }
    next.degrees = degrees;
    matrixCall(writeMatrix, camera, next.matrix);
    preview = next;
    if (owns(camera)) return true;
    if (get<int32_t>(mode, camera) == kExplicit) get<void>(reset, camera);
    get<void>(correct, owner);
    release(&preview.cameraRoot); release(&preview.workRoot);
    return false;
}

void tick() {
    if (!edits.count || !queueOnUnityThread()) return;
    if (!session || opening || active || visibility != SIFASMVEditorVisible ||
        queueNavigation.phase != QueueNavigationPhase::Idle || !queueReadyForBindings() ||
        sessionDirector != queueDirectorIdentity() || sessionState != queueLiveStateId()) {
        restore(); return;
    }
    void *player = reference(m.timeline, director);
    void *machine = reference(m.music_machine, director);
    double seconds;
    if (!alive(player) || !alive(machine) || load<uint8_t>(machine,f.loading.offset) ||
        load<uint8_t>(machine,f.finished.offset) || !value(m.time_get,player,&seconds) || !isfinite(seconds))
        restore();
    else apply(seconds);
}

bool replace(id items, const Loaded &loaded) {
    if (![items isKindOfClass:NSArray.class] || [items count] > 8) return false;
    EditorShots next;
    for (NSDictionary *item in items) {
        if (![item isKindOfClass:NSDictionary.class]) return false;
        for (NSString *key in @[@"kind",@"track",@"sourceStartSeconds",@"sourceDurationSeconds",
                                @"startSeconds",@"durationSeconds",@"value"]) {
            id n = item[key];
            if (![n isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)n) == CFBooleanGetTypeID() ||
                !isfinite([n doubleValue])) return false;
        }
        if ([item[@"kind"] doubleValue] != 1 || [item[@"track"] doubleValue] != 1 ||
            [item[@"startSeconds"] doubleValue] != 0 || [item[@"durationSeconds"] doubleValue] != 0 ||
            !next.add([item[@"sourceStartSeconds"] doubleValue], [item[@"sourceDurationSeconds"] doubleValue],
                      [item[@"value"] doubleValue], loaded.duration)) return false;
    }
    edits = next;
    if (apply(loaded.time)) return true;
    clear();
    return false;
}
} // namespace lens
