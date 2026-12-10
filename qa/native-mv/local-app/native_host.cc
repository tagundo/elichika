#include <android/log.h>
#include <atomic>
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <jni.h>
#include <link.h>
#include <unistd.h>
#include <vector>

#if defined(ELICHIKA_MV_LINK_ADAPTER)
#include "mv_bootstrap.h"
// Optional for boot-probe builds. A playback build supplies the credential bridge.
extern "C" int mv_bootstrap_set_local_account(MvBootstrap *, int32_t, int32_t, const uint8_t *, size_t)
    __attribute__((weak));
extern "C" int mv_bootstrap_allow_worker_account_reuse(MvBootstrap *) __attribute__((weak));
extern "C" int mv_bootstrap_set_stage_motion(MvBootstrap *, const uint8_t *, size_t) __attribute__((weak));
#endif

namespace {

constexpr char TAG[] = "ElichikaNativeMV";

constexpr ElfW(Addr) unityFullscreenMask = 0xe6bf34;
constexpr ElfW(Addr) unityFullscreenMaskGuard = 0xe6bf38;
constexpr uint8_t unityBuildId[] = {
    0xe8, 0xc9, 0xd4, 0x6c, 0xd7, 0xc5, 0xa4, 0x61, 0xc7, 0x23,
    0x00, 0x7e, 0x47, 0x14, 0xc3, 0x31, 0x8e, 0xd9, 0x55, 0x3c,
};

bool mappedUnityRange(const dl_phdr_info &image, ElfW(Addr) offset, size_t length,
                      ElfW(Word) protection, bool zeroInitialized = false) {
    for (ElfW(Half) index = 0; index < image.dlpi_phnum; ++index) {
        const auto &segment = image.dlpi_phdr[index];
        if (segment.p_type != PT_LOAD || segment.p_flags != protection || offset < segment.p_vaddr) continue;
        const auto relative = offset - segment.p_vaddr;
        if (relative <= segment.p_memsz && length <= segment.p_memsz - relative &&
            (!zeroInitialized || relative >= segment.p_filesz)) return true;
    }
    return false;
}

bool originalUnityBuildId(const dl_phdr_info &image) {
    for (ElfW(Half) index = 0; index < image.dlpi_phnum; ++index) {
        const auto &segment = image.dlpi_phdr[index];
        if (segment.p_type != PT_NOTE || segment.p_filesz > 4096 ||
            !mappedUnityRange(image, segment.p_vaddr, segment.p_filesz, PF_R | PF_X)) continue;
        const auto *cursor = reinterpret_cast<const uint8_t *>(image.dlpi_addr + segment.p_vaddr);
        auto remaining = segment.p_filesz;
        while (remaining >= sizeof(ElfW(Nhdr))) {
            ElfW(Nhdr) header;
            std::memcpy(&header, cursor, sizeof(header));
            cursor += sizeof(header);
            remaining -= sizeof(header);
            const size_t name = (static_cast<size_t>(header.n_namesz) + 3) & ~size_t{3};
            const size_t desc = (static_cast<size_t>(header.n_descsz) + 3) & ~size_t{3};
            if (name > remaining || desc > remaining - name) break;
            if (header.n_type == NT_GNU_BUILD_ID && header.n_namesz == 4 && header.n_descsz == sizeof(unityBuildId) &&
                std::memcmp(cursor, "GNU\0", 4) == 0 && std::memcmp(cursor + name, unityBuildId, desc) == 0) return true;
            cursor += name + desc;
            remaining -= name + desc;
        }
    }
    return false;
}

template<size_t Count> bool matchesUnityCode(const dl_phdr_info &image, ElfW(Addr) offset,
                                            const uint32_t (&words)[Count]) {
    return mappedUnityRange(image, offset, sizeof(words), PF_R | PF_X) &&
        std::memcmp(reinterpret_cast<const void *>(image.dlpi_addr + offset), words, sizeof(words)) == 0;
}

struct UnityWindowImage {
    uintptr_t base = 0;
    unsigned matches = 0;
};

int findUnityFullscreenCache(dl_phdr_info *image, size_t, void *user) {
    const char *file = image->dlpi_name;
    const char *slash = file ? std::strrchr(file, '/') : nullptr;
    if (!file || std::strcmp(slash ? slash + 1 : file, "libunity.so") != 0) return 0;
    auto &result = *static_cast<UnityWindowImage *>(user);
    ++result.matches;
    // GL b25: acquire the once guard, cache the Java UI flag mask, then
    // merge it with the Activity DecorView flags and call the Java setter.
    if (originalUnityBuildId(*image) &&
        matchesUnityCode(*image, 0x328628, {0xf0005a08, 0x913ce108, 0x08dffd08, 0x37000428}) &&
        matchesUnityCode(*image, 0x3286a4, {0xf0005a00, 0xf0005a09, 0x913ce000, 0xb90f3528, 0x941f7e9b}) &&
        matchesUnityCode(*image, 0x3286e0, {0xf0005a08, 0xb94f3508, 0x7200027f, 0x2a1f03e1, 0x2a000109, 0x0a280008}) &&
        matchesUnityCode(*image, 0x328724, {0x910023e0, 0x910003e1, 0x9415ec68}) &&
        mappedUnityRange(*image, unityFullscreenMask, sizeof(uint32_t), PF_R | PF_W, true) &&
        mappedUnityRange(*image, unityFullscreenMaskGuard, sizeof(uint64_t), PF_R | PF_W, true)) {
        result.base = image->dlpi_addr;
    }
    return 0;
}

#if defined(ELICHIKA_MV_LINK_ADAPTER)
std::atomic<MvBootstrap *> configured{nullptr};

MvBootstrap *setAdapter(MvBootstrapRequest request, bool useExisting) {
    MvBootstrap *previous = configured.load();
    if (previous) return useExisting ? previous : nullptr;
    MvBootstrap *const candidate = mv_bootstrap_create(request);
    if (!candidate) return nullptr;
    if (configured.compare_exchange_strong(previous, candidate)) return candidate;
    mv_bootstrap_destroy(candidate);
    return useExisting ? previous : nullptr;
}

MvBootstrap *adapter() {
    return setAdapter({12035, 12035301, 1000601, 2, 1203503}, true);
}
#endif

struct UnityRuntime {
    void *library = nullptr;
    void *(*domain)() = nullptr;
    void *(*thread)() = nullptr;
    bool observed = false;

