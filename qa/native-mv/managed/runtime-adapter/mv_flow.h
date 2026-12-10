#pragma once
#include "mv_bootstrap.h"
#include <cmath>
#include <cstdint>

struct MvGameState {
    int64_t nonce = 0;
    int32_t liveMaster = 0, difficulty = 0, stage = 0, deck = 0;
};

inline bool matching_new_state(const MvBootstrapRequest &request, const MvGameState &state, int64_t before) {
    return state.nonce > 0 && state.nonce != before && state.liveMaster == request.liveMaster &&
           state.difficulty == request.difficulty && state.stage == request.stage && state.deck == request.deck;
}

struct MvTimelineProgress {
    double previous = -1.0;
    bool observe(bool playing, double time) {
        if (!playing || !std::isfinite(time) || time < 0.0) {
            previous = -1.0;
            return false;
        }
        const bool advanced = previous >= 0.0 && time > previous;
        previous = time;
        return advanced;
    }
};

struct MvPlaybackProgress {
    MvTimelineProgress timeline, audio;
    bool timelineAdvanced = false, audioAdvanced = false;

    bool observe(bool timelinePlaying, double timelineTime, bool musicPlaying, int32_t musicTimeMs) {
        if (!timelinePlaying || !musicPlaying || !std::isfinite(timelineTime) ||
            timelineTime < 0.0 || musicTimeMs < 0) {
            *this = {};
            return false;
        }
        timelineAdvanced |= timeline.observe(true, timelineTime);
        audioAdvanced |= audio.observe(true, musicTimeMs);
        return timelineAdvanced && audioAdvanced;
    }
};
