#pragma once
#include <stddef.h>
#include <stdint.h>

#ifdef __cplusplus
extern "C" {
#endif

typedef struct MvBootstrap MvBootstrap;
typedef struct MvBootstrapRequest {
    int32_t liveMaster, difficulty, stage, deck, asset;
} MvBootstrapRequest;

enum MvBootstrapStatus {
    MV_BOOTSTRAP_FAILED = -1,
    MV_BOOTSTRAP_WAITING_FOR_SERVICES = 0,
    MV_BOOTSTRAP_PLAY_REQUESTED = 1,
    MV_BOOTSTRAP_TRANSITION_REQUESTED = 2,
    MV_BOOTSTRAP_TIMELINE_ADVANCED = 3,
};

MvBootstrap *mv_bootstrap_create(MvBootstrapRequest request);
/* Optional isolated loopback account. Call before starting the Unity thread.
 * Copies exactly 32 raw key bytes and refuses already seeded profiles. */
int mv_bootstrap_set_local_account(MvBootstrap *bootstrap, int32_t userId,
                                   int32_t authorizationCount, const uint8_t *key, size_t keySize);
/* The host invokes this only from its real UnityMain callback. The handle is
 * borrowed from the exact, initialized original GL libil2cpp and may initially
 * be null. Calls on another thread are rejected. No Unity runtime is loaded here. */
int mv_bootstrap_tick(MvBootstrap *bootstrap, void *il2cppHandle);
/* Copy the diagnostic on the same thread before the next tick. */
const char *mv_bootstrap_detail(const MvBootstrap *bootstrap);
/* No callback may access the context after this call. */
void mv_bootstrap_destroy(MvBootstrap *bootstrap);

#ifdef __cplusplus
}
#endif
