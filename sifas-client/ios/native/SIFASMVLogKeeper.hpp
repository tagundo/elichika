#pragma once
#include <cstdint>
#include <cstdio>
#include <cstring>
#include <ctime>
#include <mutex>
#include <string>
#include <sys/time.h>
#include <unistd.h>

// The last lines of the SIFAC renderer and the MP4 exporter. An iPhone shows
// them nowhere, so the device check puts them in its report. Fixed memory, no
// file unless a check runs. SIFASMVExportLog.h fills it from NSLog.
namespace elichika {
class LogKeeper {
public:
    static constexpr size_t width = 384;
    // The cue lines of one song would push out everything else.
    static constexpr unsigned cueLines = 120, otherLines = 240;

    void add(const char *text) {
        char line[width];
        timeval now{};
        gettimeofday(&now, nullptr);
        std::tm parts{};
        const std::time_t seconds = now.tv_sec;
        gmtime_r(&seconds, &parts);     // as the times in report.json
        const size_t head = std::strftime(line, sizeof(line), "%H:%M:%S", &parts);
        std::snprintf(line + head, sizeof(line) - head, ".%03dZ %s", int(now.tv_usec / 1000), text);
        endWhole(line);
        for (char *c = line; *c; c++) if (*c == '\n' || *c == '\r') *c = ' ';
        const bool cue = !std::strncmp(text, "[SIFAC CUE]", 11);
        const std::lock_guard<std::mutex> hold(lock_);
        Line &slot = cue ? cues_[cueCount_++ % cueLines] : others_[otherCount_++ % otherLines];
        slot.order = ++order_;
        std::memcpy(slot.text, line, sizeof(line));
        if (file_ >= 0) write(line);
    }
    // Everything kept, oldest first.
    std::string text() {
        const std::lock_guard<std::mutex> hold(lock_);
        return kept();
    }
    // During a check each line also goes to this file at once, after the kept
    // ones: what the system has taken over survives the end of the app. -1 ends it.
    void copyTo(int file) {
        const std::lock_guard<std::mutex> hold(lock_);
        file_ = file;
        if (file < 0) return;
        const std::string before = kept();
        for (size_t at = 0; at < before.size();) {
            const ssize_t n = ::write(file, before.data() + at, before.size() - at);
            if (n <= 0) return;
            at += size_t(n);
        }
    }

private:
    struct Line { uint64_t order; char text[width]; };
    Line cues_[cueLines]{}, others_[otherLines]{};
    uint64_t cueCount_ = 0, otherCount_ = 0, order_ = 0;
    int file_ = -1;
    std::mutex lock_;

    // A long line may have been cut inside a character of several bytes.
    static void endWhole(char *line) {
        const size_t size = std::strlen(line);
        size_t tail = 0;
        while (tail < 3 && tail < size && (line[size - 1 - tail] & 0xc0) == 0x80) tail++;
        if (tail == size) return;
        const auto lead = static_cast<unsigned char>(line[size - 1 - tail]);
        const size_t wanted = lead >= 0xf0 ? 3 : lead >= 0xe0 ? 2 : lead >= 0xc0 ? 1 : 0;
        if (tail < wanted) line[size - 1 - tail] = 0;
    }
    void write(const char *line) {
        char whole[width + 1];
        const int size = std::snprintf(whole, sizeof(whole), "%s\n", line);
        if (::write(file_, whole, size_t(size)) != size) file_ = -1; // full disk: the kept lines remain
    }
    std::string kept() const {
        std::string result;
        uint64_t cue = cueCount_ > cueLines ? cueCount_ - cueLines : 0, other = otherCount_ > otherLines ? otherCount_ - otherLines : 0;
        while (cue < cueCount_ || other < otherCount_) {
            const Line *a = cue < cueCount_ ? &cues_[cue % cueLines] : nullptr, *b = other < otherCount_ ? &others_[other % otherLines] : nullptr;
            const bool first = a && (!b || a->order < b->order);
            result += (first ? a : b)->text;
            result += '\n';
            first ? cue++ : other++;
        }
        return result;
    }
};
// One for all sources of the app or library.
inline LogKeeper &logKeeper() { static LogKeeper keeper; return keeper; }
}
