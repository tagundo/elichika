// Host test of the device check's decisions and of the file it leaves:
//   clang++ -std=c++17 DeviceCheckTests.cpp -o check && ./check [<texts> <folder>]
// With arguments it also writes reports; ios/ci/test_mv_device_check.py reads them.
#include "../SIFASMVDeviceCheckReport.hpp"
#include "../SIFASMVLogKeeper.hpp"
#include <algorithm>
#include <cassert>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <map>
#include <memory>
#include <sstream>

using namespace elichika;
using namespace elichika::check;

namespace {
enum class Away { Never, Short, Long, LongTwice };
// A phone that does what the orders ask for, unless a scenario says otherwise.
struct Phone {
    bool mac = false, accepted = true, informs = true, renderer = true, loads = true, binds = true, plays = true;
    bool exports = true, exportAnswers = true, stopAnswers = true, pictures = true, opens = true, openAnswers = true;
    bool restores = true, playerOpensStock = true, sifacStays = false, jumpsBack = false;
    bool ordinaryFirst = false, quarantines = false, stageOnStock = false;
    double loseAt = -1, loseUntil = 1e9;    // the effects of the first MV are gone in between
    bool loseInMP4 = false;
    double unknownAt = -1, unknownUntil = 1e9; // the SIFAC state cannot be read in between
    double endsAt = -1;             // the open MV ends and the player goes elsewhere in the game
    double pauseAt = -1, pauseFor = 0, frozenAt = -1; // the player pauses; the picture stands still
    std::vector<double> suspends;   // times of a 30 s absence that no tick sees
    std::string rendererSays;       // what the finished MP4 lacks
    Say pictured = Say::None;
    int32_t startAt = 5000, length = 120000;
    Away away = Away::Short;
    double cancelAt = -1;
    std::vector<double> leaves;     // times at which the player looks at another app

    Machine machine;
    Report report;
    World w;
    std::vector<Order> orders;
    std::vector<Say> prompts;
    double seconds = 0;
    unsigned exportRuns = 0;

    bool stock = false;
    double loadedAt = 0, exportAt = 0, openAt = 0, awayUntil = 0, askedAt = 0, pictureAt = 0;
    bool wentAway = false, openStock = false, stopping = false, menu = false;
    double position = 0;
    bool measuring = false;
    FrameMeter meter, playback;     // playback: the figures of the report
    int stopsOfOthers = 0;          // Order::Stop without an export of the check

