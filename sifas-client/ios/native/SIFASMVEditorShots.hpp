// Included inside editorPlayback. Source clip times are in the original graph's clock.
struct EditorShots {
    struct Shot { double start, end; float degrees; };
    Shot shots[8]{};
    unsigned count{};
    bool add(double start, double duration, double degrees, double length) {
        const double end = start + duration;
        if (count == 8 || !(start >= 0 && start < length && end > start && end <= length + 1 &&
                           degrees >= 1 && degrees <= 179)) return false;
        for (unsigned i = 0; i < count; ++i)
            if (start < shots[i].end && shots[i].start < end) return false;
        shots[count++] = {start, end, static_cast<float>(degrees)};
        return true;
    }
    float at(double seconds) const {
        for (unsigned i = 0; i < count; ++i)
            if (seconds >= shots[i].start && seconds < shots[i].end) return shots[i].degrees;
        return 0;
    }
};
