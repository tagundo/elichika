#if !ELICHIKA_SIMULATOR_PROBE
#error SimulatorProbe is test-only and must never be compiled into a game IPA.
#endif
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import "../ElichikaHost.h"
#import "../ElichikaPythonRuntime.h"
#include "../ProbeBudget.hpp"
#include <stdio.h>

// Fixed diagnostic markers only. They cannot advance a stage or grant readiness.
static void ELProbeStartupMarker(const char *stage) {
    fprintf(stderr,"ELICHIKA_SIMULATOR_STARTUP %s\n",stage);
    fflush(stderr);
}

static NSUInteger ELFakeGameStarts;

static UIView *ELProbeView(UIView *root, NSString *identifier) {
    if ([root.accessibilityIdentifier isEqualToString:identifier]) return root;
    for (UIView *child in root.subviews)
        if (UIView *match=ELProbeView(child,identifier)) return match;
    return nil;
}

static BOOL ELProbeVisible(UIView *view) {
    if (!view.window) return NO;
    for (UIView *ancestor=view; ancestor; ancestor=ancestor.superview)
        if (ancestor.hidden || ancestor.alpha<=0.01) return NO;
    return YES;
}

typedef void (^ELProbeNativePicker)(int32_t live, int32_t difficulty, int32_t stage,
                                    void (^completion)(NSString *error));

@protocol ELProbeNativeCatalog <NSObject>
@property(nonatomic,copy) ELProbeNativePicker openPicker;
- (void)receiveCatalog:(NSDictionary *)catalog;
@end

static BOOL ELProbeNativeMVSelection(UIView *view, UITableView *songs, UIButton *open) {
    id<ELProbeNativeCatalog> panel=(id<ELProbeNativeCatalog>)view;
    if (![panel respondsToSelector:@selector(receiveCatalog:)] || ![panel respondsToSelector:@selector(openPicker)]) return NO;
    ELProbeNativePicker original=panel.openPicker;
    if (!original) return NO;
    // The GL Umi 10004 special variant uses distinct picker, asset and scene IDs.
    // Supply catalog metadata to UIKit, substituting only the native picker at the boundary.
    [panel receiveCatalog:@{@"songs":@[
        @{@"id":@12035,@"title":@"I'm Still...",@"variants":@[
            @{@"id":@1203503,@"source":@"mv",@"label":@"Special Stage",@"nativeDifficultyId":@12035301,
              @"pickerStageId":@1000601,@"stageId":@1000601}]},
        @{@"id":@10004,@"title":@"Yuuki no Reason",@"variants":@[
            @{@"id":@1000401,@"source":@"mv",@"label":@"First Stage",@"nativeDifficultyId":@10004101,
              @"pickerStageId":@1000702,@"stageId":@1000702},
            @{@"id":@1000403,@"source":@"mv",@"label":@"Special Stage",@"nativeDifficultyId":@10004301,
              @"pickerStageId":@1000401,@"stageId":@1000301},
            @{@"id":@1000404,@"source":@"difficulty",@"label":@"Rhythm Game Only",@"nativeDifficultyId":@10004401,
              @"pickerStageId":@1000702,@"stageId":@1000702}]}]}];
    if ([songs.dataSource tableView:songs numberOfRowsInSection:0]!=2) return NO;
    NSIndexPath *second=[NSIndexPath indexPathForRow:1 inSection:0];
    [songs.delegate tableView:songs didSelectRowAtIndexPath:second];
    if ([songs.dataSource tableView:songs numberOfRowsInSection:0]!=2 || open.enabled || !ELProbeVisible(open)) return NO;
    [songs.delegate tableView:songs didSelectRowAtIndexPath:second];
    if (!open.enabled) return NO;
    __block NSUInteger calls=0;
    __block BOOL matched=NO;
    panel.openPicker=^(int32_t live,int32_t difficulty,int32_t stage,void (^finished)(NSString *)) {
        ++calls;
        matched=live==10004 && difficulty==10004301 && stage==1000401;
        finished(@"Simulator picker fixture");
    };
    [open sendActionsForControlEvents:UIControlEventTouchUpInside];
    panel.openPicker=original;
    return calls==1 && matched && open.enabled;
}