    void load(bool ordinary) {
        stock = ordinary; loadedAt = seconds; position = 0; w.scene.load++;
        w.scene.loaded = menu = false;
    }
    void observe(double step) {
        w.now = 100 + seconds; w.date = 1.7e9 + seconds; w.mac = mac; w.renderer = renderer;
        for (double at : leaves) if (seconds >= at && seconds < at + step && w.exporting != Job::Running) { awayUntil = seconds + 5; menu = true; }
        w.working = mac || seconds >= awayUntil;
        w.informed = informs && seconds > 1; w.accepted = accepted; w.detail = "technical";
        for (double at : suspends) if (seconds >= at && seconds < at + step) { seconds += 30; w.now += 30; w.date += 30; w.absences++; }
        Scene &scene = w.scene;
        if (endsAt >= 0 && seconds >= endsAt) { loadedAt = 1e9; endsAt = -1; }
        const bool there = loads && seconds - loadedAt > 3, open = there && w.exporting != Job::Running;
        const auto within = [&](double from, double until) { return from >= 0 && seconds >= from && seconds < until; };
        scene.loaded = open;
        scene.known = !within(unknownAt, unknownUntil);
        scene.sifacSong = there && !stock && !ordinaryFirst; scene.sifacStage = scene.sifacSong || (there && stock && stageOnStock);
        scene.sifacBound = scene.sifacSong && binds && seconds - loadedAt > 5 && !within(loseAt, loseUntil) && !(loseInMP4 && w.rendering);
        scene.sifacActive = scene.sifacBound || (open && stock && sifacStays);
        scene.detail = scene.sifacBound ? "lights" : "loader";
        if (!scene.known) { scene.sifacSong = scene.sifacStage = scene.sifacBound = scene.sifacActive = false; scene.detail = "unread"; }
        const bool moves = open && plays && w.working && !menu && !within(pauseAt, pauseAt + pauseFor);
        if (moves) position += step * 1000;
        if (measuring && w.working && !(frozenAt >= 0 && seconds >= frozenAt)) for (int i = 0; i < 30; i++) meter.add(w.now - step + i / 60.);
        w.frames = meter.frames;
        if (jumpsBack && position > 4000) position = 0;
        if (position > length) position = length;
        scene.position = int32_t(position); scene.length = length;
        // The export: 40 s of work in which the app has to be on the screen.
        if (w.exporting == Job::Running && exportAnswers) {
            if (w.working) exportAt += step;
            w.rendering = exportAt > 5 && exportAt < 38;
            if (w.departures && away == Away::Long && exportRuns == 1 && seconds > awayUntil - 1) { w.exporting = Job::Failed; w.closedAway = true; }
            if (w.departures && away == Away::LongTwice && seconds > awayUntil - 1) { w.exporting = Job::Failed; w.closedAway = true; }
            if (exportAt > 40) w.exporting = exports ? Job::Done : Job::Failed;
            if (w.exporting != Job::Running) w.rendering = false;
            w.restored = restores;
            if (w.exporting != Job::Running) { w.quarantined = quarantines; w.mp4Problem = rendererSays; }
        }
        if (stopping) { if (w.exporting == Job::Running) w.exporting = Job::Failed; if (w.opening == Job::Running) w.opening = Job::Failed; w.rendering = false; stopping = false; }
        if (w.opening == Job::Running && openAnswers && seconds - openAt > 8) {
            w.opening = opens ? Job::Done : Job::Failed;
            if (opens) load(openStock);
        }
        if (w.pictures == Job::Running && seconds - pictureAt > 2) { w.pictures = pictures ? Job::Done : Job::Failed; w.pictured = pictured; }
    }
    void run() {
        const double step = .5;
        load(false); loadedAt = -10; position = startAt;
        report.started = 1.7e9;
        while (!machine.finished()) {
            seconds += step;
            assert(seconds < 45 * 60);      // every wait ends
            observe(step);
            if (cancelAt >= 0 && seconds >= cancelAt) { machine.cancel(); cancelAt = -1; }
            const Order order = machine.tick(w, report.steps);
            if (order != Order::None) orders.push_back(order);
            const Say prompt = machine.prompt(w);
            if (prompts.empty() || prompts.back() != prompt) prompts.push_back(prompt);
            report.step = machine.step();
            if (order == Order::Stop && w.exporting != Job::Running) stopsOfOthers++;
            report.memory(w.date, 1000000000 + uint64_t(seconds) * 1000000, mac ? 0 : 2000000000 - uint64_t(seconds) * 1000000);
            // The player.
            if (prompt == Say::AskSwitch && away != Away::Never && w.exporting == Job::Running) {
                if (!askedAt) askedAt = seconds;
                if (!wentAway && seconds - askedAt > 4) { wentAway = true; w.departures++; awayUntil = seconds + (away == Away::Short ? 6 : 40); }
            }
            if (prompt == Say::AskStock && playerOpensStock && !stock && w.scene.loaded) load(true);
            assert(machine.needsGame() == (prompt == Say::AskStock || prompt == Say::AskStockStage));
            switch (order) {
            case Order::Export: w.exporting = Job::Running; w.closedAway = false; exportAt = 0; exportRuns++; break;
            case Order::OpenFirst: case Order::OpenStock: w.opening = Job::Running; openAt = seconds; openStock = order == Order::OpenStock; break;
            case Order::Pictures: w.pictures = Job::Running; pictureAt = seconds; break;
            case Order::Stop: stopping = stopAnswers; break;
            case Order::Measure: meter = {}; measuring = true; break;
            case Order::Measured: playback = meter; meter = {}; measuring = false; break;
            case Order::Round: report.rounds.push_back({machine.endedRound(), machine.endedWithStock(), report.last.used}); break;
            default: break;
            }
        }
        report.saved = w.date;
        report.ended = w.date;
    }
    Result result(Step step) const { return report.steps[step].result; }
    Say reason(Step step) const { return report.steps[step].reason; }
    int count(Order order) const { int n = 0; for (Order o : orders) n += o == order; return n; }
    bool shown(Say say) const { for (Say p : prompts) if (p == say) return true; return false; }
};
void ends(const Phone &p, std::initializer_list<Say> reasons, std::initializer_list<Result> results) {
    unsigned i = 0;
    for (Say reason : reasons) {
        if (p.reason(Step(i)) != reason) { std::cerr << stepNames[i] << ": " << name(p.reason(Step(i))) << " instead of " << name(reason) << "\n"; assert(false); }
        i++;
    }
    i = 0;
    for (Result result : results) { assert(p.result(Step(i)) == result); i++; }
    for (const StepRecord &s : p.report.steps) assert(s.result != Result::Waiting && s.result != Result::Running && s.end >= s.start);
}
constexpr Result yes = Result::Passed, no = Result::Failed, open = Result::Skipped;
constexpr Say fine = Say::None;

void steps() {
    Phone phone; phone.run();
    ends(phone, {fine, fine, fine, fine, fine, fine, fine}, {yes, yes, yes, yes, yes, yes, yes});
    assert(phone.count(Order::Export) == 1 && phone.count(Order::Pictures) == 1 && phone.count(Order::Measure) == 1 && phone.count(Order::Measured) == 1);
    assert(phone.count(Order::KeepFirst) == 1 && phone.count(Order::KeepStock) == 1 && phone.count(Order::Stop) == 0);
    assert(phone.count(Order::OpenFirst) == 3 && phone.count(Order::OpenStock) == 3 && phone.count(Order::Round) == 6);
    assert(phone.shown(Say::AskSwitch) && phone.shown(Say::SwitchThanks) && phone.shown(Say::AskStock));
    assert(phone.playback.rate() > 59 && phone.playback.longest < .02 && phone.playback.seconds() > playbackSeconds - 1);
    // Every step has its own peak, also the one inside the MP4 step.
    for (const StepRecord &s : phone.report.steps) assert(s.peak && s.least);
    assert(phone.report.rounds.size() == 6 && phone.report.rounds[1].stock && phone.report.rounds[5].number == 3 && !phone.report.rounds[4].stock);
    assert(phone.seconds < 6 * 60);

    Phone mac; mac.mac = true; mac.run();
    ends(mac, {fine, fine, fine, fine, Say::SwitchOnMac, fine, fine}, {yes, yes, yes, yes, open, yes, yes});
    assert(!mac.shown(Say::AskSwitch));

    // Nobody switched: that is no failure.
    Phone still; still.away = Away::Never; still.run();
    ends(still, {fine, fine, fine, fine, Say::SwitchNotDone, fine, fine}, {yes, yes, yes, yes, open, yes, yes});

    // Away until iOS made the exporter close the MP4: it starts once more.
    Phone longAway; longAway.away = Away::Long; longAway.run();
    ends(longAway, {fine, fine, fine, fine, Say::SwitchRestarted, fine, fine}, {yes, yes, yes, yes, yes, yes, yes});
    assert(longAway.count(Order::Export) == 2);
    Phone twice; twice.away = Away::LongTwice; twice.run();
    ends(twice, {fine, fine, fine, Say::ExportFailed, Say::SwitchDidNotContinue, fine, fine}, {yes, yes, yes, no, no, yes, yes});
    assert(twice.count(Order::Export) == 2);
}
void failures() {
    Phone rejected; rejected.accepted = false; rejected.run();
    ends(rejected, {Say::BindingsRejected, Say::NeedsBindings, Say::NeedsBindings, Say::NeedsBindings, Say::NeedsBindings, Say::NeedsBindings, Say::NeedsBindings}, {no, open, open, open, open, open, open});
    assert(rejected.report.steps[0].detail == "technical" && rejected.count(Order::Finish) == 1);

    // A failed step stops only the ones that need it.
    Phone unbound; unbound.binds = false; unbound.run();
    ends(unbound, {fine, Say::NotBound, fine, fine, fine, fine, fine}, {yes, no, yes, yes, yes, yes, yes});
    // The renderer knows what an MP4 lacks, also when step 2 had failed already.
    unbound = {}; unbound.binds = false; unbound.rendererSays = "MP4 setup"; unbound.run();
    ends(unbound, {fine, Say::NotBound, fine, Say::MP4Effects}, {yes, no, yes, no, yes, yes, yes});
    assert(unbound.report.steps[1].detail == "loader");
    Phone tables; tables.renderer = false; tables.binds = false; tables.run();
    ends(tables, {fine, Say::NoRenderer}, {yes, no, yes, yes});
    Phone noMP4; noMP4.exports = false; noMP4.away = Away::Never; noMP4.run();
    ends(noMP4, {fine, fine, fine, Say::ExportFailed, Say::SwitchNoMP4, fine, fine}, {yes, yes, yes, no, open, yes, yes});
    Phone silent; silent.exportAnswers = false; silent.run();
    ends(silent, {fine, fine, fine, Say::TookTooLong, Say::SwitchNoMP4, fine, fine}, {yes, yes, yes, no, open, yes, yes});
    assert(silent.count(Order::Stop) == 1);
    Phone deaf; deaf.exportAnswers = deaf.stopAnswers = false; deaf.run();
    assert(deaf.reason(MP4) == Say::TookTooLong);
    for (Say picture : {Say::PicturesEmpty, Say::PicturesFrozen, Say::PictureEmpty}) {
        Phone dark; dark.pictured = picture; dark.run();
        ends(dark, {fine, fine, fine, picture, fine, fine, fine}, {yes, yes, yes, picture == Say::PictureEmpty ? yes : no, yes, yes, yes});
    }
    Phone moved; moved.restores = false; moved.run();
    ends(moved, {fine, fine, fine, Say::NotRestored, fine, fine, fine}, {yes, yes, yes, no, yes, yes, yes});
    Phone unreadable; unreadable.pictures = false; unreadable.run();
    ends(unreadable, {fine, fine, fine, Say::PicturesMissing}, {yes, yes, yes, no, yes, yes, yes});
    Phone leftover; leftover.sifacStays = true; leftover.run();
    ends(leftover, {fine, fine, fine, fine, fine, Say::SIFACRemained, Say::SIFACRemained}, {yes, yes, yes, yes, yes, no, no});

    // Without an ordinary MV the first one is still reopened, but that is not the whole step.
    Phone alone; alone.playerOpensStock = false; alone.length = 900000; alone.run();
    ends(alone, {fine, fine, fine, fine, fine, Say::StockNotOpened, Say::OnlyFirst}, {yes, yes, yes, yes, yes, open, open});
    assert(alone.report.rounds.size() == 3 && alone.count(Order::OpenStock) == 0);

    Phone paused; paused.plays = false; paused.run();
    ends(paused, {fine, fine, Say::SongDidNotMove, fine, fine, Say::SongDidNotMove, Say::SongDidNotMove}, {yes, yes, no, yes, yes, no, no});
    assert(paused.count(Order::OpenFirst) == 3);
    Phone loops; loops.jumpsBack = true; loops.run();
    ends(loops, {fine, fine, Say::SongDidNotMove}, {yes, yes, no});
    // Near its end the song is opened again before anything is measured.
    Phone late; late.startAt = 115000; late.run();
    ends(late, {fine, fine, fine, fine, fine, fine, fine}, {yes, yes, yes, yes, yes, yes, yes});
    assert(late.count(Order::OpenFirst) == 4 && late.count(Order::Measure) == 1);
    Phone closed; closed.startAt = 115000; closed.opens = false; closed.run();
    ends(closed, {fine, fine, Say::MVDidNotOpen, fine, fine, fine, Say::MVDidNotOpen}, {yes, yes, no, yes, yes, yes, no});

    // Leaving the app pauses the MV. That is no failure of the game.
    Phone whole; whole.run();
    for (double at = 3; at < whole.seconds; at += 7) {
        Phone phone; phone.leaves = {at, at + 60}; phone.run();
        for (Step step : {Information, LoadedMV, Playback, MP4, Stock, Repeat}) assert(phone.result(step) == yes);
    }
    Phone restless; for (double at = 5; at < 2000; at += 11) restless.leaves.push_back(at);
    restless.run();
    assert(restless.result(Playback) == no && restless.reason(Playback) == Say::SongDidNotMove);
    // Nothing ever answers: it still ends, and says why.
    Phone dead; dead.informs = false; dead.loads = false; dead.openAnswers = false; dead.run();
    ends(dead, {Say::TookTooLong, Say::MVNotReady, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV}, {no, no, open, open, open, open, open});
    assert(dead.seconds < informationLimit + readLimit + 5 && !dead.shown(Say::AskStock));
    Phone stuck; stuck.exportAnswers = false; stuck.openAnswers = false; stuck.plays = false; stuck.run();
    assert(stuck.result(Repeat) == no && stuck.reason(Playback) == Say::MVDidNotOpen);
}
// The effects are what this check is about: an MV or MP4 without them never passes.
void effects() {
    Phone gone; gone.loseAt = 20; gone.run();
    ends(gone, {fine, fine, Say::EffectsStopped}, {yes, yes, no});
    assert(gone.report.steps[Playback].detail == "loader" && gone.count(Order::Measured) == 1 && gone.playback.frames > 1000);
    Phone shortly; shortly.loseAt = 20; shortly.loseUntil = 21; shortly.run();
    ends(shortly, {fine, fine, Say::EffectsStopped, fine, fine, fine, fine}, {yes, yes, no, yes, yes, yes, yes});
    Phone mp4; mp4.loseInMP4 = true; mp4.run();
    ends(mp4, {fine, fine, fine, Say::MP4Effects, fine, fine, fine}, {yes, yes, yes, no, yes, yes, yes});
    assert(mp4.report.steps[MP4].detail == "loader");
    Phone camera; camera.rendererSays = "camera effects unavailable"; camera.run();
    ends(camera, {fine, fine, fine, Say::MP4Effects, fine, fine, fine}, {yes, yes, yes, no, yes, yes, yes});
    assert(camera.report.steps[MP4].detail == "camera effects unavailable");
    // An MP4 that starts again after a long absence is judged alone.
    Phone again; again.away = Away::Long; again.run();
    assert(again.result(MP4) == yes);

    // The song plays and nothing is drawn.
    Phone still; still.frozenAt = 0; still.run();
    ends(still, {fine, fine, Say::TooFewFrames, fine, fine, fine, fine}, {yes, yes, no, yes, yes, yes, yes});
    assert(!still.playback.frames);

    // A state that cannot be read is no ordinary MV and no proof of anything.
    Phone unread; unread.unknownAt = 0; unread.run();
    ends(unread, {fine, Say::StateUnknown, Say::StateUnknown, fine, fine, Say::StateUnknown, Say::StateUnknown}, {yes, no, no, yes, yes, no, no});
    Phone whole; whole.run();
    double asked = whole.report.steps[Stock].start - 1.7e9;
    Phone nobody; nobody.playerOpensStock = false; nobody.length = 900000; nobody.unknownAt = asked - 1; nobody.run();
    assert(nobody.result(Stock) == no && nobody.reason(Stock) == Say::StateUnknown);
    nobody = {}; nobody.playerOpensStock = false; nobody.length = 900000; nobody.unknownAt = asked + 5; nobody.unknownUntil = asked + 7; nobody.run();
    assert(nobody.reason(Stock) == Say::StockNotOpened && !nobody.count(Order::KeepStock));
    // One reading that fails changes nothing.
    for (double at = 1; at < whole.seconds; at += 2.5) {
        Phone once; once.unknownAt = at; once.unknownUntil = at + 1; once.run();
        for (const StepRecord &s : once.report.steps) assert(s.result == yes);
    }
}
void player() {
    // Started while an ordinary MV was still loading: the check ends at once.
    Phone ordinary; ordinary.ordinaryFirst = true; ordinary.run();
    ends(ordinary, {fine, Say::OrdinaryMV, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV, Say::NeedsMV}, {yes, open, open, open, open, open, open});
    assert(ordinary.seconds < 10 && !ordinary.count(Order::Export));

    // The game lets no MV in any more: nobody is asked for one.
    Phone broken; broken.quarantines = true; broken.restores = false; broken.run();
    ends(broken, {fine, fine, fine, Say::NotRestored, fine, Say::NeedsRestart, Say::NeedsRestart}, {yes, yes, yes, no, yes, open, open});
    assert(!broken.shown(Say::AskStock) && !broken.count(Order::OpenFirst));

    Phone whole; whole.run();
    const double asked = whole.report.steps[Stock].start - 1.7e9;
    // The player is somewhere else in the game when the wait ends: nothing is opened there.
    Phone elsewhere; elsewhere.playerOpensStock = false; elsewhere.endsAt = asked + 20; elsewhere.run();
    ends(elsewhere, {fine, fine, fine, fine, fine, Say::StockNotOpened, Say::NoMVOpen}, {yes, yes, yes, yes, yes, open, open});
    assert(!elsewhere.count(Order::OpenFirst) && !elsewhere.count(Order::OpenStock));
    // Also when the MV is left in the second before it would be replaced.
    for (double at = 0; at < 3; at += .5) {
        Phone leaving; leaving.playerOpensStock = false; leaving.length = 900000; leaving.endsAt = asked + stockLimit + at; leaving.run();
        assert(leaving.count(Order::OpenFirst) == 0 ? leaving.reason(Repeat) == Say::NoMVOpen : leaving.reason(Repeat) == Say::OnlyFirst);
    }

    // An ordinary song on a SIFAC stage is the wrong one, and the card says why.
    Phone stage; stage.stageOnStock = true; stage.run();
    ends(stage, {fine, fine, fine, fine, fine, Say::StockOnStage}, {yes, yes, yes, yes, yes, open, open});
    assert(stage.shown(Say::AskStockStage) && stage.shown(Say::AskStock));

    // A pause or an absence is no part of the playback figures.
    for (double pause : {1.5, 7.}) {
        Phone paused; paused.pauseAt = 15; paused.pauseFor = pause; paused.run();
        assert(paused.result(Playback) == yes && paused.count(Order::Measure) == 2 && paused.count(Order::OpenFirst) == 3);
        assert(paused.playback.longest < .02 && paused.playback.seconds() < playbackSeconds + 1);
    }
    Phone away; away.leaves = {15}; away.run();
    assert(away.result(Playback) == yes && away.playback.longest < .02 && away.playback.rate() > 59);
    Phone suspended; suspended.suspends = {15}; suspended.run();
    assert(suspended.result(Playback) == yes && suspended.count(Order::Measure) == 2 && suspended.playback.longest < .02);
}
void starting() {
    Candidate mv; mv.selected = mv.known = mv.song = true; mv.live = 93220;
    assert(refusal(mv) == Say::None);
    mv.song = false; assert(refusal(mv) == Say::OrdinaryMV);
    // The same while it is still loading, when no selection can be read yet.
    mv.selected = false; mv.transient = true; mv.check = "cached.ready:music-loading";
    assert(refusal(mv) == Say::OrdinaryMV);
    mv.song = true; assert(refusal(mv) == Say::None);
    mv.live = 0; mv.song = false; assert(refusal(mv) == Say::NoMV);
    mv = {}; mv.transient = true; mv.check = "thread.unity-unknown"; assert(refusal(mv) == Say::NoMV);
    mv = {}; mv.check = "director.live"; assert(refusal(mv) == Say::NoMV);
    // What a navigation leaves behind that did not finish, and one that still runs.
    mv.known = mv.song = true; mv.live = 93220; mv.check = "navigation.override-unconfirmed"; assert(refusal(mv) == Say::ReopenMV);
    mv.transient = true; mv.check = "navigation.busy"; assert(refusal(mv) == Say::NoMV);
    // Nothing that the player could do about it: the report has to tell.
    for (const char *check : {"runtime.rejected", "bindings.installed", "graphics.quality", "formation.members", "game.exception"}) {
        mv.transient = false; mv.check = check; assert(refusal(mv) == Say::None);
    }
    mv = {}; mv.selected = true; assert(refusal(mv) == Say::None);  // its SIFAC state cannot be read
}
void cancelling() {
    Phone whole; whole.run();
    for (double at = 0; at < whole.seconds; at += 1.5) {
        Phone phone; phone.cancelAt = at; phone.run();
        // Only the check's own export is stopped, and an MV that is opening opens.
        assert(phone.count(Order::Stop) <= 1 && !phone.stopsOfOthers && phone.orders.back() == Order::Finish);
        assert(phone.w.opening == Job::None || phone.w.opening == Job::Done);
        assert(phone.reason(Repeat) == Say::Cancelled && phone.w.exporting != Job::Running && phone.w.opening != Job::Running);
        assert(phone.prompts.back() == Say::Finishing);
        for (const StepRecord &s : phone.report.steps) assert(s.result == yes || (s.result == open && s.reason == Say::Cancelled));
    }
    // An export that never confirms its end does not hold the check.
    Phone phone; phone.exportAnswers = phone.stopAnswers = false; phone.cancelAt = 60; phone.run();
    assert(phone.seconds < 60 + stopLimit + 5 && phone.count(Order::Stop) == 1);
    // The player's own export: started from another menu while the form was open.
    Phone theirs; theirs.loads = false; theirs.cancelAt = 20; theirs.run();
    assert(theirs.count(Order::Stop) == 0);
    Phone opening; opening.startAt = 115000; opening.cancelAt = 12; opening.run();
    assert(opening.count(Order::OpenFirst) == 1 && opening.shown(Say::CancelWaits) && opening.w.opening == Job::Done && opening.w.scene.load == 2);
}
void frames() {
    FrameMeter meter;
    double now = 5;
    for (int i = 0; i <= 600; i++) { meter.add(now); now += i == 300 ? .2 : 1 / 60.; }
    assert(meter.frames == 600 && meter.slow == 1 && meter.longest > .19 && meter.rate() > 58 && meter.rate() < 60);
    assert(FrameMeter{}.rate() == 0);
    uint8_t gray[] = {16, 18, 20, 16};
    assert(blankPicture(gray, 4) && blankPicture(gray, 0));
    gray[2] = 60;
    assert(!blankPicture(gray, 4));
    const std::vector<uint8_t> black(64), one = {0, 90, 200}, same = {3, 86, 201}, other = {0, 90, 120}, dark(3);
    assert(judgePictures({one, other, one}) == Say::None && judgePictures({}) == Say::PicturesEmpty);
    assert(judgePictures({dark, one, other}) == Say::PictureEmpty && judgePictures({one, dark, dark}) == Say::PicturesEmpty);
    assert(judgePictures({black, black, black}) == Say::PicturesEmpty && judgePictures({one, same, one}) == Say::PicturesFrozen);
}

const std::vector<std::string> names = {"Hanako's iPhone", "hanako", "김하나", "iPhone", "localhost", "play.example.net", "hanako.example.org"};
void privacy() {
    const std::pair<const char *, const char *> texts[] = {
        {"[SIFAC] SIFAC D8 0220/st003 cue[4] MV 12.500s tick 750/60 fps 30", nullptr},
        {"iPhone15,2 · Version 26.2 (Build 23C55)", nullptr},
        {"2026.12.22.1 · GL 3.12.0 · part lights 12/18", nullptr},
        {"05:30:12.345 [SIFAC RUNTIME] not updated: sf59-ios.unity: HTTP 404", nullptr},
        {"cannot open /var/mobile/Containers/Data/Application/6F1C0F1E-2D4A-4F51-9C3B-7A1E5D2B8F44/Library/x: No such file", "cannot open <path>: No such file"},
        {"\"/Users/hanako/Library/Application Support/a.txt\"", "\"<path> Support/a.txt\""},
        {"path=/private/var/x/y, ~/Documents/z", "path=<path>, <path>"},
        {"id 6f1c0f1e-2d4a-4f51-9c3b-7a1e5d2b8f44.", "id <id>."},
        {"MV-6F1C0F1E-2D4A-4F51-9C3B-7A1E5D2B8F44.mp4", "MV-<id>.mp4"},
        {"https://play.example.net:8443/api?user=3 failed", "<server>=3 failed"},
        {"http://127.0.0.1:8080/sifac and http://localhost", "<this device> and <this device>"},
        {"file:///Users/a/b", "<path>"},
        {"server 192.168.0.12:8080, 10.0.0.1.", "server <address>, <address>."},
        {"fe80::1c2:3ff:fe04:5 a4:83:e7:01:02:03", "<address> <address>"},
        {"mail hana.k@example.com now", "mail <mail> now"},
        {"MacBook.local", "<address>"},
        {"play.example.net refused", "<name> refused"},
        {"Hanako's iPhone, 김하나의 Mac, hanako", "<name>, <name>의 Mac, <name>"},
        {"hanakotoba stays", nullptr},
        {"hanako.example.org:8080 refused, HANAKO, Play.Example.NET", "<name>:8080 refused, <name>, <name>"},
        {"tcp:10.1.2.3:80 10.1.2.3/path http 10.1.2.300", "tcp:<address> <address> http 10.1.2.300"},
        {"fe80::1 fe80::1%en0 [2001:db8::5]:80 2001:db8::5/64", "<address> <address> [<address>]:80 <address>"},
        {"open:/Users/other/x, ..//Users/other/x; Mac.local:80", "open:<path>, <path>; <address>"},
        {"“/Users/other/x” ‘/private/var/x’ 「~/x」", "“<path>” ‘<path>’ 「<path>」"},
        {"user_id=588296696 {\"userId\": 12345} user id 77 live_id=93220", "user_id=<id> {\"userId\": <id>} user id <id> live_id=93220"},
        {"05:30:12.345Z std::exception 12:30 0220/st003:connect", nullptr},
    };
    for (const auto &text : texts) {
        const std::string wanted = text.second ? text.second : text.first, got = publicText(text.first, names);
        if (got != wanted) { std::cerr << got << "\n"; assert(false); }
        assert(publicText(got, names) == got);
    }
    assert(!std::strcmp(serverKind(""), "default") && !std::strcmp(serverKind("http://127.0.0.1:8080"), "this device"));
    assert(!std::strcmp(serverKind("HTTP://localhost/"), "this device") && !std::strcmp(serverKind("https://user@127.0.0.1.example.net"), "other"));
    assert(!std::strcmp(serverKind("192.168.0.2:8080"), "other") && !std::strcmp(serverKind("https://localhost.example.net"), "other"));
}

Report killed() {
    Report report;
    report.started = 1.7e9; report.step = MP4; report.offset = 9 * 3600;
    report.fact("app.build", "2026.12.22.1"); report.fact("mv.song", "93220"); report.fact("odd", "a\tb\\n\nc");
    for (int i = 0; i < 100; i++) report.memory(1.7e9 + i, (900 + uint64_t(i) * 20) << 20, (2000 - uint64_t(i) * 20) << 20, uint64_t(4000) << 20);
    for (unsigned i = 0; i < MP4; i++) report.steps[i] = {yes, fine, "", 1.7e9 + i, 1.7e9 + i + 1, 5, 6, 0};
    report.steps[MP4].result = report.steps[Switch].result = Result::Running;
    report.steps[MP4].warnings = 2;
    report.steps[MP4].detail = "one\ntwo\\n";
    report.rounds = {{1, false, 7}, {1, true, 8}};
    report.pictures = {"mp4-1.jpg"};
    report.saved = 1.7e9 + 99;
    return report;
}
void stateFile() {
    const Report before = killed();
    const std::string text = state(before);
    Report after;
    assert(readState(text, after) && state(after) == text && !(after.ended > 0));
    assert(after.fact("odd") == "a\tb\\n\nc" && after.steps[MP4].detail == "one\ntwo\\n" && after.steps[MP4].warnings == 2);
    assert(after.last.used == uint64_t(900 + 99 * 20) << 20 && after.last.left == uint64_t(2000 - 99 * 20) << 20);
    assert(after.offset == 9 * 3600 && after.systemStart == uint64_t(4000) << 20 && after.systemPeak == after.systemStart);
    // Results and texts are kept by name: another version has them in another order.
    assert(text.find("\nresult\t3\trunning\tNone\t") != std::string::npos && text.find("\nstep-name\tapp-switch\n") != std::string::npos);
    const auto changed = [&](const char *from, const char *to) { std::string other = text; return other.replace(other.find(from), std::strlen(from), to); };
    Report none;
    assert(readState(changed("\trunning\tNone", "\trunning\tAppEnded"), none) && none.steps[MP4].reason == Say::AppEnded);
    assert(!readState(changed("\trunning\tNone", "\trunning\tNewText"), none) && !readState(changed("\trunning", "\tstrolling"), none));
    assert(!readState(changed("\tplayback\n", "\tplay\n"), none) && !readState(changed("step-name\trepeat\n", ""), none));
    // Half a file is no state, and neither is another one.
    for (size_t size = 0; size + 1 < text.size(); size += 7) { Report half; assert(!readState(text.substr(0, size), half)); }
    for (const char *other : {"", "end\n", "device-check\t1\nend\n", "device-check\t2\nend\n", "device-check\t2\nresult\t9\t0\t0\t0\t0\t0\t0\t0\t\nend\n", "device-check\t2\nstep\t99\t0\nend\n"}) {
        Report none; assert(!readState(other, none));
    }
    after.close();
    assert(after.steps[MP4].result == open && after.steps[MP4].reason == Say::AppEnded && after.steps[MP4].end == after.saved);
    assert(after.steps[Stock].reason == Say::NotReached && after.steps[Playback].result == yes);
}
void memory() {
    Report report;
    for (unsigned i = 0; i < 10000; i++) { report.step = i < 5000 ? Playback : Repeat; report.memory(i, i == 7777 ? 99999 : i, i == 1234 ? 1 : 0); }
    assert(report.samples.size() < Report::sampleLimit && report.samples.size() > 500 && report.stride > 1);
    assert(report.peak == 99999 && report.steps[Repeat].peak == 99999 && report.steps[Playback].peak == 4999);
    assert(report.least == 1 && report.steps[Playback].least == 1 && !report.steps[Repeat].least && report.last.at == 9999);
    for (size_t i = 1; i < report.samples.size(); i++) assert(report.samples[i].at > report.samples[i - 1].at);
    // A peak between two samples: only the figure that the system keeps shows it,
    // and it belongs to the step in which that figure has risen.
    Report peaks; const auto mb = [](uint64_t value) { return value << 20; };
    peaks.step = Playback; peaks.memory(1, mb(900), 0, mb(2000)); peaks.memory(2, mb(950), 0, mb(2000));
    assert(peaks.steps[Playback].peak == mb(950) && peaks.peak == mb(950));
    peaks.step = MP4; peaks.steps[Switch].result = Result::Running; peaks.memory(3, mb(980), 0, mb(3100));
    peaks.steps[Switch].result = yes; peaks.step = Stock; peaks.memory(4, mb(940), 0, mb(3100));
    assert(peaks.steps[MP4].peak == mb(3100) && peaks.steps[Switch].peak == mb(3100) && peaks.steps[Stock].peak == mb(940));
    assert(peaks.peak == mb(3100) && peaks.systemStart == mb(2000) && peaks.systemPeak == mb(3100) && peaks.last.used == mb(940));
    Report writing;
    int written = 0;
    for (int second = 100; second < 160; second++) { writing.memory(second, 500u << 20, 0); written += writing.due(); }
    assert(written == 12);
    writing.memory(160, 540u << 20, 0); writing.due();
    writing.memory(161, 620u << 20, 0); assert(writing.due());
    writing.memory(162, 540u << 20, 0); assert(writing.due());
    writing.memory(163, 560u << 20, 0); assert(!writing.due());
}
void logs() {
    auto keeper = std::make_unique<LogKeeper>();
    // On a phone in Seoul the log has the same clock as report.json.
    ::setenv("TZ", "KST-9", 1); ::tzset();
    const std::string before = date(double(std::time(nullptr)), "%H:%M:");
    keeper->add("[SIFAC RUNTIME] updated");
    assert(!keeper->text().find(before) || !keeper->text().find(date(double(std::time(nullptr)), "%H:%M:")));
    for (int i = 0; i < 1000; i++) keeper->add(("[SIFAC CUE] start EFX " + std::to_string(i)).c_str());
    keeper->add("[SIFAC] renderer\noff");
    std::string text = keeper->text();
    // The cues of a song leave the other lines alone.
    assert(text.find("Z [SIFAC RUNTIME] updated\n") == 12 && text.find("EFX 879\n") == std::string::npos && text.find("EFX 880\n") != std::string::npos);
    assert(text.size() > 13 && text.rfind(" [SIFAC] renderer off\n") == text.size() - 22);
    keeper->add(std::string(2000, 'x').c_str());
    text = keeper->text();
    assert(text.size() - text.rfind('\n', text.size() - 2) - 2 == LogKeeper::width - 1);
    // It never ends inside a character, wherever that falls.
    for (const char *letter : {"é", "한", "😀"}) for (int shift = 0; shift < 4; shift++) {
        std::string line(size_t(shift), 'x'); for (int i = 0; i < 400; i++) line += letter;
        keeper->add(line.c_str());
        text = keeper->text(); text.pop_back();
        const size_t bytes = std::strlen(letter);
        assert(!text.compare(text.size() - bytes, bytes, letter) && text.size() - text.rfind('\n') - 1 > LogKeeper::width - 1 - bytes);
    }
    for (unsigned i = 0; i < 500; i++) keeper->add("other");
    text = keeper->text();
    assert(size_t(std::count(text.begin(), text.end(), '\n')) == LogKeeper::cueLines + LogKeeper::otherLines);
    char path[] = "/tmp/device-check-XXXXXX";
    const int file = mkstemp(path);
    keeper->copyTo(file); keeper->add("later"); keeper->copyTo(-1); keeper->add("too late");
    ::close(file);
    std::stringstream read; read << std::ifstream(path).rdbuf();
    ::unlink(path);
    assert(read.str().compare(0, text.size(), text) == 0 && read.str().find("later\n") != std::string::npos && read.str().find("too late") == std::string::npos);
}

void places() {
    assert(!std::strcmp(installedAs(nullptr), "ordinary") && !std::strcmp(installedAs("/private/var/x"), "LiveContainer"));
    // A picture that is gone is left out instead of being an empty file.
    Report report = killed(); report.pictures = {"mp4-1.jpg", "mp4-2.jpg"};
    const auto files = reportFiles(report, [](Say say) { return std::string(name(say)); }, names, "hanako\n", [](const std::string &file) { return file == "mp4-2.jpg" ? "picture" : ""; });
    assert(files.size() == 4 && files[2].name == "log.txt" && files[2].data == "<name>\n" && files[3].name == "mp4-2.jpg" && files[3].data == "picture");
    report.offset = -(3 * 3600 + 1800);
    assert(localDate(report) == "2023-11-14 18:43:20 (UTC-03:30)");
}

void write(const std::string &folder, const Report &report, const std::string &title, const Words &say) {
    const std::vector<File> files = reportFiles(report, say, names, "a /Users/hanako/x\n", [](const std::string &) { return std::string("\xff\xd8\0\xff", 4); });
    std::ofstream(folder + "/" + title + ".zip", std::ios::binary) << zip(files, report.started);
}
void samples(const std::string &texts, const std::string &folder) {
    // Lines of "<language> <name> <text>" with \n for a line break.
    std::map<std::string, std::map<std::string, std::string>> all;
    std::ifstream file(texts);
    for (std::string line; std::getline(file, line);) {
        const size_t first = line.find(' '), second = line.find(' ', first + 1);
        all[line.substr(0, first)][line.substr(first + 1, second - first - 1)] = plain(line.substr(second + 1));
    }
    assert(all.size() == 4);
    for (const auto &language : all) {
        const Words say = [&](Say text) { return language.second.at(name(text)); };
        Phone phone; phone.exports = false; phone.run();
        phone.report.fact("app.build", "2026.12.22.1"); phone.report.fact("device.model", "iPhone15,2");
        phone.report.fact("playback.fps", "58.9"); phone.report.fact("playback.longest_ms", "120");
        phone.report.pictures = {"mp4-1.jpg"}; phone.report.offset = 9 * 3600;
        phone.report.fact("app.install", "LiveContainer");
        phone.report.fact("mp4.place", "exports/Device-check-20261222-053012/MV.mp4");
        phone.report.steps[MP4].detail = "\"HEVC\" /Users/hanako/x.mp4 at http://play.example.net/\n";
        write(folder, phone.report, language.first + "-finished", say);
        Phone mac; mac.mac = true; mac.run();
        mac.report.pictures = {"mp4-1.jpg"}; mac.report.fact("app.install", "ordinary");
        write(folder, mac.report, language.first + "-mac", say);
        Report stopped = killed(); stopped.close();
        write(folder, stopped, language.first + "-stopped", say);
        Phone partly; partly.playerOpensStock = false; partly.run();
        write(folder, partly.report, language.first + "-partly", say);
    }
}
}
int main(int count, char **arguments) {
    static_assert(sizeof(sayNames) / sizeof(*sayNames) == size_t(Say::Count) && sizeof(stepNames) / sizeof(*stepNames) == StepCount);
    static_assert(sizeof(stepTitles) / sizeof(*stepTitles) == StepCount && sizeof(resultNames) / sizeof(*resultNames) == size_t(Result::Count));
    steps(); failures(); effects(); player(); starting(); cancelling(); frames(); privacy(); stateFile(); memory(); logs(); places();
    assert(fill("%@ of %@", {"1", "2"}) == "1 of 2" && fill("%@", {"a%@"}) == "a%@" && fill("x", {"1"}) == "x" && megabytes(3u << 20) == "3");
    if (count == 3) samples(arguments[1], arguments[2]);
    std::cout << "device check: passed\n";
}
