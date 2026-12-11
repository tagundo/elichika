#pragma once

// Stored SIFAC stage takes (MVSTG06, stage_stored_takes.py): every time-varying take is kept once on its own clock
// (take seconds [0, L]) and a lane table says which take time each song time shows. Pure and host-testable: the
// editor writes the evaluated transforms after the stage clip has been sampled (mv_stage_stored_motion.inc).
//
// Evaluation (stage_stored_takes.lane_clock / stored_values, bit for bit):
// - k = upper_bound(segment starts, t) - 1; before the first segment the pose is rest;
// - inside [start, stop): tau = phase + rate * (t - start) in double, fmod L (repeat) or min(tau, L);
// - from stop to the next start: rest when the segment restores, else endTau;
// - then float(tau), binary search on the float key times, float linear interpolation; a held channel is its value;
// - rotations are normalized in float: ((x*x + y*y) + z*z) + w*w, sqrtf, divide.

#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <string>
#include <vector>

// No a*b+c fusion inside the evaluator (bit-equal to the Python float32 model). The pragma is scoped to each
// evaluator body: a file-scope pragma would stay in force for the rest of the including translation unit
// (mv_bootstrap.cpp) and change the contraction of the existing editor code after it.
#if defined(__clang__)
#define MV_STAGE_TAKES_NO_CONTRACT _Pragma("clang fp contract(off)")
#else
#define MV_STAGE_TAKES_NO_CONTRACT
#endif

namespace mv_stage_takes {

constexpr uint8_t positionKind = 0, rotationKind = 1, scaleKind = 2;
constexpr uint8_t repeatFlag = 1, restoreFlag = 2, finishedFlag = 4;
constexpr uint8_t varyingMode = 0, heldMode = 1;

inline unsigned width(uint8_t kind) { return kind == rotationKind ? 4U : 3U; }

struct Target {
    std::string path;
    uint8_t kind = positionKind, emitted = 0;
    std::array<float, 4> rest{};
};
struct Channel {
    uint8_t mode = heldMode;
    std::vector<float> times, values;  // varying: n times, n * width values
    std::array<float, 4> value{};      // held
};
struct Clip {
    double length = 0;
    std::vector<Channel> channels;  // one per target
};
struct Segment {
    double start = 0, stop = 0, phase = 0, rate = 1, endTau = 0;
    uint8_t clip = 0, flags = 0;
};
struct Group {
    std::vector<Target> targets;
    std::vector<Clip> clips;
    std::vector<Segment> segments;
};
struct Clock {
    int clip = -1;  // -1: rest
    double tau = 0;
};

inline Clock clock(const Group &group, double time) {
    MV_STAGE_TAKES_NO_CONTRACT
    const auto after = std::upper_bound(group.segments.begin(), group.segments.end(), time,
                                        [](double moment, const Segment &segment) { return moment < segment.start; });
    if (after == group.segments.begin()) return {};
    const Segment &segment = *(after - 1);
    const double length = group.clips[segment.clip].length;
    if (time < segment.stop) {
        const double elapsed = time - segment.start;
        const double scaled = segment.rate * elapsed;
        const double tau = segment.phase + scaled;
        return {segment.clip, (segment.flags & repeatFlag) ? std::fmod(tau, length) : std::min(tau, length)};
    }
    if (segment.flags & restoreFlag) return {};
    return {segment.clip, segment.endTau};
}

inline void normalize(float *value) {
    MV_STAGE_TAKES_NO_CONTRACT
    const float xx = value[0] * value[0];
    const float yy = value[1] * value[1];
    const float zz = value[2] * value[2];
    const float ww = value[3] * value[3];
    float total = xx + yy;
    total = total + zz;
    total = total + ww;
    const float length = std::sqrt(total);
    const float safe = length > 0.f ? length : 1.f;
    for (int axis = 0; axis < 4; ++axis) value[axis] = value[axis] / safe;
}

// The pose of one target at a lane clock (out: 3 or 4 floats).
inline void evaluate(const Group &group, size_t target, const Clock &at, float *out) {
    MV_STAGE_TAKES_NO_CONTRACT
    const Target &definition = group.targets[target];
    const unsigned count = width(definition.kind);
    if (at.clip < 0) {
        std::copy(definition.rest.begin(), definition.rest.begin() + count, out);
    } else {
        const Channel &channel = group.clips[static_cast<size_t>(at.clip)].channels[target];
        if (channel.mode == heldMode) {
            std::copy(channel.value.begin(), channel.value.begin() + count, out);
        } else {
            const float tau = static_cast<float>(at.tau);
            const auto &times = channel.times;
            const auto upper = std::upper_bound(times.begin(), times.end(), tau);
            const auto left = static_cast<ptrdiff_t>(upper - times.begin()) - 1;
            const auto last = static_cast<ptrdiff_t>(times.size()) - 1;
            if (left < 0 || left >= last) {
                const auto row = static_cast<size_t>(left < 0 ? 0 : last) * count;
                std::copy(channel.values.begin() + row, channel.values.begin() + row + count, out);
            } else {
                const auto index = static_cast<size_t>(left);
                const float t0 = times[index], t1 = times[index + 1];
                const float offset = tau - t0;
                const float span = t1 - t0;
                const float weight = offset / span;
                for (unsigned axis = 0; axis < count; ++axis) {
                    const float a = channel.values[index * count + axis];
                    const float b = channel.values[(index + 1) * count + axis];
                    const float difference = b - a;
                    const float delta = difference * weight;
                    out[axis] = a + delta;
                }
            }
        }
    }
    if (definition.kind == rotationKind) normalize(out);
}

}  // namespace mv_stage_takes
