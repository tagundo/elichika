#pragma once

#include <array>
#include <cmath>
#include <cstdint>
#include <cstring>
#include <set>
#include <stdexcept>
#include <string>
#include <string_view>
#include <utility>
#include <vector>

namespace mv_stage_motion {

constexpr size_t maxBytes = 5U * 1024 * 1024;
constexpr uint32_t maxKeys = 100000, maxCurves = 5120;
constexpr std::array<const char *, 10> properties{"localPosition.x", "localPosition.y", "localPosition.z",
    "localRotation.x", "localRotation.y", "localRotation.z", "localRotation.w", "localScale.x", "localScale.y", "localScale.z"};
constexpr std::array<const char *, 4> materialProperties{
    "_EmissiveColor", "_TintColor", "_MainTex", "_ShaftAlphaMultiplier"};
constexpr uint8_t shaftAlphaLane = 10, shaftAlphaGroup = 3;
constexpr uint32_t cameraDepthFlag = 1, laserFlag = 2, memberLightingFlag = 4;

struct Key { float time, value, incoming, outgoing; bool hold; };
struct Curve {
    std::string path;
    uint8_t property;
    std::vector<Key> keys;
};
struct BeamSpan { double start, end, phase; };
struct Beam {
    std::string path;
    uint8_t rays;
    uint16_t interval;
    float radius, depth, midpoint, nearWidth, farWidth, rotation, spread;
    std::vector<BeamSpan> spans;
};
struct Motion {
    std::string scene, modelKey;
    float duration;
    bool requiresCameraDepth;
    std::vector<Curve> curves, materialCurves;
    std::vector<Beam> beams;
    bool memberLighting = false;
};

class Reader {
public:
    Reader(const uint8_t *data, size_t size) : cursor(data), remaining(size) {}

    uint32_t integer(size_t bytes) {
        const uint8_t *p = take(bytes);
        uint32_t value = 0;
        for (size_t i = 0; i < bytes; ++i) value |= static_cast<uint32_t>(p[i]) << (i * 8);
        return value;
    }

    float real() {
        static_assert(sizeof(float) == 4);
        const uint32_t bits = integer(4);
        float value;
        std::memcpy(&value, &bits, sizeof(value));
        return value;
    }

    double real64() {
        static_assert(sizeof(double) == 8);
        uint64_t bits = integer(4);
        bits |= static_cast<uint64_t>(integer(4)) << 32;
        double value;
        std::memcpy(&value, &bits, sizeof(value));
        return value;
    }

    std::string text(size_t bytes) { return std::string(reinterpret_cast<const char *>(take(bytes)), bytes); }
    bool empty() const { return remaining == 0; }

private:
    const uint8_t *cursor;
    size_t remaining;

