#pragma once
#include <cstdint>
#include <cstdlib>
#include <cstring>
#include <string>
#include <utility>
#include <vector>

// The device check without any Apple API: its steps, their time limits and what
// each of them decides. SIFASMVDeviceCheck.mm reads the game into a World twice
// a second, carries out the order it gets back and shows the texts.
// SIFASMVDeviceCheckReport.hpp keeps and writes what came out.
namespace elichika {
namespace check {

enum Step : unsigned { Information, LoadedMV, Playback, MP4, Switch, Stock, Repeat, StepCount };
constexpr const char *stepNames[] = {"information", "loaded-mv", "playback", "mp4", "app-switch", "stock-mv", "repeat"};
enum class Result : unsigned { Waiting, Running, Passed, Failed, Skipped, Count };
constexpr const char *resultNames[] = {"waiting", "running", "passed", "failed", "not-checked"};

// Every text of the check. SIFASMVDeviceCheck.mm holds them in all languages;
// report.json names a reason by its identifier here.
#define SIFAS_CHECK_TEXTS(X) \
    X(None) X(Title) X(Start) X(Close) X(Cancel) X(Share) X(ShareLast) \
    X(StepInformation) X(StepLoadedMV) X(StepPlayback) X(StepMP4) X(StepSwitch) X(StepStock) X(StepRepeat) \
    X(Passed) X(Failed) X(NotChecked) \
    X(IntroWhat) X(IntroSwitch) X(IntroStock) X(IntroEnd) X(IntroMac) \
    X(NoMV) X(OrdinaryMV) X(ReopenMV) \
    X(Working) X(AskSwitch) X(SwitchThanks) X(AskStock) X(AskStockStage) X(CancelWaits) X(Finishing) \
    X(AllPassed) X(SomeOpen) X(SomeFailed) X(Stopped) X(StoppedMemory) X(StoppedMemoryMac) X(StoppedUnknown) X(StoppedUnreadable) \
    X(InstalledOrdinary) X(InstalledLiveContainer) \
    X(PeakMemory) X(PeakMemoryMac) X(MemoryRounds) X(PlaybackNumbers) X(MP4Place) X(ReportPlace) X(ReportFailed) \
    X(BindingsRejected) X(NeedsBindings) X(NeedsMV) X(MVNotReady) X(NoRenderer) X(NotBound) X(StateUnknown) \
    X(MVDidNotOpen) X(SongDidNotMove) X(EffectsStopped) X(TooFewFrames) \
    X(ExportFailed) X(TookTooLong) X(NotRestored) X(MP4Effects) X(PicturesMissing) X(PicturesEmpty) X(PicturesFrozen) X(PictureEmpty) \
    X(SwitchOnMac) X(SwitchNotDone) X(SwitchNoMP4) X(SwitchDidNotContinue) X(SwitchRestarted) \
    X(StockNotOpened) X(StockOnStage) X(SIFACRemained) X(OnlyFirst) X(NoMVOpen) X(NeedsRestart) \
    X(Cancelled) X(AppEnded) X(NotReached)
enum class Say : unsigned {
#define X(name) name,
    SIFAS_CHECK_TEXTS(X)
#undef X
    Count
};
constexpr const char *sayNames[] = {
#define X(name) #name,
    SIFAS_CHECK_TEXTS(X)
#undef X
};
inline const char *name(Say say) { return sayNames[static_cast<unsigned>(say)]; }
constexpr Say stepTitles[] = {Say::StepInformation, Say::StepLoadedMV, Say::StepPlayback, Say::StepMP4,
                              Say::StepSwitch, Say::StepStock, Say::StepRepeat};

// Seconds. Every wait ends, and its reason is the text of the step's result.
// Only time in which the app is on the screen counts.
constexpr double informationLimit = 20;   // file hashes and free space
constexpr double readLimit = 30;          // the game finishes loading an MV that is already open
constexpr double bindLimit = 40;          // the stage shaders load with the first SIFAC song
constexpr double openLimit = 150;         // the queue navigation itself gives up after 120 s
constexpr double stillLimit = 8;          // the song position does not move
constexpr double pauseLimit = 1;          // no longer a repeated reading: what was measured does not count
constexpr double exportLimit = 600;       // 900 frames; the exporter ends a stall itself after 45 s
constexpr double pictureLimit = 60;
constexpr double stockLimit = 300;        // the player finds and opens an MV
constexpr double stopLimit = 60;          // a cancelled export restores its scene
constexpr double playbackSeconds = 20, stockSeconds = 10, repeatSeconds = 5;
constexpr unsigned exportSeconds = 30, rounds = 3;
constexpr uint64_t playbackFrames = 40;   // two a second; with fewer the MV was not really shown

struct StepRecord {
    Result result = Result::Waiting;
    Say reason = Say::None;
    std::string detail;             // technical, as the game or the loader said it
    double start = 0, end = 0;      // seconds since 1970
    uint64_t peak = 0, least = 0;   // bytes in use, and the least that was left (0: unknown)
    unsigned warnings = 0;          // iOS memory warnings
};

// The loaded MV as the existing bindings report it.
struct Scene {
    bool loaded = false;            // the song and its whole selection could be read
    uint32_t load = 0;              // another number for every loaded MV
    int32_t position = 0, length = 0; // milliseconds
    bool known = false;             // the rest could be read; otherwise it proves nothing
    bool sifacSong = false, sifacStage = false;
    bool sifacBound = false;        // effects and stage of this song are running
    bool sifacActive = false;       // anything of SIFAC is still bound
    std::string detail;             // why it could not be read, or what the SIFAC loader says
};
enum class Job : unsigned { None, Running, Done, Failed };
struct World {
    double now = 0;                 // seconds, only moves forward
    double date = 0;                // seconds since 1970
    bool working = true;            // the app is on the screen, or it runs on a Mac
    bool mac = false, renderer = true;
    bool informed = false, accepted = false; // step 1: collected, and the bindings took the game
    Scene scene;
    Job opening = Job::None, exporting = Job::None, pictures = Job::None;
    uint64_t frames = 0;            // since Order::Measure
    bool rendering = false;         // the MP4 is being written
    bool restored = true;           // the exporter put the MV back as it was
    bool quarantined = false;       // it could not, and the game takes no MV from us until it is restarted
    bool closedAway = false;        // the exporter closed the MP4 because the app stayed away
    std::string mp4Problem;         // the SIFAC effects that the finished MP4 lacks, as the renderer says it
    Say pictured = Say::None;       // judgePictures of the finished MP4
    unsigned departures = 0;        // how often the app has left the screen while rendering
    unsigned absences = 0;          // and at any time, also when no tick saw it
    std::string detail;             // why the last job failed, or the bindings refused the game
};
enum class Order : unsigned {
    None, OpenFirst, OpenStock,     // through the export queue's navigation
    KeepFirst, KeepStock,           // remember the selection that is loaded now
    Measure, Measured,              // start and end the frame meter
    Export, Stop,                   // Stop: cancel the check's own export
    Pictures, Round, Finish
};

// The loaded MV before the check starts, as SIFASMVBindingsQueueSelectionChecked
// and the SIFAC state give it.
struct Candidate {
    bool selected = false, transient = false; // it can be opened again; it cannot yet
    std::string check;              // what stood in the way
    bool known = false, song = false; // the game's own state, also while the MV still loads
    int32_t live = 0;
};
// Why the check cannot start with it, or None. The form asks before it offers
// Start, and Start asks again, because the form may have been open for long.
inline Say refusal(const Candidate &mv) {
    // The queue navigation, also one that a cancelled check left to finish.
    if (mv.check == "navigation.busy") return Say::NoMV;
    if (mv.selected || mv.transient) {
        if (mv.known && mv.live) return mv.song ? Say::None : Say::OrdinaryMV;
        return mv.selected ? Say::None : Say::NoMV;
    }
    if (!mv.check.compare(0, 9, "director.")) return Say::NoMV;
    // An opening that was given up half-way. Only the player can clear it.
    if (mv.check == "navigation.override-unconfirmed") return Say::ReopenMV;
    return Say::None;               // anything else is a finding and belongs in the report
}

// A stretch of playback in which the song moves on. Another MV starts it again.
struct Stretch {
    enum class State : unsigned { Waiting, Playing, Done, Stuck };
    double need = 0, played = 0, still = 0;
    uint32_t load = 0;
    int32_t position = -1;
    void reset(double seconds) { *this = {}; need = seconds; }
    void interrupt() { played = still = 0; position = -1; }
    State update(const Scene &scene, double passed) {
        if (scene.loaded && scene.load != load) { load = scene.load; position = -1; played = 0; }
        // The song has to last until the end of the stretch.
        const bool shortSong = scene.loaded && played == 0 && scene.length - scene.position < need * 1000 + 3000;
        if (!scene.loaded || shortSong || position < 0 || scene.position <= position) {
            still += passed;
            // A pause or a jump back starts the measurement again, a repeated reading does not.
            if (still > pauseLimit || (scene.loaded && scene.position < position)) played = 0;
        } else {
            still = 0;
            played += passed;
        }
        position = scene.loaded ? scene.position : -1;
        if (played >= need) return State::Done;
        if (shortSong || still >= stillLimit) return State::Stuck;
        return played > 0 ? State::Playing : State::Waiting;
    }
};

class Machine {
public:
    using Steps = StepRecord (&)[StepCount];

