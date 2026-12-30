#pragma once
#include <cstdint>
#include <cstdio>
#include <cstdlib>
#include <string>
#include <set>
#include <vector>

// Decisions of the MP4 exporter that need no Apple API, so that they can be
// tested on any machine. File names follow AndroidMVExport.downloadName.
namespace elichika {

// A repeat is a new job. A later waiting entry can suppress an earlier
// completion, so collect pending settings before considering completed jobs.
// The caller omits combined exports, invalid selections and failed jobs.
struct MVRepeatJob {
    std::string id, settings;
    bool waiting;
};
inline std::vector<size_t> mvRepeatIndices(const std::vector<MVRepeatJob> &jobs,
                                            const std::set<std::string> *selected=nullptr) {
    std::set<std::string> seen;
    for (const auto &job : jobs) if (job.waiting) seen.insert(job.settings);
    std::vector<size_t> result;
    for (size_t i=0;i<jobs.size();++i) {
        const auto &job=jobs[i];
        if (job.waiting || !seen.insert(job.settings).second) continue;
        if (!selected || selected->count(job.id)) result.push_back(i);
    }
    // Never append a partial batch if something changed while choosing.
    if (selected && result.size()!=selected->size()) return {};
    return result;
}

enum class MVLanguage : unsigned { English, Korean, Japanese, Chinese };
inline MVLanguage mvLanguage(const std::string &tag) {
    auto is = [&](const char *code) { return tag.compare(0, 2, code) == 0 && (tag.size() == 2 || tag[2] == '-' || tag[2] == '_'); };
    return is("ko") ? MVLanguage::Korean : is("ja") ? MVLanguage::Japanese : is("zh") ? MVLanguage::Chinese : MVLanguage::English;
}
// The game ships Traditional Chinese, so only an explicit choice is Simplified.
inline bool mvSimplifiedChinese(const std::string &tag) {
    return tag.compare(0, 2, "zh") == 0 && (tag.find("Hans") != std::string::npos ||
        (tag.find("Hant") == std::string::npos && (tag.find("CN") != std::string::npos || tag.find("SG") != std::string::npos)));
}

// The screen stays on only during an export; the game's own setting returns after it.
struct MVScreenAwake {
    bool held = false, previous = false;
    void hold(bool current) { if (!held) { held = true; previous = current; } }
    // The game can switch its setting off during an export. True: switch it on again.
    bool check(bool current) {
        if (!held || current) return false;
        previous = false;
        return true;
    }
    // The value the screen setting must have now.
    bool restore(bool current) { if (!held) return current; held = false; return previous; }
};

// Seconds without export progress. Time in which the app could not work (it was
// inactive, in the background or suspended) is not counted.
struct MVStallWatch {
    double progress = 0, checked = 0, idle = 0;
    double update(double lastProgress, double now, bool working) {
        const double passed = checked > 0 && now > checked ? now - checked : 0;
        checked = now;
        if (lastProgress != progress) { progress = lastProgress; idle = 0; }
        else if (working) idle += passed < 1 ? passed : 1;
        return idle;
    }
};
inline double mvStallLimit(bool preparing, bool finalizing) { return preparing ? 180 : finalizing ? 120 : 45; }

// iOS stops an app some seconds after it left the screen, and an MP4 that is
// open at that moment is lost. It is closed while there is still time for the
// cleanup. An export that has no open MP4 yet just goes on after the return.
constexpr double mvBackgroundReserve = 8;
enum class MVBackgroundStep { Finished, Wait, Stop };
inline MVBackgroundStep mvBackgroundStep(bool busy, bool writing, double secondsLeft) {
    if (!busy) return MVBackgroundStep::Finished;
    if (secondsLeft > mvBackgroundReserve) return MVBackgroundStep::Wait;
    return writing ? MVBackgroundStep::Stop : MVBackgroundStep::Finished;
}

// Milliseconds of the song that go into an MP4. Only the device check sets a
// limit, in seconds; every ordinary export has 0 and keeps the whole song.
inline int64_t mvExportLength(int64_t song, unsigned limit) {
    return limit && song > int64_t(limit) * 1000 ? int64_t(limit) * 1000 : song;
}

struct MVFileName {
    std::string title, codec, identifier; // UTF-8, NFC
    int64_t live = 0, stage = 0, deck = 0, clips = 0, width = 0, height = 0, fps = 0, bitrate = 0;
    float fovMinimum = 0, fovMaximum = 0;
};
inline uint32_t mvNextCharacter(const std::string &text, size_t &at) {
    const auto byte = [&](size_t i) { return i < text.size() ? static_cast<unsigned char>(text[i]) : 0u; };
    const unsigned first = byte(at++);
    if (first < 0x80) return first;
    unsigned more = first >= 0xf0 ? 3 : first >= 0xe0 ? 2 : first >= 0xc0 ? 1 : 0;
    uint32_t value = more == 3 ? first & 7 : more == 2 ? first & 15 : first & 31;
    if (!more) return 0;
    while (more--) {
        if ((byte(at) & 0xc0) != 0x80) return 0;
        value = value << 6 | (byte(at++) & 0x3f);
    }
    return value;
}
// Separators, control and invisible formatting characters and those that a file system reserves.
inline bool mvSplitsName(uint32_t c) {
    if (c < 0x80) return c <= 0x20 || c == 0x7f || std::string("/\\:*?\"<>|").find(static_cast<char>(c)) != std::string::npos;
    return c <= 0xa0 || c == 0xad || (c >= 0x600 && c <= 0x605) || c == 0x61c || c == 0x6dd || c == 0x70f || c == 0x1680 || c == 0x180e ||
        (c >= 0x2000 && c <= 0x200f) || (c >= 0x2028 && c <= 0x202f) || (c >= 0x205f && c <= 0x206f) || c == 0x3000 ||
        (c >= 0xd800 && c <= 0xdfff) || c == 0xfeff || (c >= 0xfff9 && c <= 0xfffb) || (c >= 0xe0000 && c <= 0xe007f);
}
inline std::string mvSafeTitle(const std::string &title) {
    std::string name;
    bool space = false;
    for (size_t at = 0; at < title.size();) {
        const size_t start = at;
        const uint32_t c = mvNextCharacter(title, at);
        if (mvSplitsName(c)) { space = !name.empty(); continue; }
        if (name.empty() && c == '.') continue;
        if (name.size() + (at - start) + (space ? 1 : 0) > 112) break;
        if (space) { name += ' '; space = false; }
        name.append(title, start, at - start);
    }
    while (!name.empty() && name.back() == '.') name.pop_back();
    return name;
}
inline std::string mvShortest(float value) {
    char text[48];
    for (int digits = 1; digits <= 9; digits++) {
        std::snprintf(text, sizeof(text), "%.*g", digits, static_cast<double>(value));
        if (std::strtof(text, nullptr) == value) break;
    }
    std::string result = text;
    return result.find_first_of(".en") == std::string::npos ? result + ".0" : result;
}
inline std::string mvFileName(const MVFileName &v) {
    const std::string video = std::to_string(v.width) + "x" + std::to_string(v.height) + " " + std::to_string(v.fps) + "fps " +
        (v.codec == "h264" ? "H264" : "HEVC") + " " + std::to_string(v.bitrate) + "bps";
    if (v.clips) return "Combined MV - " + std::to_string(v.clips) + " clips - " + video + " - " + v.identifier.substr(0, 8) + ".mp4";
    const std::string title = mvSafeTitle(v.title), number = "MV " + std::to_string(v.live);
    if (!v.live) return (title.empty() ? "MV" : title) + " - " + video + ".mp4";
    return (title.empty() || title == number ? number : title + " - " + number) + " - Stage " + std::to_string(v.stage) +
        (v.deck == 1 ? " Original" : v.deck == 2 ? " Custom" : "") + " - " + video + " - FOV " +
        mvShortest(v.fovMinimum) + "-" + mvShortest(v.fovMaximum) + ".mp4";
}
// The name for the n-th file of the same name: "MV.mp4", "MV (2).mp4".
inline std::string mvNumberedName(const std::string &name, unsigned number) {
    if (number < 2) return name;
    const size_t dot = name.rfind('.');
    return name.substr(0, dot) + " (" + std::to_string(number) + ")" + (dot == std::string::npos ? "" : name.substr(dot));
}
}
