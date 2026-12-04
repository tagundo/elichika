#include <android/log.h>
#include <atomic>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <jni.h>
#include <unistd.h>
#include <vector>

#if defined(ELICHIKA_MV_LINK_ADAPTER)
#include "mv_bootstrap.h"
// Optional for boot-probe builds. A playback build supplies the credential bridge.
extern "C" int mv_bootstrap_set_local_account(MvBootstrap *, int32_t, int32_t, const uint8_t *, size_t)
    __attribute__((weak));
#endif

namespace {

constexpr char TAG[] = "ElichikaNativeMV";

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
    static char reported_detail[256]{};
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
                                                                  jbyteArray key) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    if (!key || user <= 0 || count < 0 || !mv_bootstrap_set_local_account) return JNI_FALSE;
    const jsize size = env->GetArrayLength(key);
    if (size != 32) return JNI_FALSE;
    jbyte private_key[32]{};
    env->GetByteArrayRegion(key, 0, size, private_key);
    const bool accepted = !env->ExceptionCheck() && adapter() &&
        mv_bootstrap_set_local_account(adapter(), user, count, reinterpret_cast<const uint8_t *>(private_key), size) > 0;
    for (volatile jbyte &item : private_key) item = 0;
    return accepted ? JNI_TRUE : JNI_FALSE;
#else
    (void) env;
    (void) user;
    (void) count;
    (void) key;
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
                                                                         jint difficulty, jint stage, jint asset) {
#if defined(ELICHIKA_MV_LINK_ADAPTER)
    return setAdapter({live, difficulty, stage, 2, asset}, false) ? JNI_TRUE : JNI_FALSE;
#else
    (void) live;
    (void) difficulty;
    (void) stage;
    (void) asset;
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
    const jmethodID constructor = env->GetMethodID(type, "<init>", "(DDJZZII)V");
    if (!constructor) return nullptr;
    return env->NewObject(type, constructor, snapshot.positionSeconds, snapshot.durationSeconds,
                          static_cast<jlong>(snapshot.completedRequestId),
                          static_cast<jboolean>(snapshot.ready != 0),
                          static_cast<jboolean>(snapshot.playing != 0),
                          static_cast<jint>(snapshot.commandResult),
                          static_cast<jint>(snapshot.editCapabilities));
#else
    (void) env;
    return nullptr;
#endif
}