static void ELProbeTimelineDestination(WKWebView *editor, NSString *document, NSTimeInterval deadline,
                                       void (^completion)(BOOL)) {
    if (NSProcessInfo.processInfo.systemUptime>=deadline) { completion(NO); return; }
    [editor evaluateJavaScript:@"({document:window.__elichikaNativeDocument,section:window.ElichikaNavigation?.currentSection()})"
        completionHandler:^(id value, NSError *error) {
        if (error || ![value isKindOfClass:NSDictionary.class] || ![value[@"document"] isEqual:document]) {
            completion(NO); return;
        }
        if (ELProbeVisible(editor) && [value[@"section"] isEqual:@"mv"]) { completion(YES); return; }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_MSEC*100),dispatch_get_main_queue(),^{
            ELProbeTimelineDestination(editor,document,deadline,completion);
        });
    }];
}

// Use the production UIView controls and their actions in the retained host.
// This Simulator target supplies a fake game; only a real device can prove Unity playback.
static void ELProbeNativeMVDestination(void (^completion)(NSDictionary *)) {
    UIViewController *presenter=ElichikaHostPresenter();
    if ([presenter isKindOfClass:UINavigationController.class])
        presenter=((UINavigationController *)presenter).visibleViewController;
    UIView *view=presenter.view;
    UIButton *destination=(UIButton *)ELProbeView(view,@"elichika.destination.mv");
    NSDictionary *documents=[presenter respondsToSelector:NSSelectorFromString(@"sectionWebViews")]
        ? [presenter valueForKey:@"sectionWebViews"] : nil;
    WKWebView *editor=documents[@3];
    NSMutableDictionary *result=[@{ @"scope":@"SIMULATOR_NATIVE_MV_ROUTE_ONLY", @"actual_unity_playback":@NO,
        @"native_default":@NO, @"selection_forwarded":@NO, @"editor_explicit_and_retained":@NO, @"reselect_native_default":@NO } mutableCopy];
    if (![destination isKindOfClass:UIButton.class] || !destination.enabled || !editor || !view.window) {
        completion(result); return;
    }
    [editor evaluateJavaScript:@"window.__elichikaNativeDocument" completionHandler:^(id document, NSError *error) {
        if (error || ![document isKindOfClass:NSString.class] || ![document length]) { completion(result); return; }
        [destination sendActionsForControlEvents:UIControlEventTouchUpInside];
        UIView *native=ELProbeView(view,@"elichika.nativeMV");
        UITableView *songs=(UITableView *)ELProbeView(native,@"elichika.nativeMV.songs");
        UIButton *open=(UIButton *)ELProbeView(native,@"elichika.nativeMV.open");
        UIButton *timeline=(UIButton *)ELProbeView(native,@"elichika.nativeMV.timeline");
        BOOL nativeDefault=ELProbeVisible(native) && [songs isKindOfClass:UITableView.class] && ELProbeVisible(songs) &&
            [open isKindOfClass:UIButton.class] && !open.enabled && !ELProbeVisible(editor) &&
            [timeline isKindOfClass:UIButton.class] && timeline.enabled && ELProbeVisible(timeline);
        result[@"native_default"]=@(nativeDefault);
        if (!nativeDefault) { completion(result); return; }
        result[@"selection_forwarded"]=@(ELProbeNativeMVSelection(native,songs,open));
        [timeline sendActionsForControlEvents:UIControlEventTouchUpInside];
        ELProbeTimelineDestination(editor,document,NSProcessInfo.processInfo.systemUptime+3,^(BOOL explicitEditor) {
            result[@"editor_explicit_and_retained"]=@(explicitEditor && !ELProbeVisible(native));
            [destination sendActionsForControlEvents:UIControlEventTouchUpInside];
            result[@"reselect_native_default"]=@(ELProbeVisible(ELProbeView(view,@"elichika.nativeMV")) && !ELProbeVisible(editor));
            completion([result copy]);
        });
    }];
}