    // One order at most. Results go into the step records right away.
    Order tick(const World &w, Steps steps) {
        double passed = last_ > 0 && w.now > last_ ? w.now - last_ : 0;
        last_ = w.now;
        if (passed > 2) passed = 2;         // the app was suspended or the game loaded in one long frame
        if (finished_) return Order::None;
        if (cancelled_) return stopping(w, w.working ? passed : 0, steps);
        if (!w.working || w.absences != absences_) {
            // The game pauses an MV when the app leaves the screen, so it may be opened once more.
            if (!away_ && step_ != MP4 && phase_ > Open && forgiven_ < 5) { extra_++; forgiven_++; }
            stretch_.interrupt(); measuring_ = false; // an absence is no part of the playback
            away_ = !w.working; absences_ = w.absences;
            if (away_) return Order::None;  // nothing is opened or judged while the app is away
        }
        away_ = false;
        waited_ += passed;
        switch (step_) {
        case Information:
            begin(Information, w, steps);
            if (w.informed) {
                if (w.accepted) return next(Result::Passed, Say::None, w, steps);
                end(Information, Result::Failed, Say::BindingsRejected, w, steps);
                skipFrom(LoadedMV, Say::NeedsBindings, steps);
                return finish();
            }
            return waited_ < informationLimit ? Order::None : next(Result::Failed, Say::TookTooLong, w, steps);
        case LoadedMV: return loaded(w, steps);
        case Playback: return playback(w, passed, steps);
        case MP4: case Switch: return mp4(w, steps);
        case Stock: return stock(w, passed, steps);
        case Repeat: return repeat(w, passed, steps);
        default: return finish();
        }
    }
    void cancel() { cancelled_ = true; }
    bool finished() const { return finished_; }
    // For Order::Round: which round has just ended, and with which MV.
    unsigned endedRound() const { return endedRound_; }
    bool endedWithStock() const { return endedStock_; }
    // The step whose memory and progress is shown now.
    Step step() const { return step_ < StepCount ? step_ : Repeat; }
    // What the player should read now.
    Say prompt(const World &w) const {
        if (finished_ || cancelled_) return !finished_ && w.opening == Job::Running ? Say::CancelWaits : Say::Finishing;
        if (step_ == MP4 && w.rendering && !w.mac && !restarted_)
            return w.departures > departures_ ? Say::SwitchThanks : Say::AskSwitch;
        if (step_ == Stock && phase_ == Waiting) return onStage(w.scene) ? Say::AskStockStage : Say::AskStock;
        return Say::Working;
    }
    // The player has to reach the game itself.
    bool needsGame() const { return !finished_ && !cancelled_ && step_ == Stock && phase_ == Waiting; }

private:
    enum Phase : unsigned { Start, Waiting, Open, Opening, Settling, Playing, Exporting, Ending, Looking };
    enum class Play : unsigned { Going, Done, Failed };
    Step step_ = Information;
    Phase phase_ = Start;
    double last_ = 0, waited_ = 0;
    bool finished_ = false, cancelled_ = false, stopped_ = false;
    bool haveFirst_ = false, haveStock_ = false, bound_ = false, restarted_ = false, measuring_ = false, left_ = false;
    bool away_ = false, stageSeen_ = false, opened_ = false;
    unsigned opens_ = 0, extra_ = 0, forgiven_ = 0, departures_ = 0, absences_ = 0, round_ = 1, endedRound_ = 0;
    bool second_ = false, endedStock_ = false; // the ordinary MV of a round
    bool lost_ = false;             // the SIFAC effects of the first MV were gone during this step
    std::string lostDetail_;
    Stretch stretch_;
    Say why_ = Say::None;