    bool ready() {
        if (!library) {
            library = dlopen("libil2cpp.so", RTLD_NOW | RTLD_NOLOAD);
            if (!library) return false;
            domain = reinterpret_cast<decltype(domain)>(dlsym(library, "il2cpp_domain_get"));
            thread = reinterpret_cast<decltype(thread)>(dlsym(library, "il2cpp_thread_current"));
        }
        return domain && thread && domain() && thread();
    }
};

}  // namespace

extern "C" JNIEXPORT jboolean JNICALL
Java_dev_elichika_native_1mv_UnityMvHost_preserveNativeWindowPolicy(JNIEnv *, jclass) {
    UnityWindowImage image;
    dl_iterate_phdr(findUnityFullscreenCache, &image);
    if (image.matches != 1 || !image.base) return JNI_FALSE;
    const auto *mask = reinterpret_cast<const uint32_t *>(image.base + unityFullscreenMask);
    auto *guard = reinterpret_cast<uint64_t *>(image.base + unityFullscreenMaskGuard);
    if (__atomic_load_n(mask, __ATOMIC_ACQUIRE) != 0) return JNI_FALSE;
    uint64_t pristine = 0;
    // Before the pinned UnityPlayer initJni, keep the zero-filled BSS value
    // as the SDK's cached full-screen mask. Do not rewrite an active cache.
    if (!__atomic_compare_exchange_n(guard, &pristine, 1, false, __ATOMIC_RELEASE, __ATOMIC_RELAXED)) return JNI_FALSE;
    __android_log_print(ANDROID_LOG_INFO, TAG, "MV_EDITOR original Unity window flag mask preserved");
    return JNI_TRUE;
}