@interface ELProbeGame : NSObject
- (void)startUnity:(UIApplication *)application;
@end
@implementation ELProbeGame
- (void)startUnity:(UIApplication *)application { (void)application; ++ELFakeGameStarts; }
@end
// Test-only stand-in for the dated client's registered Objective-C UI API.
// It exercises the real host integration, never Unity camera or game playback.
@interface ELProbeClientDecoy : NSObject <UIGestureRecognizerDelegate>
- (void)showSettings;
@end
@implementation ELProbeClientDecoy
- (void)showSettings {}
@end
@interface SIFASFeatures : NSObject <UIGestureRecognizerDelegate>
@property(nonatomic,strong) UIButton *button;
@property(nonatomic,strong) UILongPressGestureRecognizer *shortcut;
@property(nonatomic,strong) UIButton *decoyButton;
@property(nonatomic,strong) UILongPressGestureRecognizer *decoyShortcut;
@property(nonatomic,strong) ELProbeClientDecoy *decoyTarget;
@property(nonatomic,assign) NSUInteger pollCalls;
@property(nonatomic,assign) NSUInteger settingsCalls;
@property(nonatomic,assign) NSUInteger cameraCalls;
@property(nonatomic,assign) NSUInteger orientationCalls;
- (instancetype)initWithRootView:(UIView *)root;
- (void)poll:(NSTimer *)timer;
- (void)showSettings;
- (void)showCamera;
- (void)showOrientation;
- (NSDictionary *)probeCounters;
@end
@implementation SIFASFeatures
- (instancetype)initWithRootView:(UIView *)root {
    if ((self=[super init])) {
        _decoyTarget=[ELProbeClientDecoy new];
        _decoyButton=[UIButton buttonWithType:UIButtonTypeSystem];
        _decoyButton.accessibilityIdentifier=@"SIFASFeatures.Settings";
        [_decoyButton addTarget:_decoyTarget action:@selector(showSettings) forControlEvents:UIControlEventTouchUpInside];
        [root addSubview:_decoyButton];
        _decoyShortcut=[[UILongPressGestureRecognizer alloc] initWithTarget:_decoyTarget action:@selector(showSettings)];
        _decoyShortcut.delegate=_decoyTarget; [root addGestureRecognizer:_decoyShortcut];
        _button=[UIButton buttonWithType:UIButtonTypeSystem];
        _button.accessibilityIdentifier=@"SIFASFeatures.Settings";
        [_button addTarget:self action:@selector(showSettings) forControlEvents:UIControlEventTouchUpInside];
        [root addSubview:_button];
        _shortcut=[[UILongPressGestureRecognizer alloc] initWithTarget:self action:@selector(showSettings)];
        _shortcut.delegate=self; [root addGestureRecognizer:_shortcut];
    }
    return self;
}
- (void)poll:(NSTimer *)timer {
    (void)timer; ++_pollCalls;
    // The original client moves its controls to the current key-window root.
    // Include same-looking unrelated controls to test precise owner matching.
    UIView *root=UIApplication.sharedApplication.keyWindow.rootViewController.view;
    if (root && _button.superview!=root) {
        [root addSubview:_decoyButton]; [root addGestureRecognizer:_decoyShortcut];
        [root addSubview:_button]; [root addGestureRecognizer:_shortcut];
    }
    _button.hidden=NO; _shortcut.enabled=YES;
}
- (void)showSettings { ++_settingsCalls; }
- (void)showCamera { ++_cameraCalls; }
- (void)showOrientation { ++_orientationCalls; }
- (NSDictionary *)probeCounters {
    return @{@"poll":@(_pollCalls),@"settings":@(_settingsCalls),@"camera":@(_cameraCalls),
        @"orientation":@(_orientationCalls),@"button_hidden":@(_button.hidden),
        @"shortcut_enabled":@(_shortcut.enabled),@"decoy_button_hidden":@(_decoyButton.hidden),
        @"decoy_shortcut_enabled":@(_decoyShortcut.enabled)};
}
@end
@interface ELProbeDelegate : UIResponder <UIApplicationDelegate> {
    elichika::ProbeBudget _budget;
}
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,strong) ELProbeGame *game;
@property(nonatomic,strong) SIFASFeatures *clientFeatures;
@property(nonatomic,strong) NSTimer *timer;
@property(nonatomic,assign) BOOL finishing;
@property(nonatomic,assign) NSTimeInterval began;
@property(nonatomic,assign) NSTimeInterval lastHeartbeat;
@property(nonatomic,assign) NSUInteger launchNumber;
@property(nonatomic,assign) BOOL completed;
@property(nonatomic,assign) BOOL parityProbe;
@property(nonatomic,copy) NSString *detail;
@property(nonatomic,strong) NSMutableArray *timingEvents;
- (void)advanceStage:(NSString *)name entered:(NSTimeInterval)entered;
@end
@implementation ELProbeDelegate
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    (void)options;
    ELProbeStartupMarker("delegate_entry");
    self.began=NSProcessInfo.processInfo.systemUptime;
    const BOOL coreOnly=[NSProcessInfo.processInfo.arguments containsObject:@"--elichika-core-probe"];
    self.parityProbe=[NSProcessInfo.processInfo.arguments containsObject:@"--elichika-parity-probe"];
    _budget=elichika::ProbeBudget(self.began,coreOnly,self.parityProbe);
    self.detail=@""; self.timingEvents=[NSMutableArray new];
    for (NSString *argument in NSProcessInfo.processInfo.arguments) {
        if ([argument isEqual:@"--elichika-probe-launch=1"]) self.launchNumber=1;
        if ([argument isEqual:@"--elichika-probe-launch=2"]) self.launchNumber=2;
    }
    __weak ELProbeDelegate *weakSelf=self;
    ElichikaHostSetProbeStageHandler(^(NSString *stage,NSTimeInterval entered) {
        ELProbeDelegate *strong=weakSelf;
        // Worker completion is recorded only when its returned result reaches
        // the callback below; an error path cannot skip successful stages.
        if (strong && !strong.completed && ![stage isEqual:@"python_complete"]) [strong advanceStage:stage entered:entered];
    });
    [self recordTimingAt:self.began]; [self progress:@"running"];
    // UIKit construction is charged to the same already-started 240/600 clock.
    _window=[[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    UIViewController *controller=[UIViewController new]; controller.view.backgroundColor=UIColor.systemBackgroundColor;
    _window.rootViewController=controller; [_window makeKeyAndVisible];
    self.clientFeatures=[[SIFASFeatures alloc] initWithRootView:controller.view];
    ELProbeStartupMarker("window_ready");
    if (coreOnly && self.parityProbe) {
        [self write:[@{@"schema":@1,@"phase":@"error",@"probe_pass":@NO,
            @"error":@"The management UI proof requires the full tools runtime, not core-only mode."} mutableCopy]];
        return YES;
    }
    if (!self.launchNumber) {
        [self write:[@{@"schema":@1,@"phase":@"error",@"probe_pass":@NO,@"error":@"The cold-launch index is missing."} mutableCopy]];
        return YES;
    }
    self.game=[ELProbeGame new];
    ElichikaHostInstallForProbe(ELProbeGame.class);
    [self.game startUnity:application]; // actual host must hold this call
    self.timer=[NSTimer scheduledTimerWithTimeInterval:0.5 target:self selector:@selector(observe) userInfo:nil repeats:YES];
    return YES;
}
- (void)recordTimingAt:(NSTimeInterval)entered {
    [self.timingEvents addObject:@{@"stage":[NSString stringWithUTF8String:_budget.stage().name],@"detail":self.detail ?: @"",
        @"elapsed_seconds":@(entered-_budget.start())}];
}
- (void)progress:(NSString *)status {
    const double now=NSProcessInfo.processInfo.systemUptime;
    NSDictionary *value=@{@"schema":@1,@"probe_kind":@"native-simulator-progress",@"launch_number":@(self.launchNumber),
        @"sequence":@(_budget.sequence()),@"stage":[NSString stringWithUTF8String:_budget.stage().name],@"detail":self.detail ?: @"",
        @"status":status,@"elapsed_seconds":@(now-_budget.start()),@"stage_elapsed_seconds":@(now-_budget.entered()),
        @"stage_budget_seconds":@(_budget.stage().seconds),@"start_uptime_seconds":@(_budget.start()),
        @"stage_enter_uptime_seconds":@(_budget.entered()),@"sample_uptime_seconds":@(now)};
    NSString *path=[NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject stringByAppendingPathComponent:@"elichika-simulator-progress.json"];
    NSData *data=[NSJSONSerialization dataWithJSONObject:value options:0 error:NULL];
    if (!data || data.length>8192 || ![data writeToFile:path options:NSDataWritingAtomic error:NULL])
        NSLog(@"ELICHIKA_SIMULATOR_PROGRESS_WRITE_FAILED");
    self.lastHeartbeat=now;
}
- (void)advanceStage:(NSString *)name {
    [self advanceStage:name entered:NSProcessInfo.processInfo.systemUptime];
}
- (void)advanceStage:(NSString *)name entered:(NSTimeInterval)entered {
    if (self.completed) return;
    const int previous=_budget.index(); NSString *previousDetail=self.detail;
    if (!_budget.advanceAt(name.UTF8String,entered,NSProcessInfo.processInfo.systemUptime)) {
        NSMutableDictionary *failure=[[NSJSONSerialization JSONObjectWithData:[ElichikaHostDiagnosticsJSON() dataUsingEncoding:NSUTF8StringEncoding] options:NSJSONReadingMutableContainers error:NULL] mutableCopy];
        failure[@"probe_pass"]=@NO; failure[@"phase"]=@"error"; failure[@"error"]=@"Probe stage order or fixed deadline was violated.";
        [self write:failure]; return;
    }
    NSString *canonical=[NSString stringWithUTF8String:_budget.stage().name];
    self.detail=[name isEqual:canonical] ? @"" : name;
    if (previous!=_budget.index() || ![previousDetail isEqual:self.detail]) [self recordTimingAt:entered];
    [self progress:@"running"];
}
- (void)write:(NSMutableDictionary *)result {
    if (self.completed) return;
    self.completed=YES; [self.timer invalidate];
    if ([result[@"probe_pass"] boolValue]) {
        if (!_budget.advance("complete",NSProcessInfo.processInfo.systemUptime)) {
            result[@"probe_pass"]=@NO; result[@"phase"]=@"error"; result[@"error"]=@"Probe deadline expired before its final receipt.";
        } else { self.detail=@""; [self recordTimingAt:_budget.entered()]; }
    }
    // Publish the final stage before receipt serialization or filesystem I/O.
    // The independent runner enforces this fixed five-second stage even if the
    // main thread stalls, and cannot accept a JSON file until complete/complete.
    [self progress:[result[@"probe_pass"] boolValue] ? @"running" : @"failed"];
    result[@"fake_game_start_count"]=@(ELFakeGameStarts);
    if (self.parityProbe) result[@"management_ui_required"]=@YES;
    result[@"probe_kind"]=@"native-simulator-real-backend-fake-game";
    NSDictionary *configuration=ElichikaHostConfiguration();
    NSFileManager *manager=NSFileManager.defaultManager;
    NSString *documents=[manager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject.path.stringByResolvingSymlinksInPath;
    NSString *support=[manager URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject.path.stringByResolvingSymlinksInPath;
    NSDictionary *expected=@{@"data_root":[support stringByAppendingPathComponent:@"Elichika/data"],
        @"packs_root":[documents stringByAppendingPathComponent:@"Elichika/packs"],
        @"imports_root":[documents stringByAppendingPathComponent:@"Elichika/imports"]};
    BOOL storageValid=YES;
    for (NSString *key in expected) {
        NSString *actual=[configuration[key] stringByStandardizingPath].stringByResolvingSymlinksInPath;
        BOOL directory=NO;
        if (![actual isEqual:expected[key]] || ![manager fileExistsAtPath:actual isDirectory:&directory] || !directory) storageValid=NO;
    }
    result[@"storage_paths_valid"]=@(storageValid);
    result[@"storage_layout"]=@{@"data_relative_application_support":@"Elichika/data",@"packs_relative_documents":@"Elichika/packs",@"imports_relative_documents":@"Elichika/imports"};
    if (!storageValid) {
        result[@"probe_pass"]=@NO; result[@"phase"]=@"error";
        if (![result[@"error"] length]) result[@"error"]=@"The actual native storage configuration failed its Documents contract.";
    }
    result[@"probe_timing"]=@{@"elapsed_seconds":@(NSProcessInfo.processInfo.systemUptime-_budget.start()),
        @"absolute_budget_seconds":@600,@"final_stage":[NSString stringWithUTF8String:_budget.stage().name],@"events":self.timingEvents};
    NSString *path=[NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject stringByAppendingPathComponent:@"elichika-simulator-probe.json"];
    NSData *data=[NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingPrettyPrinted error:NULL];
    BOOL written=data && [data writeToFile:path options:NSDataWritingAtomic error:NULL];
    if ([result[@"probe_pass"] boolValue] && (!written || _budget.expired(NSProcessInfo.processInfo.systemUptime))) {
        result[@"probe_pass"]=@NO; result[@"phase"]=@"error";
        result[@"error"]=written ? @"Probe deadline expired while writing its final receipt." : @"Could not write the final probe receipt.";
        data=[NSJSONSerialization dataWithJSONObject:result options:NSJSONWritingPrettyPrinted error:NULL];
        [data writeToFile:path options:NSDataWritingAtomic error:NULL];
    }
    _budget.seal();
    [self progress:[result[@"probe_pass"] boolValue] ? @"complete" : @"failed"];
    NSLog(@"ELICHIKA_SIMULATOR_PROBE_JSON %@",[[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding]);
    [self.timer invalidate];
}
- (void)observe {
    if (self.completed) return;
    const double now=NSProcessInfo.processInfo.systemUptime;
    if (_budget.expired(now)) {
        NSMutableDictionary *failure=[[NSJSONSerialization JSONObjectWithData:[ElichikaHostDiagnosticsJSON() dataUsingEncoding:NSUTF8StringEncoding] options:NSJSONReadingMutableContainers error:NULL] mutableCopy];
        failure[@"probe_pass"]=@NO; failure[@"phase"]=@"error";
        failure[@"error"]=[NSString stringWithFormat:@"Probe deadline exceeded in %@.",[NSString stringWithUTF8String:_budget.stage().name]];
        [self write:failure]; return;
    }
    if (now-self.lastHeartbeat>=2) [self progress:@"running"];
    if (self.finishing) return;
    NSMutableDictionary *status=[[NSJSONSerialization JSONObjectWithData:[ElichikaHostDiagnosticsJSON() dataUsingEncoding:NSUTF8StringEncoding] options:NSJSONReadingMutableContainers error:NULL] mutableCopy];
    if ([status[@"phase"] isEqual:@"error"]) {
        self.finishing=YES; status[@"probe_pass"]=@NO;
        [self write:status]; return;
    }
    if (![status[@"phase"] isEqual:@"running"] || ELFakeGameStarts!=1) return;
    self.finishing=YES;
    [self advanceStage:@"native_health"]; if (self.completed) return;
    NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:[NSURL URLWithString:@"http://127.0.0.1:8080/__elichika/health"]];
    [request setValue:[@"Bearer " stringByAppendingString:ElichikaHostConfiguration()[@"ready_token"]] forHTTPHeaderField:@"Authorization"];
    request.timeoutInterval=15;
    [[[NSURLSession sharedSession] dataTaskWithRequest:request completionHandler:^(NSData *data,NSURLResponse *response,NSError *error) {
        NSDictionary *health=data ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        BOOL valid=!error && [(NSHTTPURLResponse *)response statusCode]==200 && [health[@"ready"] boolValue];
        dispatch_async(dispatch_get_main_queue(),^{
            if (self.completed) return;
            status[@"authenticated_go_health"]=@(valid);
            if (!valid) {
                status[@"probe_pass"]=@NO; status[@"phase"]=@"error";
                status[@"error"]=error.localizedDescription ?: @"Authenticated Go health failed.";
                [self write:status]; return;
            }
            [self advanceStage:@"tls"]; if (self.completed) return;
            ElichikaPythonCall(@"probe",^(NSDictionary *probe) {
                if (self.completed) return;
                BOOL tls=[probe[@"tls_probe"] boolValue];
                NSDictionary *dependencies=[probe[@"dependencies"] isKindOfClass:NSDictionary.class] ? probe[@"dependencies"] : @{};
                NSDictionary *runtime=[probe[@"runtime"] isKindOfClass:NSDictionary.class] ? probe[@"runtime"] : @{};
                NSDictionary *tools=[probe[@"tools_probe"] isKindOfClass:NSDictionary.class] ? probe[@"tools_probe"] : @{};
                BOOL dependenciesReady=[status[@"core_only"] boolValue] || [dependencies[@"ready"] boolValue];
                status[@"tls_probe"]=@(tls);
                status[@"runtime_probe"]=@{@"tls_probe":@(tls),@"tls_status":probe[@"tls_status"] ?: @0,
                    @"tls_error":probe[@"tls_error"] ?: @"",@"dependencies":dependencies,@"tools_probe":tools,
                    @"ready":@([probe[@"ready"] boolValue])};
                status[@"probe_pass"]=@([probe[@"ready"] boolValue] && tls && dependenciesReady && [runtime[@"ready"] boolValue] && ELFakeGameStarts==1);
                if (![status[@"probe_pass"] boolValue]) {
                    status[@"phase"]=@"error"; status[@"error"]=@"The real Python/TLS runtime probe failed.";
                    [self write:status]; return;
                }
                [self advanceStage:@"python_complete"]; if (self.completed) return;
                if ([status[@"core_only"] boolValue]) {
                    status[@"web_storage_probe"]=@{@"ready":@NO,@"actual_management_webview":@NO,@"skipped_core_only":@YES};
                    [self write:status]; return;
                }
                ElichikaHostProbeWebStorage(self.launchNumber,^(NSDictionary *storage) {
                    if (self.completed) return;
                    status[@"web_storage_probe"]=storage;
                    if (![storage[@"ready"] boolValue]) {
                        status[@"probe_pass"]=@NO; status[@"phase"]=@"error";
                        status[@"error"]=@"The actual management WebView failed its cold-launch preferences persistence check.";
                        [self write:status]; return;
                    }
                    if (!self.parityProbe) { [self write:status]; return; }
                    ElichikaHostProbeManagement(^(NSDictionary *management) {
                        if (self.completed) return;
                        NSDictionary *reply=[management isKindOfClass:NSDictionary.class] ? management : @{};
                        status[@"management_ui_probe"]=reply;
                        BOOL managementReady=[management isKindOfClass:NSDictionary.class];
                        for (NSString *key in @[@"ready",@"actual_management_webview",@"page_loaded",@"javascript_ready",
                            @"state_fetch",@"controls_present",@"native_binding",@"retained_panels",@"go_stopped",@"offline_accounts",@"server_restarted"])
                            managementReady=managementReady && [reply[key] isEqual:@YES];
                        id detail=reply[@"error"];
                        BOOL noError=!detail || detail==NSNull.null || [detail isEqual:@NO]
                            || ([detail isKindOfClass:NSString.class] && ![detail length]);
                        managementReady=managementReady && noError && ELFakeGameStarts==1;
                        status[@"probe_pass"]=@(managementReady);
                        if (!managementReady) {
                            status[@"phase"]=@"error";
                            status[@"error"]=[detail isKindOfClass:NSString.class] && [detail length]
                                ? detail : @"The actual management WebView failed its stop/start and native-binding proof.";
                        }
                        if (!managementReady) { [self write:status]; return; }
                        ElichikaHostProbeUnifiedMenu(self.clientFeatures,^(NSDictionary *menu) {
                            if (self.completed) return;
                            status[@"unified_menu_probe"]=menu ?: @{};
                            BOOL ready=[menu[@"ready"] isEqual:@YES] && [menu[@"fake_client_controls"] isEqual:@YES]
                                && [menu[@"real_game_fov"] isEqual:@NO];
                            if (!ready) {
                                status[@"probe_pass"]=@NO; status[@"phase"]=@"error";
                                status[@"error"]=[menu[@"error"] isKindOfClass:NSString.class] && [menu[@"error"] length]
                                    ? menu[@"error"] : @"The actual UIKit unified-menu fixture failed.";
                                [self write:status]; return;
                            }
                            ELProbeNativeMVDestination(^(NSDictionary *route) {
                                if (self.completed) return;
                                status[@"native_mv_route_probe"]=route;
                                for (NSString *key in @[@"native_default",@"selection_forwarded",@"editor_explicit_and_retained",@"reselect_native_default"]) {
                                    if ([route[key] isEqual:@YES]) continue;
                                    status[@"probe_pass"]=@NO; status[@"phase"]=@"error";
                                    status[@"error"]=[@"Native 3D MV navigation failed at " stringByAppendingString:key]; break;
                                }
                                [self write:status];
                            });
                        });
                    });
                });
            });
        });
    }] resume];
}
@end
int main(int argc,char *argv[]) {
    ELProbeStartupMarker("main_entry");
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(ELProbeDelegate.class)); }
}