    void go(Phase phase) { phase_ = phase; waited_ = 0; }
    static void begin(Step step, const World &w, Steps steps) {
        if (steps[step].result != Result::Waiting) return;
        steps[step].result = Result::Running;
        steps[step].start = w.date;
    }
    static bool onStage(const Scene &scene) { return scene.loaded && scene.known && !scene.sifacSong && scene.sifacStage; }
    void watchEffects(const Scene &scene) {
        if (!bound_ || lost_ || !scene.known || scene.sifacBound) return;
        lost_ = true; lostDetail_ = scene.detail;
    }
    void end(Step step, Result result, Say reason, const World &w, Steps steps) const {
        StepRecord &record = steps[step];
        if (!(record.start > 0)) record.start = w.date;
        record.result = result; record.reason = reason; record.end = w.date;
        switch (reason) {
        case Say::BindingsRejected: case Say::MVDidNotOpen: case Say::ExportFailed: case Say::PicturesMissing:
        case Say::SwitchDidNotContinue: record.detail = w.detail; break;
        case Say::EffectsStopped: record.detail = lostDetail_; break;
        case Say::MP4Effects: record.detail = w.mp4Problem.empty() ? lostDetail_ : w.mp4Problem; break;
        case Say::MVNotReady: case Say::NotBound: case Say::StockNotOpened: case Say::SIFACRemained:
            record.detail = w.scene.detail; break;
        default: record.detail.clear();
        }
    }
    static void skipFrom(unsigned first, Say reason, Steps steps) {
        for (unsigned step = first; step < StepCount; step++)
            if (steps[step].result == Result::Waiting) { steps[step].result = Result::Skipped; steps[step].reason = reason; }
    }
    Order finish() { finished_ = true; return Order::Finish; }
    // Ends this step and starts the next one at the following tick.
    Order next(Result result, Say reason, const World &w, Steps steps) {
        end(step_, result, reason, w, steps);
        step_ = static_cast<Step>(step_ + 1);
        if (step_ == Switch) step_ = Stock;     // it runs inside the MP4 step
        opens_ = extra_ = 0; stretch_ = {}; lost_ = false; go(Start);
        return Order::None;
    }
    // Without the first MV there is nothing to do for any other step.
    Order giveUp(Result result, Say reason, const World &w, Steps steps) {
        end(LoadedMV, result, reason, w, steps);
        skipFrom(Playback, Say::NeedsMV, steps);
        return finish();
    }
    Order stopping(const World &w, double passed, Steps steps) {
        if (!stopped_) {
            stopped_ = true; waited_ = 0;
            for (unsigned step = 0; step < StepCount; step++)
                if (steps[step].result == Result::Running) end(static_cast<Step>(step), Result::Skipped, Say::Cancelled, w, steps);
            skipFrom(0, Say::Cancelled, steps);
            // An export of the player's own is none of our business.
            return w.exporting == Job::Running ? Order::Stop : Order::None;
        }
        // An MV that is opening gets its time too: given up half-way, the queue
        // could not use it, and neither could the next check.
        waited_ += passed;
        const bool busy = w.exporting == Job::Running || w.opening == Job::Running || w.pictures == Job::Running;
        return busy && waited_ < stopLimit ? Order::None : finish();
    }

