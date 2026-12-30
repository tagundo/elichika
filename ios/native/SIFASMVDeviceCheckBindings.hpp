// Included by SIFASMVExportBindings.mm behind its anonymous namespace.
// What the device check reads there. Everything already exists; nothing here
// writes to the game or uses an address of its own.
#include <time.h>
#include "SIFASMVDeviceCheckPolicy.hpp"

namespace {
namespace deviceCheck {
bool measuring;
elichika::check::FrameMeter meter;
// TimeManager.Update, once per frame of the game.
void frame() { meter.add(static_cast<double>(clock_gettime_nsec_np(CLOCK_UPTIME_RAW))/1e9); }
}
}
NSDictionary<NSString *,NSNumber *> *SIFASMVBindingsHandGaze(BOOL offline) {
    if (!queueOnUnityThread())return @{};
    const auto &frame=offline?exportGaze:playbackGaze;
    if (!frame.total)return @{};
    return @{@"live":@(frame.live),@"requests":@(frame.seen),@"songTotal":@(frame.total),
             @"sent":@(frame.sentCount),@"restoreFailures":@(frame.restoreFailures)};
}
NSDictionary<NSString *,id> *SIFASMVBindingsSifacStatus(void) {
    if(!queueOnUnityThread()||!runtime_ready)return @{};
    try {
        const auto cues=sifacCues::describe();
        const auto stage=sifacRender::describe();
        NSMutableDictionary<NSString *,NSArray<NSNumber *> *> *parts=[NSMutableDictionary new];
        if(cues.all)parts[@"cues"]=@[@(cues.shown),@(cues.all)];
        for(const auto &part:stage.parts)parts[@(part.name)]=@[@(part.shown),@(part.all)];
        NSMutableArray<NSString *> *problems=[NSMutableArray new];
        if(!cues.problem.empty())[problems addObject:[@"cues: " stringByAppendingString:@(cues.problem.c_str())]];
        if(!stage.problem.empty())[problems addObject:[@"stage: " stringByAppendingString:@(stage.problem.c_str()) ?: @"?"]];
        return @{@"live":@(cues.live),@"song":@(cues.song),@"stage":@(!cues.stage.rfind("sfbody_",0)),
                 @"tables":@(stage.tables),@"bound":@(cues.bound&&stage.bound),@"parts":parts,
                 @"model":@(cues.stage.c_str()) ?: @"",@"problem":[problems componentsJoinedByString:@"; "],
                 @"mp4":@(stage.mp4.c_str()) ?: @"?"};
    } catch(...) { return @{}; }
}
NSDictionary<NSString *,NSString *> *SIFASMVBindingsSifacRuntime(void) {
    std::string set;
    const char *origin=sifacCues::origin(&set);
    NSString *folder=@(set.c_str()), *tables=SIFAC_RENDER ? @"yes" : @"no";
    return set.empty()||!folder ? @{@"tables":tables} :
        @{@"tables":tables,@"folder":folder,@"set":folder.lastPathComponent,@"origin":@(origin)};
}
uint64_t SIFASMVBindingsMeasuredFrames(void) { return queueOnUnityThread()&&deviceCheck::measuring?deviceCheck::meter.frames:0; }
NSDictionary<NSString *,NSNumber *> *SIFASMVBindingsMeasureFrames(BOOL measure) {
    if(!queueOnUnityThread())return @{};
    if (measure) { playbackGaze={};exportGaze={}; }
    const auto meter=deviceCheck::meter;
    deviceCheck::measuring=measure;
    deviceCheck::meter={};
    return @{@"frames":@(meter.frames),@"seconds":@(meter.seconds()),@"rate":@(meter.rate()),
             @"longest_ms":@(meter.longest*1000),@"over_50_ms":@(meter.slow)};
}
