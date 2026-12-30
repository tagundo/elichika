#pragma once
#include "SIFASMVDeviceCheckPolicy.hpp"
#include <algorithm>
#include <array>
#include <cstdio>
#include <cstdlib>
#include <ctime>
#include <functional>
#include <initializer_list>

// What a device check keeps while it runs, how that survives the end of the
// app, and the one file it leaves. No Apple API; see SIFASMVDeviceCheckPolicy.hpp.
namespace elichika {
namespace check {

using Words = std::function<std::string(Say)>;

// Replaces each "%@" in turn.
inline std::string fill(const std::string &format, std::initializer_list<std::string> values) {
    std::string result;
    size_t at = 0;
    for (const std::string &value : values) {
        const size_t next = format.find("%@", at);
        if (next == std::string::npos) break;
        result += format.substr(at, next - at) + value;
        at = next + 2;
    }
    return result + format.substr(at);
}
inline std::string megabytes(uint64_t bytes) { return std::to_string((bytes + (1u << 19)) >> 20); }

// Privacy.

inline bool hexDigit(char c) { return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F'); }
inline bool digit(char c) { return c >= '0' && c <= '9'; }
inline char lower(char c) { return c >= 'A' && c <= 'Z' ? char(c + 32) : c; }
inline bool wordCharacter(char c) { return digit(c) || (lower(c) >= 'a' && lower(c) <= 'z'); }
inline std::string lower(std::string text) { for (char &c : text) c = lower(c); return text; }
inline bool endsWith(const std::string &text, const char *tail) {
    const size_t size = std::strlen(tail);
    return text.size() >= size && !text.compare(text.size() - size, size, tail);
}
// 8-4-4-4-12: identifiers of a device, a container or an account.
inline bool uuidAt(const std::string &text, size_t at) {
    if (text.size() - at < 36 || (at && hexDigit(text[at - 1])) || (text.size() - at > 36 && hexDigit(text[at + 36]))) return false;
    for (size_t i = 0; i < 36; i++) {
        const bool dash = i == 8 || i == 13 || i == 18 || i == 23;
        if (dash ? text[at + i] != '-' : !hexDigit(text[at + i])) return false;
    }
    return true;
}
// Alone or with a port, a path or a zone behind it.
inline bool networkAddress(std::string token) {
    token.resize(std::min(token.size(), token.find_first_of("/%")));
    unsigned colons = 0;
    bool hex = false, only = true;
    for (char c : token) { colons += c == ':'; hex |= hexDigit(c); only &= c == ':' || hexDigit(c); }
    // IPv6, also shortened, or the address of a network card.
    if (hex && only && (colons >= 3 || (colons == 2 && token.find("::") != std::string::npos))) return true;
    size_t at = 0;
    for (unsigned part = 0; part < 4; part++) {
        size_t digits = 0;
        unsigned value = 0;
        while (at < token.size() && digit(token[at]) && digits < 4) { value = value * 10 + unsigned(token[at++] - '0'); digits++; }
        if (!digits || digits > 3 || value > 255) return false;
        if (part < 3 && (at >= token.size() || token[at++] != '.')) return false;
    }
    return at == token.size() || token[at] == ':';
}
inline bool absolutePath(const std::string &token) {
    if ((token[0] == '/' && token.find('/', 1) != std::string::npos) || !token.compare(0, 2, "~/")) return true;
    for (const char *home : {"/Users/", "/home/", "/var/mobile/"}) if (token.find(home) != std::string::npos) return true;
    return false;
}
inline std::string publicToken(const std::string &token) {
    if (token.empty()) return token;
    const size_t at = token.find('@');
    if (token.find("://") != std::string::npos)
        return !token.compare(0, 4, "file") ? "<path>" : std::strcmp(serverKind(token), "this device") ? "<server>" : "<this device>";
    if (at != std::string::npos && at && token.find('.', at) != std::string::npos) return "<mail>";
    if (networkAddress(token) || endsWith(token.substr(0, token.find_first_of(":/")), ".local")) return "<address>";
    const size_t colon = token.find(':');
    if (absolutePath(token.substr(0, colon))) return "<path>";
    // Something may stand before it: "open:/Users/a/b", "tcp:10.0.0.1:80".
    if (colon != std::string::npos) return publicToken(token.substr(0, colon)) + ":" + publicToken(token.substr(colon + 1));
    std::string result;
    for (size_t i = 0; i < token.size();) {
        if (uuidAt(token, i)) { result += "<id>"; i += 36; } else result += token[i++];
    }
    return result;
}
// The number behind the words "user id", however they are written.
inline std::string withoutAccounts(const std::string &text) {
    std::string result, letters;
    size_t gap = 0;
    for (size_t at = 0; at < text.size();) {
        if (!digit(text[at])) {
            const char c = lower(text[at]);
            if (c >= 'a' && c <= 'z') { letters += c; gap = 0; } else if (++gap > 4) letters.clear();
            result += text[at++];
            continue;
        }
        const size_t from = at;
        while (at < text.size() && digit(text[at])) at++;
        const bool account = endsWith(letters, "userid") || endsWith(letters, "accountid") || endsWith(letters, "playerid");
        result += account ? "<id>" : text.substr(from, at - from);
        letters.clear();
    }
    return result;
}
// Removes what could name a person, a device or a server from a text of the
// report. names: the device's and the account's own names and the server's host.
inline std::string publicText(std::string text, std::vector<std::string> names) {
    constexpr char hidden = 0x7f;       // stands for a name until the paths around it are gone
    // A longer name can contain a shorter one: the server "hanako.example.net" of "hanako".
    std::sort(names.begin(), names.end(), [](const std::string &a, const std::string &b) { return a.size() > b.size(); });
    for (const std::string &own : names) {
        const std::string name = lower(own);
        if (name.size() < 3 || name == "mobile" || name == "root" || name == "localhost" || name == "iphone" || name == "ipad" || name == "ipod touch") continue;
        std::string plain = lower(text);
        for (size_t at = 0; (at = plain.find(name, at)) != std::string::npos;) {
            const size_t end = at + name.size();
            if ((at && wordCharacter(plain[at - 1]) && wordCharacter(name.front())) ||
                (end < plain.size() && wordCharacter(plain[end]) && wordCharacter(name.back()))) { at = end; continue; }
            text.replace(at, name.size(), 1, hidden);
            plain.replace(at++, name.size(), 1, hidden);
        }
    }
    text = withoutAccounts(text);
    std::string result, token;
    const auto flush = [&] {
        // A sentence may end right behind an address.
        std::string tail;
        while (!token.empty() && (token.back() == '.' || token.back() == ':')) { tail.insert(tail.begin(), token.back()); token.pop_back(); }
        result += publicToken(token) + tail;
        token.clear();
    };
    for (size_t at = 0; at < text.size();) {
        size_t size = static_cast<unsigned char>(text[at]) <= ' ' || std::strchr("\"'`()[]{}<>,;=|", text[at]);
        for (const char *mark : {"“", "”", "„", "‘", "’", "«", "»", "「", "」", "『", "』", "（", "）", "，", "、", "。", "：", "；"})
            if (!text.compare(at, std::strlen(mark), mark)) size = std::strlen(mark);
        if (size) { flush(); result.append(text, at, size); at += size; }
        else token += text[at++];
    }
    flush();
    for (size_t at = 0; (at = result.find(hidden, at)) != std::string::npos; at += 6) result.replace(at, 1, "<name>");
    return result;
}

// Report.

struct Round { unsigned number; bool stock; uint64_t used; };
struct Sample { double at; uint64_t used, left; unsigned step; };

struct Report {
    static constexpr size_t sampleLimit = 1200;
    double started = 0, saved = 0, ended = 0; // seconds since 1970; ended: 0 until the check is over
    int offset = 0;                 // seconds that the player's clock is ahead of UTC
    bool mac = false;
    unsigned step = Information;
    StepRecord steps[StepCount];
    std::vector<std::pair<std::string, std::string>> facts;
    std::vector<Round> rounds;
    std::vector<Sample> samples;
    std::vector<std::string> pictures;
    Sample last{};
    uint64_t peak = 0, least = 0;
    // The most that the app has used since its start, as the system itself keeps
    // it: at the start of the check and now. 0 when the system does not say.
    uint64_t systemStart = 0, systemPeak = 0;
    unsigned stride = 1, skipped = 0;
    double writtenAt = 0;
    uint64_t writtenUsed = 0;

    void fact(const std::string &name, const std::string &value) {
        for (auto &row : facts) if (row.first == name) { row.second = value; return; }
        facts.push_back({name, value});
    }
    std::string fact(const std::string &name) const {
        for (const auto &row : facts) if (row.first == name) return row.second;
        return {};
    }
    // left: 0 when nothing sets a limit or it cannot be read. system: see systemPeak.
    void memory(double date, uint64_t used, uint64_t left, uint64_t system = 0) {
        last = {date, used, left, step};
        // It has risen, so there was a peak between this sample and the one before.
        const uint64_t most = systemStart && system > systemPeak && system > used ? system : used;
        if (!systemStart) systemStart = system;
        if (system > systemPeak) systemPeak = system;
        const auto keep = [&](uint64_t &high, uint64_t &low) {
            if (most > high) high = most;
            if (left && (!low || left < low)) low = left;
        };
        keep(peak, least);
        if (step < StepCount) keep(steps[step].peak, steps[step].least);
        // Switching apps is a step inside the MP4 step.
        if (steps[Switch].result == Result::Running) keep(steps[Switch].peak, steps[Switch].least);
        if (skipped++ % stride) return;
        samples.push_back(last);
        if (samples.size() < sampleLimit) return;
        // A very long check keeps every second sample, then every fourth.
        std::vector<Sample> half;
        for (size_t i = 0; i < samples.size(); i += 2) half.push_back(samples[i]);
        samples.swap(half);
        stride *= 2; skipped = 1;
    }
    // Whether the state file is written after this sample: every 5 seconds, and
    // at once when memory has moved a lot, because iOS may end the app right then.
    bool due() {
        const uint64_t moved = last.used > writtenUsed ? last.used - writtenUsed : writtenUsed - last.used;
        if (last.at - writtenAt < 5 && last.at >= writtenAt && moved < 64u << 20) return false;
        writtenAt = last.at; writtenUsed = last.used;
        return true;
    }
    // The app ended while the check was running. The step stays unjudged.
    void close() {
        for (StepRecord &record : steps) {
            if (record.result != Result::Running && record.result != Result::Waiting) continue;
            record.reason = record.result == Result::Running ? Say::AppEnded : Say::NotReached;
            if (record.result == Result::Running) record.end = saved;
            record.result = Result::Skipped;
        }
    }
};

// State file.

// One row per line, fields separated by tabs. The last row shows that the file is
// whole. Another version of the app may read it, so results and texts go by name.
inline std::string escaped(const std::string &text) {
    std::string result;
    for (char c : text) {
        if (c == '\\') result += "\\\\";
        else if (c == '\n') result += "\\n";
        else if (c == '\t') result += "\\t";
        else result += c;
    }
    return result;
}
inline std::string plain(const std::string &text) {
    std::string result;
    for (size_t i = 0; i < text.size(); i++) {
        if (text[i] != '\\' || i + 1 == text.size()) { result += text[i]; continue; }
        const char c = text[++i];
        result += c == 'n' ? '\n' : c == 't' ? '\t' : c;
    }
    return result;
}
template <class List> int indexOf(const List &list, const std::string &text) {
    int at = 0;
    for (const char *entry : list) { if (text == entry) return at; at++; }
    return -1;
}
inline std::string number(double value) { char text[40]; std::snprintf(text, sizeof(text), "%.3f", value); return text; }

inline std::string state(const Report &report) {
    std::string out;
    const auto row = [&](std::initializer_list<std::string> fields) {
        bool first = true;
        for (const std::string &field : fields) { if (!first) out += '\t'; first = false; out += escaped(field); }
        out += '\n';
    };
    const auto n = [](uint64_t value) { return std::to_string(value); };
    row({"device-check", "2"});
    for (const char *step : stepNames) row({"step-name", step});
    row({"time", number(report.started), number(report.saved), number(report.ended), std::to_string(report.offset)});
    row({"step", n(report.step), n(report.mac)});
    row({"memory", n(report.peak), n(report.least), n(report.stride), number(report.last.at), n(report.last.used), n(report.last.left), n(report.last.step),
         n(report.systemStart), n(report.systemPeak)});
    for (unsigned i = 0; i < StepCount; i++) {
        const StepRecord &s = report.steps[i];
        row({"result", n(i), resultNames[static_cast<unsigned>(s.result)], name(s.reason), number(s.start), number(s.end),
             n(s.peak), n(s.least), n(s.warnings), s.detail});
    }
    for (const auto &fact : report.facts) row({"fact", fact.first, fact.second});
    for (const Round &r : report.rounds) row({"round", n(r.number), n(r.stock), n(r.used)});
    for (const Sample &s : report.samples) row({"sample", number(s.at), n(s.used), n(s.left), n(s.step)});
    for (const std::string &picture : report.pictures) row({"picture", picture});
    row({"end"});
    return out;
}
inline bool readState(const std::string &text, Report &report) {
    report = {};
    bool head = false, end = false;
    unsigned names = 0;             // the steps have to be the same ones in the same order
    for (size_t at = 0; at < text.size();) {
        size_t stop = text.find('\n', at);
        if (stop == std::string::npos || end) return false;
        std::vector<std::string> f;
        const std::string line = text.substr(at, stop - at);
        at = stop + 1;
        for (size_t from = 0;;) {
            const size_t tab = line.find('\t', from);
            f.push_back(plain(line.substr(from, tab == std::string::npos ? tab : tab - from)));
            if (tab == std::string::npos) break;
            from = tab + 1;
        }
        const auto n = [&](size_t i) { return static_cast<uint64_t>(std::strtoull(f[i].c_str(), nullptr, 10)); };
        const auto d = [&](size_t i) { return std::strtod(f[i].c_str(), nullptr); };
        if (!head) {
            if (f.size() != 2 || f[0] != "device-check" || f[1] != "2") return false;
            head = true;
        } else if (f[0] == "step-name" && f.size() == 2) { if (names >= StepCount || f[1] != stepNames[names++]) return false; }
        else if (f[0] == "time" && f.size() == 5) { report.started = d(1); report.saved = d(2); report.ended = d(3); report.offset = std::atoi(f[4].c_str()); }
        else if (f[0] == "step" && f.size() == 3) { report.step = unsigned(n(1)); report.mac = n(2); if (report.step > StepCount) return false; }
        else if (f[0] == "memory" && f.size() == 10) {
            report.peak = n(1); report.least = n(2); report.stride = unsigned(n(3)); report.last = {d(4), n(5), n(6), unsigned(n(7))};
            report.systemStart = n(8); report.systemPeak = n(9);
            if (!report.stride) return false;
        } else if (f[0] == "result" && f.size() == 10) {
            const int result = indexOf(resultNames, f[2]), reason = indexOf(sayNames, f[3]);
            if (n(1) >= StepCount || result < 0 || reason < 0) return false;
            report.steps[n(1)] = {static_cast<Result>(result), static_cast<Say>(reason), f[9], d(4), d(5), n(6), n(7), unsigned(n(8))};
        } else if (f[0] == "fact" && f.size() == 3) report.facts.push_back({f[1], f[2]});
        else if (f[0] == "round" && f.size() == 4) report.rounds.push_back({unsigned(n(1)), n(2) != 0, n(3)});
        else if (f[0] == "sample" && f.size() == 5) report.samples.push_back({d(1), n(2), n(3), unsigned(n(4))});
        else if (f[0] == "picture" && f.size() == 2) report.pictures.push_back(f[1]);
        else if (f[0] == "end") end = true;
        else return false;
    }
    return end && names == StepCount;
}

// Texts.

// The list on the screen and the text file: one line per step, then the memory.
inline std::vector<std::string> summary(const Report &report, const Words &say) {
    std::vector<std::string> lines;
    bool failed = false, cancelled = false, open = false;
    for (const StepRecord &s : report.steps) {
        failed |= s.result == Result::Failed; cancelled |= s.reason == Say::Cancelled;
        open |= s.result == Result::Skipped && s.reason != Say::SwitchOnMac;
    }
    if (!(report.ended > 0)) {
        const unsigned at = report.step < StepCount ? report.step : StepCount - 1;
        lines.push_back(fill(say(Say::Stopped), {std::to_string(at + 1), std::to_string(StepCount), say(stepTitles[at])}));
        lines.push_back(report.last.left ? fill(say(Say::StoppedMemory), {megabytes(report.last.used), megabytes(report.last.left)})
                                         : fill(say(Say::StoppedMemoryMac), {megabytes(report.last.used)}));
        lines.push_back(say(Say::StoppedUnknown));
    } else lines.push_back(say(failed ? Say::SomeFailed : cancelled ? Say::Cancelled : open ? Say::SomeOpen : Say::AllPassed));
    lines.push_back({});
    for (unsigned i = 0; i < StepCount; i++) {
        const StepRecord &s = report.steps[i];
        std::string line = std::to_string(i + 1) + ". " + say(stepTitles[i]) + ": " +
            say(s.result == Result::Passed ? Say::Passed : s.result == Result::Failed ? Say::Failed : Say::NotChecked);
        if (i == Playback && !report.fact("playback.fps").empty())
            line += " · " + fill(say(Say::PlaybackNumbers), {report.fact("playback.fps"), report.fact("playback.longest_ms")});
        if (s.reason != Say::None) line += " · " + say(s.reason);
        if (!s.detail.empty()) line += " (" + s.detail + ")";
        for (char &c : line) if (c == '\n') c = ' ';
        lines.push_back(line);
    }
    lines.push_back({});
    if (report.peak) lines.push_back(report.least ? fill(say(Say::PeakMemory), {megabytes(report.peak), megabytes(report.least)})
                                                 : fill(say(Say::PeakMemoryMac), {megabytes(report.peak)}));
    if (!report.rounds.empty()) {
        std::string used;
        for (const Round &r : report.rounds) used += (used.empty() ? "" : r.stock ? " / " : " → ") + megabytes(r.used);
        lines.push_back(fill(say(Say::MemoryRounds), {used}));
    }
    if (!report.fact("mp4.place").empty()) lines.push_back(fill(say(Say::MP4Place), {report.fact("mp4.place")}));
    return lines;
}
inline std::string date(double seconds, const char *format = "%Y-%m-%dT%H:%M:%SZ") {
    const std::time_t time = static_cast<std::time_t>(seconds);
    std::tm parts{};
    char text[40];
    gmtime_r(&time, &parts);
    return std::string(text, std::strftime(text, sizeof(text), format, &parts));
}
// On the player's own clock: "2026-12-22 14:30:12 (UTC+09:00)".
inline std::string localDate(const Report &report) {
    const int minutes = std::abs(report.offset) / 60;
    char zone[24];
    std::snprintf(zone, sizeof(zone), " (UTC%c%02d:%02d)", report.offset < 0 ? '-' : '+', minutes / 60 % 100, minutes % 60);
    return date(report.started + report.offset, "%Y-%m-%d %H:%M:%S") + zone;
}
inline std::string textReport(const Report &report, const Words &say, const std::vector<std::string> &names) {
    std::string text = say(Say::Title) + " · " + localDate(report) + "\n";
    for (const char *name : {"app.build", "app.product", "app.install", "device.model", "device.system"}) {
        const std::string value = report.fact(name);
        if (value.empty()) continue;
        text += (std::strcmp(name, "app.install") ? value : say(value == "ordinary" ? Say::InstalledOrdinary : Say::InstalledLiveContainer)) + "\n";
    }
    text += "\n";
    for (const std::string &line : summary(report, say)) text += line + "\n";
    return publicText(text, names);
}

inline std::string jsonString(const std::string &text) {
    std::string result = "\"";
    for (char c : text) {
        if (c == '"' || c == '\\') { result += '\\'; result += c; }
        else if (static_cast<unsigned char>(c) < ' ') { char code[8]; std::snprintf(code, sizeof(code), "\\u%04x", c); result += code; }
        else result += c;
    }
    return result + "\"";
}
inline std::string jsonReport(const Report &report, const std::vector<std::string> &names) {
    const auto text = [&](const std::string &value) { return jsonString(publicText(value, names)); };
    const auto at = [&](double value) { return value > 0 ? number(value - report.started) : std::string("null"); };
    const auto left = [](uint64_t value) { return value ? std::to_string(value) : std::string("null"); };
    const auto step = [](unsigned value) { return jsonString(value < StepCount ? stepNames[value] : "report"); };
    std::string out = "{\n\"schema\": 2,\n\"finished\": " + std::string(report.ended > 0 ? "true" : "false") +
        ",\n\"started\": " + jsonString(date(report.started)) + ",\n\"utc_offset_minutes\": " + std::to_string(report.offset / 60) + ",\n\"seconds\": " + at(report.ended > 0 ? report.ended : report.saved) +
        ",\n\"last_step\": " + step(report.step) + ",\n\"steps\": [";
    for (unsigned i = 0; i < StepCount; i++) {
        const StepRecord &s = report.steps[i];
        out += std::string(i ? "," : "") + "\n {\"step\": " + jsonString(stepNames[i]) + ", \"result\": " + jsonString(resultNames[static_cast<unsigned>(s.result)]) +
            ", \"reason\": " + (s.reason == Say::None ? "null" : jsonString(name(s.reason))) + ", \"detail\": " + text(s.detail) +
            ", \"start\": " + at(s.start) + ", \"end\": " + at(s.end) + ", \"peak_bytes\": " + left(s.peak) +
            ", \"least_left_bytes\": " + left(s.least) + ", \"memory_warnings\": " + std::to_string(s.warnings) + "}";
    }
    out += "\n],\n\"facts\": {";
    bool first = true;
    for (const auto &fact : report.facts) { out += std::string(first ? "" : ",") + "\n " + jsonString(fact.first) + ": " + text(fact.second); first = false; }
    out += "\n},\n\"memory\": {\"peak_bytes\": " + left(report.peak) + ", \"least_left_bytes\": " + left(report.least) +
        ", \"limit_known\": " + (report.least ? "true" : "false") +
        ",\n \"seconds_between_samples\": 1, \"system_peak_bytes\": {\"start\": " + left(report.systemStart) + ", \"end\": " + left(report.systemPeak) + "}" +
        ",\n \"last\": {\"second\": " + at(report.last.at) + ", \"bytes\": " +
        std::to_string(report.last.used) + ", \"left_bytes\": " + left(report.last.left) + ", \"step\": " + step(report.last.step) + "},\n \"rounds\": [";
    first = true;
    for (const Round &r : report.rounds) {
        out += std::string(first ? "" : ", ") + "{\"round\": " + std::to_string(r.number) + ", \"mv\": " + (r.stock ? "\"stock\"" : "\"first\"") +
            ", \"bytes\": " + std::to_string(r.used) + "}";
        first = false;
    }
    out += "],\n \"samples\": [";
    first = true;
    for (const Sample &s : report.samples) {
        out += std::string(first ? "" : ", ") + "[" + at(s.at) + ", " + std::to_string(s.used) + ", " + left(s.left) + ", " + std::to_string(s.step + 1) + "]";
        first = false;
    }
    out += "]},\n\"pictures\": [";
    first = true;
    for (const std::string &picture : report.pictures) { out += (first ? "" : ", ") + jsonString(picture); first = false; }
    return out + "]\n}\n";
}

// Zip.

struct File { std::string name, data; };
// read gives a picture's bytes, or nothing when it is gone: the end of the app may
// have cut off the clearing of a check whose report is already there.
inline std::vector<File> reportFiles(const Report &report, const Words &say, const std::vector<std::string> &names, const std::string &log,
                                     const std::function<std::string(const std::string &)> &read) {
    std::vector<File> files = {{"report.txt", textReport(report, say, names)}, {"report.json", jsonReport(report, names)}, {"log.txt", publicText(log, names)}};
    for (const std::string &picture : report.pictures) if (std::string data = read(picture); !data.empty()) files.push_back({picture, std::move(data)});
    return files;
}
// Stored files only: the pictures are JPEG and the texts are small.
inline std::string zip(const std::vector<File> &files, double seconds) {
    static const auto table = [] {
        std::array<uint32_t, 256> values{};
        for (uint32_t i = 0; i < 256; i++) {
            uint32_t c = i;
            for (int bit = 0; bit < 8; bit++) c = c & 1 ? 0xedb88320u ^ (c >> 1) : c >> 1;
            values[i] = c;
        }
        return values;
    }();
    const std::time_t time = static_cast<std::time_t>(seconds);
    std::tm t{};
    gmtime_r(&time, &t);
    const uint32_t stamp = uint32_t(t.tm_year < 80 ? 0 : t.tm_year - 80) << 25 | uint32_t(t.tm_mon + 1) << 21 | uint32_t(t.tm_mday) << 16 |
        uint32_t(t.tm_hour) << 11 | uint32_t(t.tm_min) << 5 | uint32_t(t.tm_sec) / 2;
    std::string body, index;
    const auto put = [](std::string &out, uint32_t value, int bytes) { while (bytes--) { out += char(value & 255); value >>= 8; } };
    for (const File &file : files) {
        uint32_t crc = ~0u;
        for (char c : file.data) crc = table[(crc ^ uint8_t(c)) & 255] ^ (crc >> 8);
        std::string head;
        put(head, 20, 2); put(head, 0x800, 2); put(head, 0, 2); put(head, stamp, 4); // version, UTF-8 names, stored
        put(head, ~crc, 4); put(head, uint32_t(file.data.size()), 4); put(head, uint32_t(file.data.size()), 4);
        put(head, uint32_t(file.name.size()), 2); put(head, 0, 2);
        put(index, 0x02014b50, 4); put(index, 20, 2); index += head;
        put(index, 0, 2); put(index, 0, 2); put(index, 0, 2); put(index, 0, 4); put(index, uint32_t(body.size()), 4); index += file.name;
        put(body, 0x04034b50, 4); body += head + file.name + file.data;
    }
    std::string out = body + index;
    put(out, 0x06054b50, 4); put(out, 0, 4); put(out, uint32_t(files.size()), 2); put(out, uint32_t(files.size()), 2);
    put(out, uint32_t(index.size()), 4); put(out, uint32_t(body.size()), 4); put(out, 0, 2);
    return out;
}
}
}