    Order loaded(const World &w, Steps steps) {
        begin(LoadedMV, w, steps);
        // It was still loading when the check started.
        if (w.scene.loaded && w.scene.known && !w.scene.sifacSong) return giveUp(Result::Skipped, Say::OrdinaryMV, w, steps);
        if (phase_ == Start) {
            if (!w.scene.loaded) return waited_ < readLimit ? Order::None : giveUp(Result::Failed, Say::MVNotReady, w, steps);
            haveFirst_ = true; go(Waiting);
            return Order::KeepFirst;
        }
        if (!w.renderer) return next(Result::Failed, Say::NoRenderer, w, steps);
        if (w.scene.loaded && w.scene.sifacBound) { bound_ = true; return next(Result::Passed, Say::None, w, steps); }
        return waited_ < bindLimit ? Order::None : next(Result::Failed, w.scene.known ? Say::NotBound : Say::StateUnknown, w, steps);
    }

    // Lets one of the two MVs play for a while and opens it (again) when that is
    // needed: the song is too short from here, paused, or gone.
    Play play(const World &w, double passed, bool first, double seconds, unsigned opens, Order &order) {
        switch (phase_) {
        case Open:
            if (opens_ >= opens + extra_) return Play::Failed; // why_ is set by what sent us here
            if (waited_ < 1) return Play::Going;
            opens_++; go(Opening);
            order = first ? Order::OpenFirst : Order::OpenStock;
            return Play::Going;
        case Opening:
            if (w.opening == Job::Done) { opened_ = true; go(Settling); }
            else if (w.opening == Job::Failed || waited_ >= openLimit) { why_ = Say::MVDidNotOpen; go(Open); }
            return Play::Going;
        case Settling:
            if (w.scene.loaded && (!first || !bound_ || w.scene.sifacBound)) { stretch_.reset(seconds); go(Playing); }
            else if (waited_ >= bindLimit) { why_ = w.scene.loaded ? Say::NotBound : Say::MVNotReady; go(Open); }
            return Play::Going;
        default: break;
        }
        const double before = stretch_.played;
        const Stretch::State state = stretch_.update(w.scene, passed);
        const bool late = waited_ >= 3 * seconds + 30;
        if (first && w.scene.loaded) watchEffects(w.scene);
        // A song that jumps back again and again would never fill the stretch.
        switch (state != Stretch::State::Done && late ? Stretch::State::Stuck : state) {
        case Stretch::State::Done:
            if (!w.scene.known) {           // nothing can be said about the effects yet
                if (!late) return Play::Going;
                why_ = Say::StateUnknown; return Play::Failed;
            }
            if (lost_) { why_ = Say::EffectsStopped; return Play::Failed; }
            return Play::Done;
        case Stretch::State::Stuck: why_ = Say::SongDidNotMove; go(Open); return Play::Going;
        case Stretch::State::Playing:
            if (stretch_.played < before || before == 0) measuring_ = false;
            return Play::Going;
        case Stretch::State::Waiting: measuring_ = false; return Play::Going;
        }
        return Play::Going;
    }