extern "C" JNIEXPORT jint JNICALL
Java_com_tagundo_elichika_mv_NativeMvActivity_tickOriginalUnity(JNIEnv *, jclass) {
    // Called exclusively by the pinned UnityPlayer's Java UnityMain render loop.
    static UnityRuntime runtime;
    static const int first = __android_log_print(ANDROID_LOG_INFO, TAG, "Unity render callback tid=%d", gettid());
    (void) first;
    if (!runtime.ready()) return 0;
    if (!runtime.observed) {
        runtime.observed = true;
        __android_log_print(ANDROID_LOG_INFO, TAG, "original IL2CPP domain and UnityMain thread observed");
    }
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvBootstrap *const instance = adapter();
    static int reported = -2;
    static char reported_detail[512]{};
    if (!instance) return -1;
    const int state = mv_bootstrap_tick(instance, runtime.library);
    const char *const detail = mv_bootstrap_detail(instance);
    if (reported != state || std::strncmp(reported_detail, detail, sizeof(reported_detail) - 1) != 0) {
        reported = state;
        std::snprintf(reported_detail, sizeof(reported_detail), "%s", detail);
        __android_log_print(ANDROID_LOG_INFO, TAG, "original MV stage %d %s", state, reported_detail);
    }
    return state;
#else
    return 0;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_NativeMvActivity_configureLocalAccount(JNIEnv *env, jclass, jint user, jint count,
                                                                  jbyteArray key, jboolean worker) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    if (!key || user <= 0 || count < 0 || !mv_bootstrap_set_local_account ||
        (worker == JNI_TRUE && !mv_bootstrap_allow_worker_account_reuse)) return JNI_FALSE;
    const jsize size = env->GetArrayLength(key);
    if (size != 32) return JNI_FALSE;
    jbyte private_key[32]{};
    env->GetByteArrayRegion(key, 0, size, private_key);
    MvBootstrap *const instance = adapter();
    const bool accepted = !env->ExceptionCheck() && instance &&
        mv_bootstrap_set_local_account(instance, user, count, reinterpret_cast<const uint8_t *>(private_key), size) > 0 &&
        (worker != JNI_TRUE || mv_bootstrap_allow_worker_account_reuse(instance) > 0);
    for (volatile jbyte &item : private_key) item = 0;
    return accepted ? JNI_TRUE : JNI_FALSE;
#else
    (void) env;
    (void) user;
    (void) count;
    (void) key;
    (void) worker;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_NativeMvActivity_configurePrivatePreview(JNIEnv *env, jclass, jint port,
                                                                    jint user, jint count, jbyteArray key,
                                                                    jboolean worker) {
#if defined(ELICHIKA_MV_LINK_ADAPTER) && defined(ELICHIKA_NATIVE_MV_PRIVATE_PROFILE)
    if (!key || env->GetArrayLength(key) != 32 ||
        (worker == JNI_TRUE && !mv_bootstrap_allow_worker_account_reuse)) return JNI_FALSE;
    jbyte private_key[32]{};
    env->GetByteArrayRegion(key, 0, 32, private_key);
    MvBootstrap *const instance = adapter();
    const bool accepted = !env->ExceptionCheck() && instance &&
        mv_bootstrap_set_private_profile(instance, port, user, count,
                                         reinterpret_cast<const uint8_t *>(private_key), sizeof(private_key)) > 0 &&
        (worker != JNI_TRUE || mv_bootstrap_allow_worker_account_reuse(instance) > 0);
    for (volatile jbyte &item : private_key) item = 0;
    return accepted ? JNI_TRUE : JNI_FALSE;
#else
    (void) env;
    (void) port;
    (void) user;
    (void) count;
    (void) key;
    (void) worker;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_NativeMvActivity_configureCameraClipProof(JNIEnv *env, jclass, jbyteArray clip) {
#if defined(ELICHIKA_MV_LINK_ADAPTER) && defined(ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF)
    if (!clip) return JNI_FALSE;
    const jsize count = env->GetArrayLength(clip);
    if (count < 1024 || count > 256 * 1024) return JNI_FALSE;
    std::vector<jbyte> bytes(count);
    env->GetByteArrayRegion(clip, 0, count, bytes.data());
    MvBootstrap *const instance = adapter();
    return !env->ExceptionCheck() && instance &&
        mv_bootstrap_set_camera_proof(instance, reinterpret_cast<const uint8_t *>(bytes.data()), bytes.size()) > 0;
#else
    (void) env;
    (void) clip;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_NativeMvActivity_verifyExceptionRecovery(JNIEnv *, jclass) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    // A deliberately incompatible library drives the caught resolver exception
    // through the same ARM64 ELF and C++ unwinder as an actual MV startup.
    void *const library = dlopen("libc.so", RTLD_NOW | RTLD_NOLOAD);
    if (!library) return JNI_FALSE;
    MvBootstrap *const test = mv_bootstrap_create({12035, 12035301, 1000601, 2, 1203503});
    const bool accepted = test && mv_bootstrap_tick(test, library) == MV_BOOTSTRAP_FAILED &&
        std::strstr(mv_bootstrap_detail(test), "Original IL2CPP export unavailable");
    mv_bootstrap_destroy(test);
    dlclose(library);
    return accepted ? JNI_TRUE : JNI_FALSE;
#else
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_selectOriginalTarget(JNIEnv *, jclass, jint live,
                                                                         jint difficulty, jint stage, jint asset,
                                                                         jint deckType) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvBootstrap *const instance = setAdapter({live, difficulty, stage, deckType, asset}, false);
    return mv_bootstrap_set_editor_transport(instance) ? JNI_TRUE : JNI_FALSE;
#else
    (void) live;
    (void) difficulty;
    (void) stage;
    (void) asset;
    (void) deckType;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_nativePreviewQualityAvailable(JNIEnv *, jclass) {
#if defined(ELICHIKA_MV_LINK_ADAPTER) && defined(ELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
    return JNI_TRUE;
#else
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_configureOriginalQuality(JNIEnv *, jclass, jint mode) {
#if defined(ELICHIKA_MV_LINK_ADAPTER) && defined(ELICHIKA_NATIVE_MV_PREVIEW_QUALITY)
    MvBootstrap *const instance = configured.load();
    return instance && mv_bootstrap_set_preview_quality(instance, mode) ? JNI_TRUE : JNI_FALSE;
#else
    (void) mode;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_configureOriginalStageMotion(JNIEnv *env, jclass, jbyteArray payload) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvBootstrap *const instance = configured.load();
    if (!instance || !payload || !mv_bootstrap_set_stage_motion) return JNI_FALSE;
    const auto count = env->GetArrayLength(payload);
    if (count <= 0 || count > MV_STAGE_MOTION_MAX_BYTES) return JNI_FALSE;
    try {
        std::vector<uint8_t> bytes(static_cast<size_t>(count));
        env->GetByteArrayRegion(payload, 0, count, reinterpret_cast<jbyte *>(bytes.data()));
        if (env->ExceptionCheck()) return JNI_FALSE;
        return mv_bootstrap_set_stage_motion(instance, bytes.data(), bytes.size()) ? JNI_TRUE : JNI_FALSE;
    } catch (...) {
        return JNI_FALSE;
    }
#else
    (void) env;
    (void) payload;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_sendOriginalCommand(JNIEnv *, jclass, jint action, jlong id,
                                                                         jdouble seconds) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvBootstrap *const instance = configured.load();
    return instance && mv_bootstrap_enqueue_command(instance, action, id, seconds) ? JNI_TRUE : JNI_FALSE;
#else
    (void) action;
    (void) id;
    (void) seconds;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_sendOriginalEdits(JNIEnv *env, jclass, jlong id,
                                                                      jintArray kindsAndTracks, jdoubleArray values) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    constexpr jsize maxEdits = MV_TIMELINE_EDIT_LIMIT;
    MvBootstrap *const instance = configured.load();
    if (!instance || !kindsAndTracks || !values || id <= 0) return JNI_FALSE;
    const jsize pairCount = env->GetArrayLength(kindsAndTracks);
    if (pairCount % 2 != 0 || pairCount > maxEdits * 2) return JNI_FALSE;
    const jsize count = pairCount / 2;
    if (env->GetArrayLength(values) != count * 5) return JNI_FALSE;
    if (count == 0) return mv_bootstrap_enqueue_edits(instance, id, nullptr, 0) ? JNI_TRUE : JNI_FALSE;

    jint slots[maxEdits * 2]{};
    jdouble fields[maxEdits * 5]{};
    env->GetIntArrayRegion(kindsAndTracks, 0, pairCount, slots);
    if (env->ExceptionCheck()) return JNI_FALSE;
    env->GetDoubleArrayRegion(values, 0, count * 5, fields);
    if (env->ExceptionCheck()) return JNI_FALSE;
    MvTimelineEdit edits[maxEdits]{};
    for (jsize i = 0; i < count; ++i) {
        edits[i] = {slots[2 * i], slots[2 * i + 1], fields[5 * i], fields[5 * i + 1],
                    fields[5 * i + 2], fields[5 * i + 3], fields[5 * i + 4]};
    }
    return mv_bootstrap_enqueue_edits(instance, id, edits, static_cast<size_t>(count)) ? JNI_TRUE : JNI_FALSE;
#else
    (void) env;
    (void) id;
    (void) kindsAndTracks;
    (void) values;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jobject JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_readOriginalSnapshot(JNIEnv *env, jclass) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvPlaybackSnapshot snapshot{};
    MvBootstrap *const instance = configured.load();
    if (!instance || !mv_bootstrap_playback_snapshot(instance, &snapshot)) return nullptr;
    const jclass type = env->FindClass("com/tagundo/elichika/mv/OriginalMvEditorSession$Snapshot");
    if (!type) return nullptr;
    const jmethodID constructor = env->GetMethodID(type, "<init>", "(DDJZZIIII)V");
    if (!constructor) return nullptr;
    return env->NewObject(type, constructor, snapshot.positionSeconds, snapshot.durationSeconds,
                          static_cast<jlong>(snapshot.completedRequestId),
                          static_cast<jboolean>(snapshot.ready != 0),
                          static_cast<jboolean>(snapshot.playing != 0),
                          static_cast<jint>(snapshot.commandResult),
                          static_cast<jint>(snapshot.editCapabilities),
                          static_cast<jint>(snapshot.qualityMode), static_cast<jint>(snapshot.stageControl));
#else
    (void) env;
    return nullptr;
#endif
}

extern "C" JNIEXPORT jboolean JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_sendOriginalCamera(JNIEnv *env, jclass, jlong id, jfloatArray values) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvBootstrap *const instance = configured.load();
    if (!instance || id <= 0) return JNI_FALSE;
    if (!values) return mv_bootstrap_enqueue_free_camera(instance, id, nullptr) ? JNI_TRUE : JNI_FALSE;
    if (env->GetArrayLength(values) != 8) return JNI_FALSE;
    jfloat fields[8]{};
    env->GetFloatArrayRegion(values, 0, 8, fields);
    if (env->ExceptionCheck()) return JNI_FALSE;
    const MvFreeCameraPose pose{{fields[0], fields[1], fields[2]}, {fields[3], fields[4], fields[5], fields[6]}, fields[7]};
    return mv_bootstrap_enqueue_free_camera(instance, id, &pose) ? JNI_TRUE : JNI_FALSE;
#else
    (void) env;
    (void) id;
    (void) values;
    return JNI_FALSE;
#endif
}

extern "C" JNIEXPORT jobject JNICALL
Java_com_tagundo_elichika_mv_OriginalMvEditorSession_readOriginalCamera(JNIEnv *env, jclass) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    MvFreeCameraSnapshot snapshot{};
    MvBootstrap *const instance = configured.load();
    if (!instance || !mv_bootstrap_free_camera_snapshot(instance, &snapshot) || !snapshot.available) return nullptr;
    const jclass type = env->FindClass("com/tagundo/elichika/mv/OriginalMvEditorSession$CameraSnapshot");
    if (!type) return nullptr;
    const jmethodID ctor = env->GetMethodID(type, "<init>", "([FJZI)V");
    const jfloatArray values = env->NewFloatArray(8);
    if (!ctor || !values) return nullptr;
    const auto &pose = snapshot.pose;
    const jfloat fields[]{pose.position[0], pose.position[1], pose.position[2], pose.rotation[0], pose.rotation[1],
                         pose.rotation[2], pose.rotation[3], pose.verticalFov};
    env->SetFloatArrayRegion(values, 0, 8, fields);
    if (env->ExceptionCheck()) return nullptr;
    return env->NewObject(type, ctor, values, static_cast<jlong>(snapshot.completedRequestId),
                          static_cast<jboolean>(snapshot.active != 0), static_cast<jint>(snapshot.commandResult));
#else
    (void) env;
    return nullptr;
#endif
}