    const uint8_t *take(size_t count) {
        if (count > remaining) throw std::runtime_error("Truncated original stage motion");
        const uint8_t *result = cursor;
        cursor += count;
        remaining -= count;
        return result;
    }
};

inline bool name(std::string_view value) {
    if (value.empty()) return false;
    for (unsigned char c : value) {
        if (!(c >= 'a' && c <= 'z') && !(c >= 'A' && c <= 'Z') && !(c >= '0' && c <= '9') && c != '_' && c != '-') {
            return false;
        }
    }
    return true;
}

inline bool path(std::string_view value) {
    for (unsigned char c : value) {
        if (c < ' ' || c == 127 || c == '\\') return false;
    }
    size_t start = 0;
    while (start <= value.size()) {
        const size_t slash = value.find('/', start);
        const auto segment = value.substr(start, slash == std::string_view::npos ? slash : slash - start);
        if (segment.empty() || segment == "." || segment == "..") return false;
        if (slash == std::string_view::npos) return true;
        start = slash + 1;
    }
    return false;
}

inline bool materialName(std::string_view value) {
    if (value.empty()) return false;
    unsigned characters = 0;
    for (unsigned char c : value) {
        if (c < ' ' || c == 127) return false;
        if ((c & 0xc0) != 0x80) ++characters;
    }
    return characters > 0 && characters <= 128;
}

inline void decodeCurves(Reader &read, std::vector<Curve> &curves, uint32_t count, uint32_t &total,
                         float duration, bool material, bool cameraDepth = false) {
    curves.reserve(count);
    std::set<std::pair<std::string, uint8_t>> seen;
    const auto propertyCount = material ? shaftAlphaLane + static_cast<unsigned>(cameraDepth) : properties.size();
    for (uint32_t i = 0; i < count; ++i) {
        const auto length = read.integer(2), property = read.integer(1), keys = read.integer(4);
        if (length > 512 || property >= propertyCount || !keys || keys > maxKeys - total) {
            throw std::runtime_error("Invalid original stage channel header");
        }
        total += keys;
        Curve curve{read.text(length), static_cast<uint8_t>(property), {}};
        if (!(material ? materialName(curve.path) : path(curve.path)) || !seen.emplace(curve.path, curve.property).second) {
            throw std::runtime_error("Invalid or ambiguous original stage channel target");
        }
        curve.keys.reserve(keys);
        float previous = -1;
        for (uint32_t j = 0; j < keys; ++j) {
            Key key{read.real(), read.real(), read.real(), read.real(), false};
            const auto hold = read.integer(1);
            if (!(key.time >= 0 && key.time > previous && key.time <= duration && std::abs(key.value) <= 10000 &&
                  std::abs(key.incoming) <= 1e8 && std::abs(key.outgoing) <= 1e8) || hold > 1) {
                throw std::runtime_error("Invalid original stage keyframe");
            }
            key.hold = hold == 1;
            curve.keys.push_back(key);
            previous = key.time;
        }
        curves.push_back(std::move(curve));
    }
}

inline void decodeBeams(Reader &read, Motion &motion) {
    const auto count = read.integer(2);
    if (count == 0 || count > 8) throw std::runtime_error("Invalid stage laser emitter count");
    motion.beams.reserve(count);
    std::set<std::string> seen;
    for (uint32_t i = 0; i < count; ++i) {
        const auto pathSize = read.integer(2), rays = read.integer(1), interval = read.integer(2), spans = read.integer(2);
        Beam beam{"", static_cast<uint8_t>(rays), static_cast<uint16_t>(interval), read.real(), read.real(),
                  read.real(), read.real(), read.real(), read.real(), read.real(), {}};
        if (pathSize > 512 || !rays || rays > 14 || !spans || spans > 256 ||
            !(std::abs(beam.radius) <= 10000 && beam.depth > 0 && beam.depth <= 10000 &&
              beam.midpoint > 0 && beam.midpoint < 1 && beam.nearWidth >= 0 && beam.nearWidth <= 10000 &&
              beam.farWidth >= 0 && beam.farWidth <= 10000 && std::abs(beam.rotation) <= 720 && std::abs(beam.spread) <= 720)) {
            throw std::runtime_error("Invalid stage laser beam preset");
        }
        beam.path = read.text(pathSize);
        const size_t delimiter = beam.path.find_last_of('/');
        const auto endpoint = std::string_view(beam.path).substr(delimiter == std::string::npos ? 0 : delimiter + 1);
        if (!path(beam.path) || endpoint != "BeamMesh" || !seen.insert(beam.path).second) {
            throw std::runtime_error("Invalid or ambiguous stage laser mesh path");
        }
        beam.spans.reserve(spans);
        double previous = 0;
        for (uint32_t j = 0; j < spans; ++j) {
            const BeamSpan span{read.real64(), read.real64(), read.real64()};
            if (!(span.start >= previous && span.start < span.end && span.end <= motion.duration + 0.0001 &&
                  span.phase >= 0 && span.end - span.start + span.phase <= 900)) {
                throw std::runtime_error("Invalid or overlapping stage laser spans");
            }
            beam.spans.push_back(span);
            previous = span.end;
        }
        motion.beams.push_back(std::move(beam));
    }
}

inline Motion decode(const uint8_t *data, size_t size, int32_t expectedAsset) {
    if (!data || size > maxBytes || expectedAsset <= 0) throw std::runtime_error("Invalid original stage motion input");
    Reader read(data, size);
    const auto version = read.text(8);
    const bool memberLighting = version == std::string_view("MVSTG05\0", 8);
    const bool legacyCameraDepth = version == std::string_view("MVSTG04\0", 8);
    const bool hasFlags = legacyCameraDepth || memberLighting;
    const bool legacyLaser = version == std::string_view("MVSTG03\0", 8);
    const bool legacyMaterial = version == std::string_view("MVSTG02\0", 8);
    if ((!hasFlags && !legacyLaser && !legacyMaterial && version != std::string_view("MVSTG01\0", 8)) ||
        read.integer(4) != static_cast<uint32_t>(expectedAsset)) {
        throw std::runtime_error("Original stage motion belongs to another asset");
    }
    const float duration = read.real();
    const auto count = read.integer(4), sceneSize = read.integer(2), keySize = read.integer(2);
    const auto materialCount = (hasFlags || legacyLaser || legacyMaterial) ? read.integer(4) : 0;
    const auto flags = hasFlags ? read.integer(1) : 0;
    const auto allowedFlags = cameraDepthFlag | laserFlag | (memberLighting ? memberLightingFlag : 0);
    const bool cameraDepth = flags & cameraDepthFlag;
    if ((legacyCameraDepth && !cameraDepth) || (memberLighting && !(flags & memberLightingFlag)) ||
        (flags & ~allowedFlags)) {
        throw std::runtime_error("Invalid original stage motion flags");
    }
    const bool laser = legacyLaser || (flags & laserFlag);
    if (!(duration > 0 && duration <= 900) || count > maxCurves || materialCount > maxCurves - count ||
        (legacyMaterial && !materialCount) || (!laser && !memberLighting && count + materialCount == 0) ||
        sceneSize > 24 || keySize > 63) {
        throw std::runtime_error("Invalid original stage motion header");
    }
    Motion motion{read.text(sceneSize), read.text(keySize), duration, cameraDepth, {}, {}, {}, memberLighting};
    if (!name(motion.scene) || !name(motion.modelKey)) throw std::runtime_error("Invalid original stage motion identity");
    uint32_t total = 0;
    decodeCurves(read, motion.curves, count, total, duration, false);
    decodeCurves(read, motion.materialCurves, materialCount, total, duration, true, cameraDepth);
    if (laser) decodeBeams(read, motion);
    if (!read.empty()) throw std::runtime_error("Unexpected original stage motion trailing data");
    return motion;
}

}  // namespace mv_stage_motion