    Order playback(const World &w, double passed, Steps steps) {
        if (!haveFirst_) return next(Result::Skipped, Say::NeedsMV, w, steps);
        begin(Playback, w, steps);
        if (phase_ == Start) { stretch_.reset(playbackSeconds); go(Playing); }
        Order order = Order::None;
        const Play state = play(w, passed, true, playbackSeconds, 2, order);
        if (state != Play::Going) {
            const bool measured = phase_ == Playing, shown = w.frames >= playbackFrames;
            if (state == Play::Failed) next(Result::Failed, why_, w, steps);
            else next(shown ? Result::Passed : Result::Failed, shown ? Say::None : Say::TooFewFrames, w, steps);
            return measured ? Order::Measured : Order::None;
        }
        if (phase_ == Playing && stretch_.played > 0 && !measuring_) { measuring_ = true; return Order::Measure; }
        return order;
    }

    Order endSwitch(bool mp4, const World &w, Steps steps) {
        const auto close = [&](Result result, Say reason) { end(Switch, result, reason, w, steps); };
        if (w.mac) close(Result::Skipped, Say::SwitchOnMac);
        else if (!left_) close(Result::Skipped, mp4 ? Say::SwitchNotDone : Say::SwitchNoMP4);
        else if (!mp4) close(Result::Failed, Say::SwitchDidNotContinue);
        else close(Result::Passed, restarted_ ? Say::SwitchRestarted : Say::None);
        return Order::None;
    }
    Order mp4(const World &w, Steps steps) {
        if (!haveFirst_) {
            end(Switch, Result::Skipped, w.mac ? Say::SwitchOnMac : Say::SwitchNoMP4, w, steps);
            return next(Result::Skipped, Say::NeedsMV, w, steps);
        }
        begin(MP4, w, steps);
        switch (phase_) {
        case Start:
            if (!w.scene.loaded) {
                if (waited_ < readLimit) return Order::None;
                endSwitch(false, w, steps);
                return next(Result::Failed, Say::MVNotReady, w, steps);
            }
            departures_ = w.departures; lost_ = false; go(Exporting);
            return Order::Export;
        case Exporting:
            if (w.rendering && !w.mac) begin(Switch, w, steps);
            if (w.departures > departures_) left_ = true;
            if (w.rendering) watchEffects(w.scene);
            if (w.exporting == Job::Done) { endSwitch(true, w, steps); go(Looking); return Order::Pictures; }
            if (w.exporting == Job::Failed) {
                // iOS allows an app only a short time off the screen. The exporter closed the MP4 for it.
                if (w.closedAway && !restarted_) { restarted_ = true; go(Start); return Order::None; }
                endSwitch(false, w, steps);
                return next(Result::Failed, Say::ExportFailed, w, steps);
            }
            if (waited_ < exportLimit) return Order::None;
            go(Ending);
            return Order::Stop;
        case Ending:
            if (w.exporting == Job::Running && waited_ < stopLimit) return Order::None;
            endSwitch(false, w, steps);
            return next(Result::Failed, Say::TookTooLong, w, steps);
        default:
            if (w.pictures == Job::Failed || waited_ >= pictureLimit) return next(Result::Failed, Say::PicturesMissing, w, steps);
            if (w.pictures != Job::Done) return Order::None;
            if (!w.restored) return next(Result::Failed, Say::NotRestored, w, steps);
            // The exporter finishes an MP4 on the game's own picture when the effects fail.
            if (lost_ || !w.mp4Problem.empty()) return next(Result::Failed, Say::MP4Effects, w, steps);
            return next(w.pictured == Say::None || w.pictured == Say::PictureEmpty ? Result::Passed : Result::Failed, w.pictured, w, steps);
        }
    }

