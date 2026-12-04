// Shared PlayCover / integrated host controller. Included after the existing
// queue bindings so the same exact executable and Unity-thread checks apply.
namespace editorPlayback {
struct Entry {
    uintptr_t address;
    const char *preimage;
};
struct Profile {
    Entry synchronizer, seek, pause, resume;
    StaticClass core, manager, sync;
};
#if defined(SIFAS_MV_JP)
const Profile profile{
    {0x10151e4d4, "003840f9c0035fd6"},
    {0x10154d1ec, "ff0301d1f65701a9f44f02a9fd7b03a9fdc30091f40301aaf30300aa950e02d0"},
    {0x10154594c, "ffc300d1f44f01a9fd7b02a9fd830091f30300aae11f0079d40e02d0882e7339"},
    {0x101545ab8, "f44fbea9fd7b01a9fd430091081040b91f09007161010054"},
    {"LLAS.Scene.Live.Mv.LiveMvCoreScene", 0x1047ed790, false},
    {"LLAS.Scene.Live.Mv.LiveMvManager", 0x104870520, false},
    {"LLAS.Scene.Live.LiveTimeSynchronizer", 0x10486efd0, false},
};
#else
const Profile profile{
    {0x101522bb0, "003840f9c0035fd6"},
    {0x1015519b4, "ff0301d1f65701a9f44f02a9fd7b03a9fdc30091f40301aaf30300aa350f0290"},
    {0x10154a114, "ffc300d1f44f01a9fd7b02a9fd830091f30300aae11f0079540f02f088b66139"},
    {0x10154a280, "f44fbea9fd7b01a9fd430091081040b91f09007161010054"},
    {"LLAS.Scene.Live.Mv.LiveMvCoreScene", 0x104801650, false},
    {"LLAS.Scene.Live.Mv.LiveMvManager", 0x104884410, false},
    {"LLAS.Scene.Live.LiveTimeSynchronizer", 0x104882ec0, false},
};
#endif

struct ObservedLoad {
    int64_t stateId;
    int32_t previousDirector, assetId;
};
ObservedLoad observed{};
NSString *session;
int32_t sessionDirector;
int64_t sessionState;
bool editorPaused;
bool opening;
NSString *openError;
SIFASMVEditorVisibility visibility = SIFASMVEditorVisible;

enum class Readiness { Unavailable, Idle, Busy, Ready };
struct Loaded {
    void *mediator{}, *synchronizer{};
    int32_t directorId{}, assetId{}, mediatorState{}, managerState{};
    int64_t stateId{};
    QueuedSelection selection{};
    double time{}, duration{};
};

bool preimageMatches(const Entry &entry) {
    const char *hex = entry.preimage;
    const auto *bytes = reinterpret_cast<const uint8_t *>(entry.address + slide);
    auto nibble = [](char c) { return c <= '9' ? c - '0' : c - 'a' + 10; };
    for (size_t i = 0; hex[2*i]; ++i) {
        if (bytes[i] != (nibble(hex[2*i]) << 4 | nibble(hex[2*i + 1]))) return false;
    }
    return true;
}
bool matchesProfile() {
    static int result;
    if (!result) {
        result = preimageMatches(profile.synchronizer) && preimageMatches(profile.seek) &&
            preimageMatches(profile.pause) && preimageMatches(profile.resume) ? 1 : -1;
    }
    return result == 1;
}
NSString *regionCode() { return region == 2 ? @"jp" : @"gl"; }

void observeLiveVO(void *liveVO) {
    // Called only from the original LiveMvScene's verified GetLiveMvVO call
    // site. AssetMasterId is m_live_3d_asset.id, before any queue overrides.
    observed = {queueLiveStateId(), queueDirectorIdentity(),
        static_instance(liveVO, &queueLiveVOClass) ? load<int32_t>(liveVO, 32) : 0};
}

Readiness readLoaded(Loaded &loaded) {
    if (!queueOnUnityThread() || !installed || runtime_rejected || quarantined ||
        !queueEnsureRuntime() || !matchesProfile()) return Readiness::Unavailable;
    if (active || queueNavigation.phase != QueueNavigationPhase::Idle) return Readiness::Busy;
    if (!cached.ready || !observed_director_root || !director || !alive(director)) return Readiness::Idle;
    void *scene = queueFindUniqueUnityObject(*f.scene_pre_final.owner, true);
    if (!scene) return Readiness::Idle;
    void *core = load<void *>(scene, 80);
    if (!alive(core) || !static_instance(core, &profile.core)) return Readiness::Idle;
    void *manager = load<void *>(core, 32);
    if (!alive(manager) || !static_instance(manager, &profile.manager)) return Readiness::Idle;
    loaded.managerState = load<int32_t>(manager, 32);
    loaded.mediator = load<void *>(scene, f.scene_mediator.offset);
    if (!field_object(loaded.mediator, f.mediator_state) ||
        !load<void *>(loaded.mediator, f.mediator_pause_bus.offset) ||
        !load<void *>(loaded.mediator, f.mediator_resume_bus.offset)) return Readiness::Idle;
    loaded.mediatorState = load<int32_t>(loaded.mediator, f.mediator_state.offset);
    loaded.directorId = queueDirectorIdentity();
    loaded.stateId = queueLiveStateId();
    if (!loaded.directorId || !loaded.stateId || observed.stateId != loaded.stateId ||
        observed.previousDirector == loaded.directorId || observed.assetId <= 0 ||
        !queueReadLiveIdentity(loaded.selection)) return Readiness::Idle;
    loaded.assetId = observed.assetId;
    void *player = reference(m.timeline, director);
    void *machine = reference(m.music_machine, director);
    if (!player || !machine || !alive(player) || !alive(machine) ||
        load<uint8_t>(machine, f.loading.offset) || load<uint8_t>(machine, f.finished.offset)) return Readiness::Idle;
    using GetSynchronizer = void *(*)(void *, const void *);
    loaded.synchronizer = native<GetSynchronizer>(profile.synchronizer.address)(director, nullptr);
    if (!static_instance(loaded.synchronizer, &profile.sync) ||
        load<void *>(loaded.synchronizer, 16) != player || load<void *>(loaded.synchronizer, 24) != machine)
        return Readiness::Idle;
    int32_t duration = load<int32_t>(machine, f.length.offset);
    if (duration <= 1 || !value(m.time_get, player, &loaded.time) || !isfinite(loaded.time)) return Readiness::Idle;
    loaded.duration = duration / 1000.0;
    loaded.time = fmin(fmax(loaded.time, 0), loaded.duration);
    return Readiness::Ready;
}
NSDictionary *targetOf(const Loaded &loaded) {
    return @{@"region":regionCode(), @"liveId":@(loaded.selection.liveMaster),
             @"nativeDifficultyId":@(loaded.selection.difficulty), @"pickerStageId":@(loaded.selection.stage),
             @"assetId":@(loaded.assetId)};
}
bool targetSelection(id target, QueuedSelection &selection) {
    if (![target isKindOfClass:NSDictionary.class] || [target count] != 5 || ![target[@"region"] isEqual:regionCode()])
        return false;
    int32_t assetId;
    return queueSelectionInt(target[@"liveId"], 1, selection.liveMaster) &&
        queueSelectionInt(target[@"nativeDifficultyId"], 1, selection.difficulty) &&
        queueSelectionInt(target[@"pickerStageId"], 0, selection.stage) &&
        queueSelectionInt(target[@"assetId"], 1, assetId);
}
bool sameTarget(id target, const Loaded &loaded) {
    QueuedSelection selection{};
    return targetSelection(target, selection) && [target isEqual:targetOf(loaded)];
}
bool stableSession(const Loaded &loaded) {
    return session && loaded.directorId == sessionDirector && loaded.stateId == sessionState;
}
void clearSession() {
    session = nil;
    sessionDirector = 0;
    sessionState = 0;
    editorPaused = false;
    opening = false;
}
bool readyToPlay(const Loaded &loaded) {
    return loaded.managerState == 1 && loaded.mediatorState == 2 && editorPaused;
}
bool readyToPause(const Loaded &loaded) {
    return loaded.managerState == 1 && loaded.mediatorState == 0;
}
bool readyToSeek(const Loaded &loaded) {
    return loaded.managerState == 1 && (loaded.mediatorState == 0 || loaded.mediatorState == 2);
}
NSDictionary *status(Readiness readiness, const Loaded &loaded, bool closed = false) {
    NSMutableArray *actions = [NSMutableArray arrayWithObject:@"status"];
    const bool ready = readiness == Readiness::Ready;
    const bool attached = ready && stableSession(loaded);
    if ((ready || readiness == Readiness::Idle) && !closed && !opening && visibility == SIFASMVEditorVisible)
        [actions addObject:@"open"];
    if (attached && !opening) {
        if (!editorPaused || readyToPlay(loaded)) [actions addObject:@"close"];
        // Queue reentry alone cannot prove newly published editor assets are
        // in the game's catalog, so do not advertise an edit reload here.
        if (visibility == SIFASMVEditorVisible) {
            if (readyToSeek(loaded)) [actions addObject:@"seek"];
            if (readyToPause(loaded)) [actions addObject:@"pause"];
            if (readyToPlay(loaded)) [actions addObject:@"play"];
        }
    }
    const bool waitingForSession = session && (opening || readiness == Readiness::Busy);
    NSString *phase = closed ? @"closed" : waitingForSession ? @"opening" : attached ? @"ready" :
        (openError || readiness == Readiness::Unavailable) ? @"error" : @"idle";
    return @{@"available":@(readiness != Readiness::Unavailable), @"phase":phase, @"actions":actions,
        @"platform":@"ios", @"region":regionCode(),
        @"session":(attached || waitingForSession) && !closed ? session : (id)NSNull.null,
        @"playing":@(attached && loaded.managerState == 1 && loaded.mediatorState == 0),
        @"time":@(ready ? loaded.time : 0), @"duration":@(ready ? loaded.duration : 0),
        @"error":openError ?: @""};
}
}
