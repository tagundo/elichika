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

enum MvPlaybackCommand {
    MV_PLAYBACK_PAUSE = 1,
    MV_PLAYBACK_RESUME = 2,
    MV_PLAYBACK_SEEK = 3,
};

enum MvPlaybackCommandResult {
    MV_PLAYBACK_NO_RESULT = 0,
    MV_PLAYBACK_APPLIED = 1,
    MV_PLAYBACK_REJECTED = -1,
    MV_PLAYBACK_FAILED = -2,
};

enum MvTimelineEditKind {
    MV_EDIT_CAMERA_FOV = 1,
    MV_EDIT_ASSET_RETIME = 2,
    MV_EDIT_ASSET_CLONE = 3,
    MV_EDIT_ASSET_DELETE = 4,
    MV_EDIT_CAMERA_DELETE = 5,
};

enum MvTimelineTrack {
    MV_EDIT_CAMERA1 = 1,
    MV_EDIT_EXPERT_FLOOR = 2,
};

enum { MV_TIMELINE_EDIT_LIMIT = 8, MV_STAGE_MOTION_MAX_BYTES = 5 * 1024 * 1024 };

typedef struct MvTimelineEdit {
    int32_t kind, track;
    double sourceStartSeconds, sourceDurationSeconds, startSeconds, durationSeconds, value;
} MvTimelineEdit;

typedef struct MvPlaybackSnapshot {
    double positionSeconds;
    double durationSeconds;
    int64_t completedRequestId;
    int32_t ready;
    int32_t playing;
    int32_t commandResult;
    uint32_t editCapabilities;
    int32_t qualityMode;
    int32_t stageControl;
} MvPlaybackSnapshot;

typedef struct MvFreeCameraPose {
    /* Unity world units, Unity quaternion xyzw (+Z forward), vertical degrees. */
    float position[3];
    float rotation[4];
    float verticalFov;
} MvFreeCameraPose;

typedef struct MvFreeCameraSnapshot {
    MvFreeCameraPose pose;
    int64_t completedRequestId;
    int32_t available;
    int32_t active;
    int32_t commandResult;
} MvFreeCameraSnapshot;

MvBootstrap *mv_bootstrap_create(MvBootstrapRequest request);
/* The inline editor owns the controls and suppresses only the stock MV pause popup. */
int mv_bootstrap_set_editor_transport(MvBootstrap *bootstrap);
/* Supply the installed stage motion before UnityMain starts. */
int mv_bootstrap_set_stage_motion(MvBootstrap *bootstrap, const uint8_t *data, size_t size);
#ifdef ELICHIKA_NATIVE_MV_PREVIEW_QUALITY
int mv_bootstrap_set_preview_quality(MvBootstrap *bootstrap, int32_t mode);
#endif
/* Optional isolated loopback account. Call before starting the Unity thread.
 * Copies exactly 32 raw key bytes and refuses already seeded profiles. */
int mv_bootstrap_set_local_account(MvBootstrap *bootstrap, int32_t userId,
                                   int32_t authorizationCount, const uint8_t *key, size_t keySize);
/* Only the host's dedicated worker may re-use a matching private fixture account. */
int mv_bootstrap_allow_worker_account_reuse(MvBootstrap *bootstrap);
#ifdef ELICHIKA_NATIVE_MV_PRIVATE_PROFILE
/* Configure the worker's private IPv4 loopback account before UnityMain starts. */
int mv_bootstrap_set_private_profile(MvBootstrap *bootstrap, int32_t port, int32_t userId,
                                     int32_t authorizationCount, const uint8_t *key, size_t keySize);
#endif
#ifdef ELICHIKA_NATIVE_MV_CAMERA_CLIP_PROOF
/* Only the private pinned stock fixture may supply its expected CAB before UnityMain starts. */
int mv_bootstrap_set_camera_proof(MvBootstrap *bootstrap, const uint8_t *cab, size_t bytes);
#endif
/* The host invokes this only from its real UnityMain callback. The handle is
 * borrowed from the exact, initialized original GL libil2cpp and may initially
 * be null. Calls on another thread are rejected. No Unity runtime is loaded here. */
int mv_bootstrap_tick(MvBootstrap *bootstrap, void *il2cppHandle);
/* Acknowledge one increasing request ID for UnityMain processing. A return of
 * 1 means queued. The snapshot reports the eventual original engine result.
 * The seconds argument is used by seek. Both functions are safe off UnityMain. */
int mv_bootstrap_enqueue_command(MvBootstrap *bootstrap, int command, int64_t requestId, double seconds);
/* Replace the previous preview using original event spans. A zero count
 * restores the original timeline. Supported kinds are advertised by bit
 * (kind - 1) in the playback snapshot. */
int mv_bootstrap_enqueue_edits(MvBootstrap *bootstrap, int64_t requestId, const MvTimelineEdit *edits, size_t count);
int mv_bootstrap_playback_snapshot(MvBootstrap *bootstrap, MvPlaybackSnapshot *snapshot);
/* Latest-wins view input, independent of timeline commands. A null pose
 * returns to the authored camera. Accepted IDs increase within the session.
 * The snapshot reports an applied pose or the current authored view. */
int mv_bootstrap_enqueue_free_camera(MvBootstrap *bootstrap, int64_t requestId, const MvFreeCameraPose *pose);
int mv_bootstrap_free_camera_snapshot(MvBootstrap *bootstrap, MvFreeCameraSnapshot *snapshot);
/* Copy the diagnostic on the same thread before the next tick. */
const char *mv_bootstrap_detail(const MvBootstrap *bootstrap);
/* No callback may access the context after this call. */
void mv_bootstrap_destroy(MvBootstrap *bootstrap);

#ifdef __cplusplus
}
#endif
