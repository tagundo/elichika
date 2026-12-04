#include <android/log.h>
#include <cstdio>
#include <cstring>
#include <dlfcn.h>
#include <jni.h>
#include <unistd.h>

#if defined(ELICHIKA_MV_LINK_ADAPTER)
#include "mv_bootstrap.h"
// Optional for boot-probe builds. A playback build supplies the credential bridge.
extern "C" int mv_bootstrap_set_local_account(MvBootstrap *, int32_t, int32_t, const uint8_t *, size_t)
    __attribute__((weak));
#endif

namespace {

constexpr char TAG[] = "ElichikaNativeMV";

#if defined(ELICHIKA_MV_LINK_ADAPTER)
MvBootstrap *adapter() {
    static MvBootstrap *const instance = mv_bootstrap_create({12035, 12035301, 1000601, 2, 1203503});
    return instance;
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
    static char reported_detail[640]{};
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