    Order stock(const World &w, double passed, Steps steps) {
        if (w.quarantined) return next(Result::Skipped, Say::NeedsRestart, w, steps);
        begin(Stock, w, steps);
        if (phase_ == Start) go(Waiting);
        if (phase_ == Waiting) {
            stageSeen_ |= onStage(w.scene);
            if (!w.scene.loaded || !w.scene.known || w.scene.sifacSong || w.scene.sifacStage) {
                if (waited_ < stockLimit) return Order::None;
                if (w.scene.loaded && !w.scene.known) return next(Result::Failed, Say::StateUnknown, w, steps);
                return next(Result::Skipped, stageSeen_ ? Say::StockOnStage : Say::StockNotOpened, w, steps);
            }
            haveStock_ = true; stretch_.reset(stockSeconds); go(Playing);
            return Order::KeepStock;
        }
        Order order = Order::None;
        const Play state = play(w, passed, false, stockSeconds, 1, order);
        if (state == Play::Failed) return next(Result::Failed, why_, w, steps);
        if (state == Play::Done)
            return w.scene.sifacActive ? next(Result::Failed, Say::SIFACRemained, w, steps) : next(Result::Passed, Say::None, w, steps);
        return order;
    }

    Order repeat(const World &w, double passed, Steps steps) {
        if (!haveFirst_) return next(Result::Skipped, Say::NeedsMV, w, steps);
        if (w.quarantined) return next(Result::Skipped, Say::NeedsRestart, w, steps);
        if (phase_ == Start) { opened_ = false; go(Open); }
        // Nobody opened an ordinary MV, so the player may be anywhere in the game
        // by now, also in a live. Only an MV may be replaced.
        if (!haveStock_ && !opened_ && phase_ == Open && !w.scene.loaded) return next(Result::Skipped, Say::NoMVOpen, w, steps);
        begin(Repeat, w, steps);
        Order order = Order::None;
        const Play state = play(w, passed, !second_, repeatSeconds, 1, order);
        if (state == Play::Failed) return next(Result::Failed, why_, w, steps);
        if (state != Play::Done) return order;
        if (second_ && w.scene.sifacActive) return next(Result::Failed, Say::SIFACRemained, w, steps);
        endedRound_ = round_; endedStock_ = second_;
        if (!second_ && haveStock_) second_ = true;
        else { second_ = false; round_++; }
        opens_ = extra_ = 0; go(Open);
        // Going from one kind of MV to the other is what this step is for.
        if (round_ > rounds) next(haveStock_ ? Result::Passed : Result::Skipped, haveStock_ ? Say::None : Say::OnlyFirst, w, steps);
        return Order::Round;
    }
};

// The frames of normal playback, taken where the game starts a frame.
struct FrameMeter {
    uint64_t frames = 0, slow = 0;  // slow: longer than 50 ms
    double first = 0, last = 0, longest = 0;
    void add(double now) {
        if (!(first > 0)) { first = last = now; return; }
        const double took = now - last;
        last = now;
        frames++;
        if (took > longest) longest = took;
        if (took > .05) slow++;
    }
    double seconds() const { return last - first; }
    double rate() const { return seconds() > 0 ? frames / seconds() : 0; }
};

// A still of the finished MP4 in which every pixel has about the same brightness.
inline bool blankPicture(const uint8_t *gray, size_t count) {
    if (!gray || !count) return true;
    uint8_t low = 255, high = 0;
    for (size_t i = 0; i < count; i++) { if (gray[i] < low) low = gray[i]; if (gray[i] > high) high = gray[i]; }
    return high - low < 8;
}
// What the stills of the finished MP4 say: small gray copies of the same size.
inline Say judgePictures(const std::vector<std::vector<uint8_t>> &stills) {
    size_t blank = 0;
    bool same = stills.size() > 1;
    for (size_t i = 0; i < stills.size(); i++) {
        blank += blankPicture(stills[i].data(), stills[i].size());
        for (size_t at = 0; i && same && at < stills[i].size(); at++)
            same = at < stills[i - 1].size() && std::abs(int(stills[i][at]) - int(stills[i - 1][at])) < 8;
    }
    if (blank * 2 >= stills.size()) return Say::PicturesEmpty;
    if (same) return Say::PicturesFrozen;
    return blank ? Say::PictureEmpty : Say::None; // a scene can start in black
}

// From the environment variable LC_HOME_PATH, which LiveContainer sets for the
// app it runs. Its value is a path and stays out of the report.
inline const char *installedAs(const char *liveContainerHome) { return liveContainerHome ? "LiveContainer" : "ordinary"; }

// Settings > Server URL without the address itself.
inline const char *serverKind(std::string address) {
    const size_t scheme = address.find("://");
    if (scheme != std::string::npos) address.erase(0, scheme + 3);
    address.erase(0, address.find('@') == std::string::npos ? 0 : address.find('@') + 1);
    if (address.empty()) return "default";
    const auto starts = [&](const char *host) {
        const size_t size = std::strlen(host);
        return !address.compare(0, size, host) && (address.size() == size || address[size] == ':' || address[size] == '/');
    };
    return starts("127.0.0.1") || starts("localhost") || starts("[::1]") ? "this device" : "other";
}
}
}
