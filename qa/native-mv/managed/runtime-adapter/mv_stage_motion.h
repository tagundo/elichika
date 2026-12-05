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
constexpr std::array<const char *, 3> materialProperties{"_EmissiveColor", "_TintColor", "_MainTex"};
constexpr uint8_t materialLanes = 10;

struct Key { float time, value, incoming, outgoing; bool hold; };
struct Curve {
    std::string path;
    uint8_t property;
    std::vector<Key> keys;
};
struct Motion {
    std::string scene, modelKey;
    float duration;
    std::vector<Curve> curves, materialCurves;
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
                         float duration, bool material) {
    curves.reserve(count);
    std::set<std::pair<std::string, uint8_t>> seen;
    for (uint32_t i = 0; i < count; ++i) {
        const auto length = read.integer(2), property = read.integer(1), keys = read.integer(4);
        if (length > 512 || property >= (material ? materialLanes : properties.size()) || !keys || keys > maxKeys - total) {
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

inline Motion decode(const uint8_t *data, size_t size, int32_t expectedAsset) {
    if (!data || size > maxBytes || expectedAsset <= 0) throw std::runtime_error("Invalid original stage motion input");
    Reader read(data, size);
    const auto version = read.text(8);
    const bool material = version == std::string_view("MVSTG02\0", 8);
    if ((!material && version != std::string_view("MVSTG01\0", 8)) || read.integer(4) != static_cast<uint32_t>(expectedAsset)) {
        throw std::runtime_error("Original stage motion belongs to another asset");
    }
    const float duration = read.real();
    const auto count = read.integer(4), sceneSize = read.integer(2), keySize = read.integer(2);
    const auto materialCount = material ? read.integer(4) : 0;
    if (!(duration > 0 && duration <= 900) || count > maxCurves || materialCount > maxCurves - count ||
        (material && !materialCount) || count + materialCount == 0 || sceneSize > 24 || keySize > 63) {
        throw std::runtime_error("Invalid original stage motion header");
    }
    Motion motion{read.text(sceneSize), read.text(keySize), duration, {}, {}};
    if (!name(motion.scene) || !name(motion.modelKey)) throw std::runtime_error("Invalid original stage motion identity");
    uint32_t total = 0;
    decodeCurves(read, motion.curves, count, total, duration, false);
    decodeCurves(read, motion.materialCurves, materialCount, total, duration, true);
    if (!read.empty()) throw std::runtime_error("Unexpected original stage motion trailing data");
    return motion;
}

}  // namespace mv_stage_motion
