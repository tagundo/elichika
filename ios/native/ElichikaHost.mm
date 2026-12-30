#import "ElichikaHost.h"
#import "ElichikaPageDownload.hpp"
#import "SIFASMVClientMenu.hpp"
#import "SIFASMVDeviceCheck.h"
#import "SIFASMVDeviceLanguage.h"
#import "ElichikaPythonRuntime.h"
#import "SIFASMVExportSession.h"
#import "SIFASMVExportBindings.h"
#include "SIFASMVStageSlots.hpp"
#include "HostCore.hpp"
#include "NavigationPolicy.hpp"
#include "SIFASMVInlineViewport.hpp"
#include "SIFASProfile.h"
#include "RSAPublicKey.hpp"
#include "CandidatePolicy.hpp"
#if ELICHIKA_SIMULATOR_PROBE
#include "ProbeBudget.hpp"
#endif
#import <WebKit/WebKit.h>
#import <Security/Security.h>
#import <CommonCrypto/CommonDigest.h>
#import <CoreFoundation/CoreFoundation.h>
#import <dispatch/dispatch.h>
#import <objc/runtime.h>
#import <mach-o/dyld.h>
#import <mach-o/loader.h>
#import <mach/vm_prot.h>
#include <dlfcn.h>
#include <cstring>
#include <cstdlib>
#include <unistd.h>

static elichika::HostCore &ELCore(void) { static elichika::HostCore value; return value; }
static IMP ELOriginalStart;
static BOOL ELGateInstalled, ELProfileSupported, ELPollPending, ELBootstrapStarted;
static id ELCapturedController, ELCapturedApplication;
static SEL ELStartSelector;
static NSDictionary *ELConfiguration, *ELRuntimeStatus;
static NSString *ELHookError, *ELProgress;
static NSString *ELClientRegion;
static BOOL ELRoutingPrepared;
static BOOL ELExperimentalArchivePending;
static BOOL ELStorageError;
#if ELICHIKA_SIMULATOR_PROBE
static void (^ELProbeStageHandler)(NSString *stage,NSTimeInterval entered);
static NSString *ELProbeJavaScriptFailure(NSString *context,NSError *error) {
    if (!error) return context;
    id exception=error.userInfo[@"WKJavaScriptExceptionMessage"];
    NSString *detail=[exception isKindOfClass:NSString.class] ? exception : error.localizedDescription;
    if (detail.length>512) detail=[detail substringToIndex:512];
    return [NSString stringWithFormat:@"%@ (%@ %ld): %@",context,error.domain,(long)error.code,detail ?: @""];
}
#endif
static NSTimer *ELPollTimer;
static UIWindow *ELPanelWindow;
static UIButton *ELMenuButton;
static __weak UIWindow *ELGameWindow;
static __weak UILongPressGestureRecognizer *ELMenuRestoreHold;
static NSString *const ELCornerHoldPointsKey=@"SIFASCornerHoldPoints";
static NSString *const ELCornerHoldMillisecondsKey=@"SIFASCornerHoldMilliseconds";
static id ELMenuTarget(void);
static void ELRefreshMenu(void);
static NSDictionary *ELChooseAssetDirectory(NSError **error);
static NSDictionary *ELRestoreAssetDirectory(NSError **error);
static NSInteger ELDocumentChoice(NSString *title,NSString *message,NSArray<NSString *> *choices);
static NSURL *ELActiveLibraryURL;
static NSMutableArray<NSURL *> *ELHeldScopes;
static NSString *const ELAssetBookmarkKey=@"ElichikaAssetDirectoryBookmark";
static NSString *const ELAssetPathKey=@"ElichikaAssetDirectoryPath";
static NSString *const ELShowServerButtonKey=@"ElichikaShowServerButton";
static elichika::ServerButtonPolicy &ELButtonPolicy(void) {
    static elichika::ServerButtonPolicy policy; static BOOL loaded;
    if (!loaded) { NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;
        policy.load([defaults objectForKey:ELShowServerButtonKey]!=nil,[defaults boolForKey:ELShowServerButtonKey]); loaded=YES; }
    return policy;
}
static NSString *const ELAppUILanguageKey=@"ElichikaAppUILanguage";
static BOOL ELAppUILanguageAllowed(id language) {
    return [language isKindOfClass:NSString.class] &&
        ([language isEqual:@"en"] || [language isEqual:@"ko"] || [language isEqual:@"ja"]);
}
NSString *ElichikaHostUILanguage(void) {
    id stored=[NSUserDefaults.standardUserDefaults objectForKey:ELAppUILanguageKey];
    if (ELAppUILanguageAllowed(stored)) return stored;
    // The configuration only holds the languages of the server pages; the exporter also has Chinese.
    NSString *chosen=ELConfiguration[@"language_preference"];
    if (chosen.length && ![chosen isEqual:@"auto"]) return chosen;
    return SIFASMVDeviceLanguage();
}
// The app and its pages have Korean, Japanese and English.
static NSString *ELAppUILanguage(void) {
    NSString *language=ElichikaHostUILanguage();
#if defined(SIFAS_MV_JP)
    return [language hasPrefix:@"ko"] ? @"ko" : ([language hasPrefix:@"en"] ? @"en" : @"ja");
#else
    return [language hasPrefix:@"ko"] ? @"ko" : ([language hasPrefix:@"ja"] ? @"ja" : @"en");
#endif
}
static NSString *ELButtonText(NSString *english,NSString *korean,NSString *japanese,NSString *traditional=nil) {
    if (traditional && ELMVLanguageIndex()==3) return ELMVChineseScript(traditional);
    NSString *language=ELAppUILanguage();
    return [language isEqual:@"ko"] ? korean : ([language isEqual:@"ja"] ? japanese : english);
}

// Same surfaces as the embedded editor and management pages.
static UIColor *ELPanelSurface(BOOL raised) {
    return [UIColor colorWithDynamicProvider:^UIColor *(UITraitCollection *traits) {
        BOOL dark=traits.userInterfaceStyle==UIUserInterfaceStyleDark;
        unsigned rgb=dark ? (raised ? 0x1d212a : 0x14161b) : (raised ? 0xffffff : 0xf5f6f8);
        return [UIColor colorWithRed:((rgb>>16)&255)/255.0 green:((rgb>>8)&255)/255.0 blue:(rgb&255)/255.0 alpha:1];
    }];
}
static NSString *ELServerStateTitle(NSString *state) {
    if ([state isEqual:@"starting"]) return ELButtonText(@"starting",@"시작 중",@"起動中",@"啟動中");
    if ([state isEqual:@"ready"] || [state isEqual:@"running"]) return ELButtonText(@"running",@"실행 중",@"稼働中",@"執行中");
    if ([state isEqual:@"stopping"]) return ELButtonText(@"stopping",@"중지 중",@"停止中",@"正在停止");
    if ([state isEqual:@"failed"]) return ELButtonText(@"failed",@"시작 실패",@"起動失敗",@"啟動失敗");
    if (!state.length || [state isEqual:@"stopped"]) return ELButtonText(@"stopped",@"중지됨",@"停止",@"已停止");
    return state;
}
static double ELCornerHoldPreference(NSString *key) {
    id value=[NSUserDefaults.standardUserDefaults objectForKey:key];
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value)==CFBooleanGetTypeID()) return 0;
    return [value doubleValue];
}
static elichika::UnifiedCornerHold ELConfiguredCornerHold(void) {
    return elichika::UnifiedCornerHold::fromPreferences(ELCornerHoldPreference(ELCornerHoldPointsKey),
                                                       ELCornerHoldPreference(ELCornerHoldMillisecondsKey));
}
static NSString *ELCornerDurationLabel(long milliseconds) {
    NSString *seconds=[NSString stringWithUTF8String:elichika::corner::seconds(milliseconds).c_str()];
    return [NSString stringWithFormat:ELButtonText(milliseconds==1000 ? @"%@ second" : @"%@ seconds",@"%@초",@"%@秒",@"%@ 秒"),seconds];
}
static NSString *ELCornerAreaLabel(long points) {
    return points ? [NSString stringWithFormat:@"%ld × %ld pt",points,points]
        : ELButtonText(@"Default area",@"기본 영역",@"既定の範囲",@"預設範圍");
}
NSString *ElichikaHostCornerHoldHint(void) {
    return [NSString stringWithFormat:ELButtonText(@"Hold the upper-right corner for %@ to reopen server and game settings.",
        @"오른쪽 위를 %@간 길게 누르면 서버·게임 설정을 다시 열 수 있습니다.",
        @"右上を%@長押しすると、サーバー・ゲーム設定を再び開けます。",
        @"長按右上角 %@ 即可重新開啟伺服器與遊戲設定。"),ELCornerDurationLabel(ELConfiguredCornerHold().milliseconds)];
}

// PlayCover converts this iOS binary to Catalyst after compilation. Select
// bookmark options at runtime: the public Foundation flag values are stable,
// while their SDK names are unavailable when compiling the iOS slice.
static NSURLBookmarkCreationOptions ELAssetBookmarkCreationOptions(void) {
    return [NSProcessInfo.processInfo isMacCatalystApp] ? (NSURLBookmarkCreationOptions)(1UL << 11)
        : NSURLBookmarkCreationMinimalBookmark;
}
static NSURLBookmarkResolutionOptions ELAssetBookmarkResolutionOptions(NSString *mode) {
    return NSURLBookmarkResolutionWithoutUI | ([NSProcessInfo.processInfo isMacCatalystApp] && [mode isEqual:@"mac_security_scoped"]
        ? (NSURLBookmarkResolutionOptions)(1UL << 10) : 0);
}
static NSError *ELAssetFolderError(NSString *action,NSString *path,NSError *underlying) {
    NSString *detail=underlying ? [NSString stringWithFormat:@" (%@ %ld): %@",underlying.domain,
        (long)underlying.code,underlying.localizedDescription] : @"";
    NSMutableDictionary *info=[@{NSLocalizedDescriptionKey:[NSString stringWithFormat:@"%@\n%@%@",
        action,path ?: @"",detail]} mutableCopy];
    if (underlying) info[NSUnderlyingErrorKey]=underlying;
    return [NSError errorWithDomain:@"ElichikaAssetDirectory" code:1 userInfo:info];
}
// Standard PlayCover signatures omit the app-scoped-bookmark entitlement.
// Foundation's implicit bookmark scope can still carry the picker grant until
// a system reboot, but it must never be advertised as permanent access.
static NSString *ELAssetBookmarkLifetime(NSString *mode) {
    return [mode isEqual:@"mac_security_scoped"] ? @"persistent" :
        ([mode isEqual:@"mac_implicit"] ? @"until_reboot" :
         ([mode isEqual:@"ios_document_picker"] ? @"document_provider" : mode));
}
static NSString *ELAssetBookmarkWarning(NSString *mode) {
    return [mode isEqual:@"mac_implicit"] ? ELButtonText(
        @"This PlayCover installation may require choosing the folder again after the Mac restarts. If access expires, choose the same folder again. Existing files stay in place.",
        @"이 PlayCover 설치에서는 Mac을 재시동하면 폴더를 다시 선택해야 할 수 있습니다. 접근 권한이 만료되면 같은 폴더를 다시 선택하세요. 기존 파일은 그대로 유지됩니다.",
        @"このPlayCover環境ではMacの再起動後にフォルダーの再選択が必要になる場合があります。アクセス期限が切れたら同じフォルダーを再選択してください。既存ファイルは移動しません。") : @"";
}
static NSData *ELCreateAssetBookmark(NSURL *url,NSString **mode,NSError **error) {
    NSError *failure=nil;
    NSData *data=[url bookmarkDataWithOptions:ELAssetBookmarkCreationOptions() includingResourceValuesForKeys:nil relativeToURL:nil error:&failure];
    NSString *chosen=[NSProcessInfo.processInfo isMacCatalystApp] ? @"mac_security_scoped" : @"ios_document_picker";
    if (!data && [NSProcessInfo.processInfo isMacCatalystApp]) {
        // This is a documented ephemeral grant, not an entitlement bypass.
        failure=nil;
        data=[url bookmarkDataWithOptions:NSURLBookmarkCreationMinimalBookmark includingResourceValuesForKeys:nil relativeToURL:nil error:&failure];
        chosen=@"mac_implicit";
    }
    if (!data.length || data.length>262144) { if (error) *error=failure ?: ELAssetFolderError(@"The selected folder's bookmark could not be retained.",url.path,nil); return nil; }
    if (mode) *mode=chosen;
    return data;
}
static NSData *ELStoreAssetBookmark(NSData *bookmark,NSString *mode,NSError **error) {
    // Mode and bytes share a single atomic UserDefaults value. The old raw
    // bookmark format remains readable; no extra mode key can get out of sync.
    NSData *plist=[NSPropertyListSerialization dataWithPropertyList:@{@"schema":@1,@"mode":mode,@"bookmark":bookmark}
        format:NSPropertyListBinaryFormat_v1_0 options:0 error:error];
    if (!plist) return nil;
    NSMutableData *stored=[NSMutableData dataWithBytes:"ELBK1" length:5]; [stored appendData:plist]; return stored;
}
static NSData *ELReadAssetBookmark(NSData *stored,NSString **mode,NSError **error) {
    if (!stored.length || stored.length>300000) { if (error) *error=ELAssetFolderError(@"The saved folder bookmark is invalid.",@"",nil); return nil; }
    BOOL envelope=stored.length>=5 && memcmp(stored.bytes,"ELBK1",5)==0;
    NSData *payload=envelope ? [stored subdataWithRange:NSMakeRange(5,stored.length-5)] : nil;
    id value=envelope ? [NSPropertyListSerialization propertyListWithData:payload options:NSPropertyListImmutable format:NULL error:NULL] : nil;
    if (envelope) {
        BOOL valid=[value isKindOfClass:NSDictionary.class] && [value count]==3 && [value[@"schema"] isEqual:@1] &&
            [value[@"mode"] isKindOfClass:NSString.class] &&
            [@[@"mac_security_scoped",@"mac_implicit",@"ios_document_picker"] containsObject:value[@"mode"]] &&
            [value[@"bookmark"] isKindOfClass:NSData.class] && [value[@"bookmark"] length]>0 && [value[@"bookmark"] length]<=262144;
        if (!valid) { if (error) *error=ELAssetFolderError(@"The saved folder bookmark metadata is invalid. Choose the folder again.",@"",nil); return nil; }
        if (mode) *mode=value[@"mode"];
        return value[@"bookmark"];
    }
    // .3 used raw minimal bookmarks on every platform, including PlayCover.
    if (mode) *mode=[NSProcessInfo.processInfo isMacCatalystApp] ? @"mac_implicit" : @"ios_document_picker";
    return stored;
}
static NSString *ELSavedAssetBookmarkMode(void) {
    NSData *saved=[NSUserDefaults.standardUserDefaults dataForKey:ELAssetBookmarkKey];
    if (!saved) return @"app_storage";
    NSString *mode=nil; ELReadAssetBookmark(saved,&mode,NULL); return mode ?: @"unavailable";
}
static BOOL ELPrepareAssetFolders(NSString *library,NSError **error) {
    NSFileManager *manager=NSFileManager.defaultManager;
    for (NSString *component in @[@"packs",@"imports"]) {
        NSString *folder=[library stringByAppendingPathComponent:component];
        NSString *prefix=[library stringByAppendingString:@"/"];
        NSError *failure=nil;
        if (![folder.stringByStandardizingPath.stringByResolvingSymlinksInPath hasPrefix:prefix]) {
            if (error) *error=ELAssetFolderError(ELButtonText(@"An asset subfolder points outside the selected library.",
                @"에셋 하위 폴더가 선택한 보관 폴더 밖을 가리킵니다.",@"アセットのサブフォルダーが選択した保存先の外を参照しています。"),folder,nil);
            return NO;
        }
        if (![manager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:&failure] ||
            ![folder.stringByResolvingSymlinksInPath hasPrefix:prefix] ||
            ![manager isReadableFileAtPath:folder] || ![manager isWritableFileAtPath:folder]) {
            if (error) *error=ELAssetFolderError(ELButtonText(@"Could not prepare this asset subfolder.",
                @"이 에셋 하위 폴더를 준비하지 못했습니다.",@"このアセットのサブフォルダーを準備できませんでした。"),folder,failure);
            return NO;
        }
    }
    return YES;
}
// A failed restore/selection releases its acquired access. Successful roots
// transfer that reference to the process-lived list, keeping active jobs valid.
@interface ELAssetScopeLease : NSObject
@property(nonatomic,strong) NSURL *url;
@property(nonatomic,assign) BOOL acquired;
- (instancetype)initWithURL:(NSURL *)url;
- (void)keepUntilExit;
@end
@implementation ELAssetScopeLease
- (instancetype)initWithURL:(NSURL *)url {
    if ((self=[super init])) { _url=url; _acquired=[url startAccessingSecurityScopedResource]; }
    return self;
}
- (void)dealloc { if (_acquired) [_url stopAccessingSecurityScopedResource]; }
- (void)keepUntilExit {
    if (!_acquired) return;
    @synchronized(NSUserDefaults.standardUserDefaults) {
        if (!ELHeldScopes) ELHeldScopes=[NSMutableArray new]; [ELHeldScopes addObject:_url];
    }
    _acquired=NO;
}
@end

static NSString *ELJSON(id value) {
    NSData *data=[NSJSONSerialization dataWithJSONObject:value options:NSJSONWritingFragmentsAllowed error:NULL];
    return data ? [[NSString alloc] initWithData:data encoding:NSUTF8StringEncoding] : @"{}";
}
static NSString *ELMessage(id value) {
    if ([value isKindOfClass:NSString.class]) return value;
    if ([value isKindOfClass:NSDictionary.class] && [value[@"message"] isKindOfClass:NSString.class]) return value[@"message"];
    return @"";
}
static UIWindow *ELFindGameWindow(void) {
    for (UIWindow *window in UIApplication.sharedApplication.windows)
        if (window!=ELPanelWindow && window.rootViewController && !window.hidden && window.windowLevel<UIWindowLevelAlert)
            if (window.isKeyWindow) return window;
    for (UIWindow *window in UIApplication.sharedApplication.windows)
        if (window!=ELPanelWindow && window.rootViewController && !window.hidden && window.windowLevel<UIWindowLevelAlert) return window;
    return nil;
}
UIWindow *ElichikaFormationWindow(void) {
    // Game controls must never follow the key window onto a management page.
    if (ELPanelWindow && !ELPanelWindow.hidden) return nil;
    UIWindow *window=ELFindGameWindow();
    return window && window.isKeyWindow && !window.rootViewController.presentedViewController ? window : nil;
}
UIViewController *ElichikaHostPresenter(void) {
    UIWindow *window=ELPanelWindow.hidden || !ELPanelWindow ? ELFindGameWindow() : ELPanelWindow;
    UIViewController *controller=window.rootViewController;
    while (controller.presentedViewController && !controller.presentedViewController.isBeingDismissed) controller=controller.presentedViewController;
    return controller;
}

// The dated client library remains byte-for-byte unchanged. Bind only after
// Objective-C has registered its exact API, then capture its already-initialized
// controller from the real preference poll. A fresh instance would bypass the
// client's verified configuration initialization.
static IMP ELClientOriginalPoll;
static __weak id ELClientControls;
static __weak UIView *ELClientControlRoot;
static __weak UIButton *ELClientOldButton;
static __weak UILongPressGestureRecognizer *ELClientOldShortcut;
static BOOL ELClientMenuHooked,ELClientMenuInspected;
static BOOL ELClientMethod(Class type,SEL selector,unsigned int arguments,const char *argument=nullptr) {
    Method method=class_getInstanceMethod(type,selector);
    if (!method || method_getNumberOfArguments(method)!=arguments) return NO;
    char *result=method_copyReturnType(method); BOOL valid=result && !std::strcmp(result,"v"); free(result);
    if (valid && argument) { char *value=method_copyArgumentType(method,2); valid=value && !std::strcmp(value,argument); free(value); }
    return valid;
}
static void ELHideOriginalClientMenu(id owner) {
    UIWindow *window=ELPanelWindow.isKeyWindow ? ELPanelWindow : ELGameWindow;
    UIView *root=window.rootViewController.view; if (!root) return;
    if (root!=ELClientControlRoot) {
        ELClientControlRoot=root; ELClientOldButton=nil; ELClientOldShortcut=nil;
        // The client inserts these as direct children. Reinspect only when it
        // reparents them to a different root; normal polls allocate/scan nothing.
        for (UIView *child in root.subviews)
            if ([child isKindOfClass:UIButton.class] && [child.accessibilityIdentifier isEqual:@"SIFASFeatures.Settings"] &&
                [((UIButton *)child).allTargets containsObject:owner]) { ELClientOldButton=(UIButton *)child; break; }
        for (UIGestureRecognizer *gesture in root.gestureRecognizers)
            if ([gesture isKindOfClass:UILongPressGestureRecognizer.class] && gesture.delegate==owner) {
                ELClientOldShortcut=(UILongPressGestureRecognizer *)gesture; break;
            }
    }
    // Original poll refreshes the button's visibility. Override only that
    // presentation, without changing either standalone client's saved setting.
    ELClientOldButton.hidden=YES; ELClientOldShortcut.enabled=NO;
}
static void ELUnifiedClientPoll(id owner,SEL selector,id timer) {
    ((void (*)(id,SEL,id))ELClientOriginalPoll)(owner,selector,timer);
    ELClientControls=owner; ELHideOriginalClientMenu(owner);
}
#if defined(ELICHIKA_UNIFIED_MV_EXPORT)
BOOL ElichikaHostOwnsClientPoll(IMP implementation, IMP pinnedOriginal) {
    return NSThread.isMainThread && ELClientMenuHooked && pinnedOriginal &&
           implementation==(IMP)ELUnifiedClientPoll && ELClientOriginalPoll==pinnedOriginal;
}
#endif
static void ELUnifiedClientShow(id owner,SEL selector) {
    (void)owner; (void)selector; ElichikaHostShowManagement();
}
static void ELInstallClientMenuBridge(void) {
    if (ELClientMenuInspected || !NSThread.isMainThread) return;
    Class type=NSClassFromString(@"SIFASFeatures"); if (!type) return;
    ELClientMenuInspected=YES;
    SEL poll=@selector(poll:),show=@selector(showSettings);
    if (!ELClientMethod(type,poll,3,"@") || !ELClientMethod(type,show,2) ||
        !ELClientMethod(type,@selector(showCamera),2) || !ELClientMethod(type,@selector(showOrientation),2)) return;
    Method method=class_getInstanceMethod(type,poll); ELClientOriginalPoll=method_getImplementation(method);
    method_setImplementation(method,(IMP)ELUnifiedClientPoll);
    method_setImplementation(class_getInstanceMethod(type,show),(IMP)ELUnifiedClientShow);
    ELInstallInlineAlerts(); ELInstallClientAlertTexts(); ELInstallClientActionTexts(); ELInstallClientAlertSequence();
    ELClientMenuHooked=YES;
}
static BOOL ELClientControlsAvailable(void) { return ELClientMenuHooked && ELClientControls!=nil; }
static void ELClientApplyPreferences(void) {
    id controller=ELClientControls;
    if (controller && ELClientOriginalPoll) ELUnifiedClientPoll(controller,@selector(poll:),nil);
}
static BOOL ELClientOpenControl(NSString *name) {
    id controller=ELClientControls;
    if (!ELClientControlsAvailable() || !([name isEqual:@"showCamera"] || [name isEqual:@"showOrientation"])) return NO;
    SEL selector=NSSelectorFromString(name);
    IMP action=[controller methodForSelector:selector];
    if (!action) return NO;
    ((void (*)(id,SEL))action)(controller,selector); return YES;
}
static void ELAfterMenuDismissal(UIAlertController *menu,void (^action)(void)) {
    if (ELClientRunsOnMac()) { ELClientAfterAlert(menu,action,0); return; }
    UIViewController *presenting=menu.presentingViewController;
    if (!presenting) { dispatch_async(dispatch_get_main_queue(),action); return; }
    id<UIViewControllerTransitionCoordinator> transition=menu.transitionCoordinator;
    if (menu.isBeingDismissed && transition) {
        [transition animateAlongsideTransition:nil completion:^(id<UIViewControllerTransitionCoordinatorContext> context) {
            if (!context.isCancelled) action();
        }];
    } else [presenting dismissViewControllerAnimated:YES completion:action];
}
static void ELClientControlRoute(UIAlertController *menu,NSString *name,void (^completion)(BOOL)) {
    ELAfterMenuDismissal(menu,^{
        BOOL delivered=ELClientOpenControl(name);
        if (completion) completion(delivered);
    });
}
NSDictionary *ElichikaHostConfiguration(void) { return ELConfiguration ?: @{}; }
NSString *ElichikaHostDiagnosticsJSON(void) {
    const auto &core=ELCore();
    NSString *active=ELConfiguration[@"library_root"] ?: @"";
    NSString *saved=[NSUserDefaults.standardUserDefaults stringForKey:ELAssetPathKey];
    NSString *nextMode=ELSavedAssetBookmarkMode();
    if (!saved.length) saved=[[NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject
        stringByAppendingPathComponent:@"Elichika"] stringByResolvingSymlinksInPath];
    return ELJSON(@{@"schema":@1,@"phase":[NSString stringWithUTF8String:core.phase()],
                    @"captured":@(core.captured()),@"game_started":@(core.started()),
                    @"real_backend_ready":@(core.ready()),@"foreground":@(core.foreground()),
                    @"gate_installed":@(ELGateInstalled),@"profile_supported":@(ELProfileSupported),
                    @"routing_prepared":@(ELRoutingPrepared),
                    @"server_button_visible":@(ELButtonPolicy().visible()),
                    @"archive_publication_pending":@(ELExperimentalArchivePending),
                    @"candidate_channel":ELExperimentalArchivePending ? @"EXPERIMENTAL_ARCHIVE_PENDING" : @"STANDARD",
                    @"core_only":ELConfiguration[@"core_only"] ?: @NO,
                    @"asset_directory":active,@"next_asset_directory":saved ?: @"",
                    @"external_asset_directory":ELConfiguration[@"external_asset_directory"] ?: @NO,
                    @"next_external_asset_directory":@([NSUserDefaults.standardUserDefaults dataForKey:ELAssetBookmarkKey]!=nil),
                    @"bookmark_mode":ELConfiguration[@"bookmark_mode"] ?: @"app_storage",@"next_bookmark_mode":nextMode,
                    @"access_lifetime":ELConfiguration[@"access_lifetime"] ?: @"app_storage",
                    @"persistence_warning":ELConfiguration[@"persistence_warning"] ?: @"",
                    @"next_access_lifetime":[nextMode isEqual:@"app_storage"] ? @"app_storage" : ELAssetBookmarkLifetime(nextMode),
                    @"next_persistence_warning":ELAssetBookmarkWarning(nextMode),
                    @"restart_required":@(active.length && ![active isEqual:saved]),
                    @"generation":@(core.generation()),@"error":ELHookError ?: [NSString stringWithUTF8String:core.error().c_str()]});
}

// A content controller retains its message handler. Keep that edge weak so
// retaining several documents does not create a controller/WebView cycle.
@interface ELPanelMessageHandler : NSObject <WKScriptMessageHandler>
@property(nonatomic,weak) id<WKScriptMessageHandler> target;
@end
@implementation ELPanelMessageHandler
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    [self.target userContentController:controller didReceiveScriptMessage:message];
}
@end

#if ELICHIKA_SIMULATOR_PROBE
static NSString *ELAccountResponseValidationScript(void) {
    return @"if(location.pathname!=='/ios/server/webui/user/login')return{waiting:true,reason:'accounts_route'};"
    "const picker=document.getElementById('native-account-picker'),list=document.getElementById('native-account-list');"
    "if(!picker||!list||picker.hidden||document.body.dataset.elichikaLocalAccess!=='true')return{waiting:true,reason:'picker_pending'};"
    "const r=window.__elichikaAccountResponse;"
    "if(!r)return{waiting:true,reason:'request_not_observed'};"
    "if(r.schema!==1||typeof r.document!=='string'||!r.document||r.document!==window.__elichikaNativeDocument)return{waiting:true,reason:'observer_binding'};"
    "if(!r.observed)return{waiting:true,reason:'response_pending'};"
    "if(r.valid!==true||r.http_status!==200||!Number.isInteger(r.count)||r.count<0)return{error:true};"
    "if(list.querySelectorAll('button[data-user-id]').length!==r.count)return{waiting:true,reason:'picker_render_pending'};"
    "const native=await window.ElichikaIOS.request('__probe_accounts_status',{nonce:accountNonce,generation:accountGeneration});"
    "return{offline_accounts:native.real_backend_ready===false&&native.nonce===accountNonce&&native.generation===accountGeneration};";
}
#endif

static NSString *const ELAppUISizeKey=@"uiSize";

static const elichika::AppUISize &ELStoredAppUISize(void) {
    id stored=[NSUserDefaults.standardUserDefaults objectForKey:ELAppUISizeKey];
    const auto *size=[stored isKindOfClass:NSString.class] ? elichika::appUISize([stored UTF8String]) : nullptr;
    return size ? *size : *elichika::appUISize("normal");
}

// Keep the safe-area frame in UIKit points. Scale the whole layout in its own
// coordinate space so WebKit and native sidebar controls share one geometry.
@interface ELScaledPanelViewport : UIView
@property(nonatomic,strong,readonly) UIView *content;
@property(nonatomic,assign) CGFloat scale;
@end
@implementation ELScaledPanelViewport
- (instancetype)init {
    self=[super initWithFrame:CGRectZero];
    if (self) {
        _scale=1;
        _content=[UIView new]; [self addSubview:_content];
        self.clipsToBounds=YES;
    }
    return self;
}
- (void)setScale:(CGFloat)scale {
    if (_scale==scale) return;
    _scale=scale;
    [self setNeedsLayout];
}
- (void)layoutSubviews {
    [super layoutSubviews];
    CGRect viewport=self.bounds;
    _content.bounds=CGRectMake(0,0,viewport.size.width/_scale,viewport.size.height/_scale);
    _content.center=CGPointMake(CGRectGetMidX(viewport),CGRectGetMidY(viewport));
    _content.transform=CGAffineTransformMakeScale(_scale,_scale);
}
@end

@interface ELPanelController : UIViewController <UITableViewDelegate,UITableViewDataSource,WKNavigationDelegate,WKScriptMessageHandler,WKUIDelegate,WKDownloadDelegate> {
    elichika::InlineMVViewport _originalMVViewport;
}
- (void)restoreOriginalMVViewport;
- (void)suspendOriginalMVPreview;
- (void)detachOriginalMVPreview;
@property(nonatomic,copy) NSString *originalMVDocument;
@property(nonatomic,assign) NSUInteger originalMVDocumentGeneration;
@property(nonatomic,strong) UILabel *statusLabel;
@property(nonatomic,strong) UIActivityIndicatorView *spinner;
@property(nonatomic,assign) NSInteger selectedWebSection;
@property(nonatomic,assign) NSInteger selectedDestination;
@property(nonatomic,assign) BOOL managementAvailable;
@property(nonatomic,copy) NSString *managementPage;
@property(nonatomic,copy) NSString *requestedContentScript;
@property(nonatomic,copy) NSString *editorPage;
@property(nonatomic,assign) NSUInteger costumeAttempt;
@property(nonatomic,assign) BOOL costumeConnecting, costumeConnected, openCostumeTool;
- (void)disconnectCostume;
- (void)presentCostume;
@property(nonatomic,strong) UIScrollView *sidebar;
@property(nonatomic,strong) UIStackView *viewerHeader;
@property(nonatomic,strong) UIButton *viewerSize;
@property(nonatomic) BOOL viewerExpanded;
@property(nonatomic,strong) NSLayoutConstraint *sidebarContentWidth;
@property(nonatomic,strong) UIButton *destinationPicker;
@property(nonatomic,strong) NSArray<UIButton *> *destinationButtons;
@property(nonatomic,assign) NSInteger renderedDestination;
@property(nonatomic,assign) BOOL renderedAvailable;
@property(nonatomic,copy) NSString *renderedLanguage;
@property(nonatomic,strong) WKWebView *web;
@property(nonatomic,strong) UIView *webContainer;
@property(nonatomic,strong) UITableView *settingsTable;
@property(nonatomic,copy) NSArray<NSDictionary *> *settingsSections;
@property(nonatomic,copy) NSArray *settingsKey;
@property(nonatomic,strong) ELScaledPanelViewport *panelViewport;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,WKWebView *> *sectionWebViews;
@property(nonatomic,strong) NSMutableDictionary<NSNumber *,NSString *> *sectionTargets;
@property(nonatomic,copy) NSString *pendingAccountLanguage;
@property(nonatomic,strong) NSHashTable<WKWebView *> *failedPanels;
@property(nonatomic,strong) NSMapTable<WKWebView *,NSString *> *panelErrors;
@property(nonatomic,strong) UIButton *retry;
@property(nonatomic,strong) UIButton *storageRecovery;
@property(nonatomic,strong) UIButton *storageReselect;
@property(nonatomic,strong) UIBarButtonItem *buttonVisibility;
@property(nonatomic,strong) UILabel *cornerGuidance;
@property(nonatomic,strong) UILabel *candidateLabel;
@property(nonatomic,assign) BOOL initialPanelLoaded;
@property(nonatomic,strong) NSMapTable<WKDownload *,NSURL *> *downloads API_AVAILABLE(ios(14.5));
@property(nonatomic,strong) NSMutableDictionary<NSString *,ELPageDownload *> *pageDownloads;
#if ELICHIKA_SIMULATOR_PROBE
@property(nonatomic,copy) void (^storageProbeReply)(NSDictionary *reply);
@property(nonatomic,strong) WKNavigation *storageProbeNavigation;
@property(nonatomic,copy) NSString *storageProbeService;
@property(nonatomic,copy) NSString *storageProbeOrigin;
@property(nonatomic,assign) NSUInteger storageProbeLaunch;
@property(nonatomic,assign) NSUInteger storageProbeGeneration;
@property(nonatomic,assign) NSInteger storageProbeHTTPStatus;
@property(nonatomic,copy) void (^managementProbeReply)(NSDictionary *reply);
@property(nonatomic,strong) WKNavigation *managementProbeNavigation;
@property(nonatomic,strong) NSMutableDictionary *managementProof;
@property(nonatomic,assign) NSUInteger managementProbeGeneration;
@property(nonatomic,copy) NSString *managementAccountNonce;
@property(nonatomic,assign) NSInteger managementProbeStep;
@property(nonatomic,assign) NSInteger managementProbeHTTPStatus;
@property(nonatomic,assign) NSUInteger managementStoppedServerGeneration;
@property(nonatomic,assign) BOOL managementRestartAccepted;
@property(nonatomic,assign) NSTimeInterval managementInteractionDeadline;
@property(nonatomic,assign) BOOL retentionProbeRunning;
@property(nonatomic,assign) BOOL retainedDocumentsChecked;
- (void)probeStorageService:(NSString *)service port:(NSInteger)port launch:(NSUInteger)launch completion:(void (^)(NSDictionary *reply))completion;
- (void)probeManagement:(void (^)(NSDictionary *reply))completion;
- (void)pollManagementProbe;
#endif
- (WKWebView *)activateSection:(NSInteger)section;
- (WKNavigation *)loadPanelURL:(NSURL *)target;
- (void)refresh;
- (void)applyDestinationToWebView:(WKWebView *)web;
- (void)applyLanguageToWebView:(WKWebView *)web;
- (void)selectDestination:(NSInteger)destination;
@end
static ELPanelController *ELPanel;
static void ELBeginBackend(void);
static void ELMaybeStartGame(void);
static void ELReceiveStatus(NSDictionary *status, uint64_t generation);
static BOOL ELIsPanelURL(NSURL *url);
static BOOL ELPanelReady(void) {
    return [ELRuntimeStatus[@"ready"] boolValue]
        && ELIsPanelURL([NSURL URLWithString:ELRuntimeStatus[@"admin_url"] ?: @""])
        && ELIsPanelURL([NSURL URLWithString:ELRuntimeStatus[@"tools_url"] ?: @""]);
}

static BOOL ELIsPanelURL(NSURL *url) {
    if (![url.scheme.lowercaseString isEqual:@"http"] || ![url.host isEqual:@"127.0.0.1"] || url.user || url.password) return NO;
    NSMutableSet *ports=[NSMutableSet setWithObject:@8080];
    for (NSString *key in @[@"admin_url",@"tools_url"]) {
        NSURL *panel=[NSURL URLWithString:ELRuntimeStatus[key] ?: @""];
        if ([panel.host isEqual:@"127.0.0.1"] && panel.port) [ports addObject:panel.port];
    }
    return url.port && [ports containsObject:url.port];
}
static BOOL ELIsOriginalMVEditorURL(NSURL *url) {
    if (!ELIsPanelURL(url)) return NO;
    NSURL *tools = [NSURL URLWithString:ELRuntimeStatus[@"tools_url"] ?: @""];
    return [url.scheme isEqual:tools.scheme] && [url.host isEqual:tools.host] && [url.port isEqual:tools.port];
}
static NSString *ELOriginalMVBridgeScript(void) {
    return @"(()=>{const bridge={onmessage:null,postMessage(payload){"
        "let request;try{if(typeof payload!=='string'||payload.length>4096)return;request=JSON.parse(payload)}catch(_){return}"
        "if(!request||request.version!==1||!Number.isSafeInteger(request.id)||request.id<1)return;"
        "const send=(reply)=>{if(typeof bridge.onmessage==='function')bridge.onmessage({data:JSON.stringify(reply)})};"
        "window.ElichikaIOS.request('originalMV',{request}).then("
        "result=>send({version:1,id:request.id,ok:true,result}),"
        "error=>send({version:1,id:request.id,ok:false,error:String(error.message||error)}));"
        "}};Object.defineProperty(window,'ElichikaOriginalMvNative',{value:bridge});})();";
}
static NSURL *ELAccountsURL(void) {
    NSDictionary *server=[ELRuntimeStatus[@"server"] isKindOfClass:NSDictionary.class] ? ELRuntimeStatus[@"server"] : nil;
    if ([server[@"ready"] boolValue]) return [NSURL URLWithString:
        [@"http://127.0.0.1:8080/webui/user/?l=" stringByAppendingString:ELAppUILanguage()]];
    NSURLComponents *parts=[NSURLComponents componentsWithString:ELRuntimeStatus[@"admin_url"] ?: @""];
    // The signed-out root first loads a page that navigates to the account
    // picker. Each stopped-server proxy request initializes a scoped Go
    // runtime; enter the picker directly and avoid that redundant read.
    parts.path=@"/ios/server/webui/user/login"; parts.fragment=nil;
#if !ELICHIKA_SIMULATOR_PROBE
    NSURLQueryItem *language=[NSURLQueryItem queryItemWithName:@"l" value:ELAppUILanguage()];
    parts.queryItems=[parts.queryItems ?: @[] arrayByAddingObject:language];
#endif
    return parts.URL;
}
#if ELICHIKA_SIMULATOR_PROBE
static BOOL ELIsOfflineAccountProbeURL(NSURL *url) {
    if (!ELIsPanelURL(url) || url.port.integerValue!=8772 || url.fragment.length ||
        ![url.path isEqual:@"/ios/server/webui/user/login"]) return NO;
    if (!url.query.length) return YES;
    // A previously authenticated WK data store does not need the redirect
    // that strips the bootstrap parameter. Accept only this host's exact one.
    NSArray<NSURLQueryItem *> *query=[NSURLComponents componentsWithURL:url resolvingAgainstBaseURL:NO].queryItems;
    NSURLQueryItem *session=query.firstObject;
    NSString *token=ELConfiguration[@"token"];
    return query.count==1 && [session.name isEqual:@"session"] && token.length>=32 && [session.value isEqual:token];
}
#endif
static void ELHidePanel(void) {
    [ELPanel detachOriginalMVPreview];
    ELPanelWindow.hidden=YES;
    UIWindow *window=ELGameWindow ?: ELFindGameWindow(); [window makeKeyWindow];
}
BOOL ElichikaHostShowGame(void) {
    if (!NSThread.isMainThread || !ELCore().started()) return NO;
    UIWindow *window=ELGameWindow ?: ELFindGameWindow();
    if (!window) return NO;
    ELGameWindow=window; ELHidePanel(); ELRefreshMenu();
    return YES;
}
@implementation ELPanelController
- (void)viewDidLoad {
    [super viewDidLoad]; self.view.backgroundColor=ELPanelSurface(NO);
    self.title=@"Elichika";
    self.navigationItem.rightBarButtonItem=[[UIBarButtonItem alloc] initWithTitle:ELButtonText(@"Game",@"게임으로",@"ゲームへ") style:UIBarButtonItemStyleDone target:self action:@selector(close)];
    _statusLabel=[UILabel new]; _statusLabel.numberOfLines=0; _statusLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    _spinner=[[UIActivityIndicatorView alloc] initWithActivityIndicatorStyle:UIActivityIndicatorViewStyleMedium];
    _retry=[UIButton buttonWithType:UIButtonTypeSystem]; [_retry setTitle:ELButtonText(@"Retry setup",@"준비 다시 시도",@"セットアップを再試行") forState:UIControlStateNormal];
    [_retry addTarget:self action:@selector(retrySetup) forControlEvents:UIControlEventTouchUpInside];
    _selectedWebSection=0; _selectedDestination=0; _renderedDestination=-1; _managementPage=@"server"; _editorPage=@"tools";
    _buttonVisibility=[[UIBarButtonItem alloc] initWithTitle:@"" style:UIBarButtonItemStylePlain target:self action:@selector(toggleServerButton)];
    self.navigationItem.leftBarButtonItem=_buttonVisibility;
    _buttonVisibility.accessibilityHint=ElichikaHostCornerHoldHint();
    _candidateLabel=[UILabel new]; _candidateLabel.numberOfLines=1;
    _candidateLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleCaption2]; _candidateLabel.textColor=UIColor.systemOrangeColor;
    _candidateLabel.text=ELButtonText(@"Preview",@"미리보기",@"プレビュー");
    _candidateLabel.accessibilityLabel=ELButtonText(@"Experimental build. Archive publication and physical device testing are pending.",
        @"실험 빌드입니다. Archive 게시와 실기기 검증은 대기 중입니다.",
        @"実験ビルドです。Archive公開と実機検証は未完了です。");
    _sectionWebViews=[NSMutableDictionary new]; _sectionTargets=[NSMutableDictionary new];
    _failedPanels=NSHashTable.weakObjectsHashTable; _panelErrors=[NSMapTable weakToStrongObjectsMapTable];
    _webContainer=[UIView new];
    if (@available(iOS 14.5,*)) _downloads=[NSMapTable strongToStrongObjectsMapTable];
    _pageDownloads=[NSMutableDictionary new];
    _storageRecovery=[UIButton buttonWithType:UIButtonTypeSystem];
    [_storageRecovery setTitle:ELButtonText(@"Use default asset folder",@"앱 기본 보관 폴더 사용",@"アプリの既定フォルダを使用") forState:UIControlStateNormal];
    [_storageRecovery addTarget:self action:@selector(restoreStorage) forControlEvents:UIControlEventTouchUpInside];
    _storageReselect=[UIButton buttonWithType:UIButtonTypeSystem];
    [_storageReselect setTitle:ELButtonText(@"Choose asset folder again",@"에셋 보관 폴더 다시 선택",@"アセット保管フォルダを再選択") forState:UIControlStateNormal];
    [_storageReselect addTarget:self action:@selector(reselectStorage) forControlEvents:UIControlEventTouchUpInside];
    UIStackView *statusRow=[[UIStackView alloc] initWithArrangedSubviews:@[_spinner,_statusLabel,_candidateLabel]];
    statusRow.axis=UILayoutConstraintAxisHorizontal; statusRow.alignment=UIStackViewAlignmentCenter; statusRow.spacing=8;
    [_spinner setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    [_candidateLabel setContentHuggingPriority:UILayoutPriorityRequired forAxis:UILayoutConstraintAxisHorizontal];
    _destinationPicker=[UIButton buttonWithType:UIButtonTypeSystem];
    _destinationPicker.contentHorizontalAlignment=UIControlContentHorizontalAlignmentLeading;
    _destinationPicker.titleLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    [_destinationPicker addTarget:self action:@selector(chooseDestination) forControlEvents:UIControlEventTouchUpInside];
    UIStackView *recovery=[[UIStackView alloc] initWithArrangedSubviews:@[_storageReselect,_storageRecovery]];
    recovery.axis=UILayoutConstraintAxisHorizontal; recovery.spacing=12; recovery.distribution=UIStackViewDistributionFillEqually;
    UIStackView *head=[[UIStackView alloc] initWithArrangedSubviews:@[statusRow,_retry,recovery,_destinationPicker]];
    _viewerHeader=head;
    head.axis=UILayoutConstraintAxisVertical; head.spacing=6;
    _sidebar=[UIScrollView new]; _sidebar.backgroundColor=ELPanelSurface(YES);
    NSLayoutConstraint *sidebarWidth=[_sidebar.widthAnchor constraintEqualToConstant:196];
    sidebarWidth.priority=999; sidebarWidth.active=YES;
    UIStackView *navigation=[UIStackView new]; navigation.axis=UILayoutConstraintAxisVertical; navigation.spacing=3;
    navigation.translatesAutoresizingMaskIntoConstraints=NO; [_sidebar addSubview:navigation];
    NSMutableArray *buttons=[NSMutableArray new];
    NSArray *icons=@[@"server.rack",@"person.crop.circle",@"slider.horizontal.3",@"externaldrive",@"paintbrush.pointed",@"cube",@"gearshape",@"camera",@"arrow.down.circle",@"questionmark.circle",@"video"];
    for (const auto destination : elichika::navigationOrder) {
        const NSInteger index=(NSInteger)destination;
        UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem]; button.tag=index;
        button.contentHorizontalAlignment=UIControlContentHorizontalAlignmentLeading;
        button.contentEdgeInsets=UIEdgeInsetsMake(9,12,9,20); button.layer.cornerRadius=8;
        button.titleLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
        [button setImage:[UIImage systemImageNamed:icons[index]] forState:UIControlStateNormal];
        button.titleEdgeInsets=UIEdgeInsetsMake(0,10,0,-10);
        button.titleLabel.numberOfLines=2;
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:44].active=YES;
        [button addTarget:self action:@selector(destinationPressed:) forControlEvents:UIControlEventTouchUpInside];
        [navigation addArrangedSubview:button]; [buttons addObject:button];
    }
    _cornerGuidance=[UILabel new]; _cornerGuidance.numberOfLines=0; _cornerGuidance.textColor=UIColor.secondaryLabelColor;
    _cornerGuidance.font=[UIFont preferredFontForTextStyle:UIFontTextStyleCaption2];
    _cornerGuidance.text=ElichikaHostCornerHoldHint();
    [navigation addArrangedSubview:_cornerGuidance]; _destinationButtons=buttons;
    _sidebarContentWidth=[navigation.widthAnchor constraintEqualToAnchor:_sidebar.frameLayoutGuide.widthAnchor constant:-16];
    [NSLayoutConstraint activateConstraints:@[
        [navigation.topAnchor constraintEqualToAnchor:_sidebar.contentLayoutGuide.topAnchor constant:8],
        [navigation.bottomAnchor constraintEqualToAnchor:_sidebar.contentLayoutGuide.bottomAnchor constant:-8],
        [navigation.leadingAnchor constraintEqualToAnchor:_sidebar.contentLayoutGuide.leadingAnchor constant:8],
        [navigation.trailingAnchor constraintEqualToAnchor:_sidebar.contentLayoutGuide.trailingAnchor constant:-8]]];
    UIStackView *body=[[UIStackView alloc] initWithArrangedSubviews:@[_sidebar,_webContainer]];
    body.axis=UILayoutConstraintAxisHorizontal; body.spacing=0;
    head.translatesAutoresizingMaskIntoConstraints=NO; body.translatesAutoresizingMaskIntoConstraints=NO;
    [_webContainer setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];
    _panelViewport=[ELScaledPanelViewport new];
    _panelViewport.scale=ELStoredAppUISize().scale;
    _panelViewport.translatesAutoresizingMaskIntoConstraints=NO;
    [self.view addSubview:_panelViewport];
    UILayoutGuide *safe=self.view.safeAreaLayoutGuide;
    UIView *content=_panelViewport.content;
    [content addSubview:head]; [content addSubview:body];
    [NSLayoutConstraint activateConstraints:@[
        [_panelViewport.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_panelViewport.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_panelViewport.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [_panelViewport.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor],
        [head.topAnchor constraintEqualToAnchor:content.topAnchor constant:8],
        [head.leadingAnchor constraintEqualToAnchor:content.leadingAnchor constant:16],
        [head.trailingAnchor constraintEqualToAnchor:content.trailingAnchor constant:-16],
        [body.topAnchor constraintEqualToAnchor:head.bottomAnchor constant:6],
        [body.leadingAnchor constraintEqualToAnchor:content.leadingAnchor],
        [body.trailingAnchor constraintEqualToAnchor:content.trailingAnchor],
        [body.bottomAnchor constraintEqualToAnchor:content.bottomAnchor]]];
    _viewerSize=[UIButton buttonWithType:UIButtonTypeSystem];
    _viewerSize.translatesAutoresizingMaskIntoConstraints=NO;
    _viewerSize.backgroundColor=UIColor.secondarySystemBackgroundColor;
    _viewerSize.layer.cornerRadius=12;
    _viewerSize.hidden=YES;
    [_viewerSize addTarget:self action:@selector(toggleViewerSize) forControlEvents:UIControlEventTouchUpInside];
    [self.view addSubview:_viewerSize];
    [NSLayoutConstraint activateConstraints:@[
        [_viewerSize.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor constant:-8],
        [_viewerSize.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor constant:-8],
        [_viewerSize.widthAnchor constraintEqualToConstant:44],
        [_viewerSize.heightAnchor constraintEqualToConstant:44]]];
    [self activateSection:0]; [self refresh];
}
- (NSString *)destinationTitle:(NSInteger)destination {
    NSArray *titles=@[ELButtonText(@"Server",@"서버",@"サーバー"),ELButtonText(@"Accounts",@"계정",@"アカウント"),
        ELButtonText(@"Server settings",@"서버 설정",@"サーバー設定"),ELButtonText(@"Server content",@"서버 콘텐츠",@"サーバーコンテンツ"),
        ELButtonText(@"Asset tools",@"에셋 편집 도구",@"アセット編集"),ELButtonText(@"3D model",@"3D 모델",@"3Dモデル"),
        ELButtonText(@"App settings",@"앱 설정",@"アプリ設定"),ELButtonText(@"Game settings",@"게임 설정",@"ゲーム設定"),
        ELButtonText(@"Downloads",@"다운로드",@"ダウンロード"),ELButtonText(@"Help",@"도움말",@"ヘルプ"),@"3D MV"];
    return destination>=0 && destination<(NSInteger)titles.count ? titles[destination] : @"Elichika";
}
- (void)restoreOriginalMVViewport {
    _originalMVViewport.restore();
}
- (void)suspendOriginalMVPreview {
    [self restoreOriginalMVViewport];
    SIFASMVBindingsEditorSetVisibility(SIFASMVEditorHidden);
}
- (void)detachOriginalMVPreview {
    [self restoreOriginalMVViewport];
    SIFASMVBindingsEditorSetVisibility(SIFASMVEditorDetached);
}
- (void)viewWillTransitionToSize:(CGSize)size withTransitionCoordinator:(id<UIViewControllerTransitionCoordinator>)coordinator {
    [self restoreOriginalMVViewport];
    [super viewWillTransitionToSize:size withTransitionCoordinator:coordinator];
}
- (void)toggleViewerSize {
    if (_selectedDestination!=(NSInteger)elichika::Destination::viewer && !_viewerExpanded) return;
    _viewerExpanded=!_viewerExpanded;
    for (UIView *row in _viewerHeader.arrangedSubviews) row.hidden=_viewerExpanded;
    // Restore the visibility of the setup controls using the current state.
    [self.navigationController setNavigationBarHidden:_viewerExpanded animated:NO];
    if (!_viewerExpanded) [self refresh];
    [self.view setNeedsLayout];
}
- (void)viewDidLayoutSubviews {
    [super viewDidLayoutSubviews];
    BOOL wide=!_viewerExpanded && elichika::wideNavigation(self.view.bounds.size.width/_panelViewport.scale);
    // A hidden arranged sidebar collapses to width zero. Do not leave its
    // content constrained to zero-minus-insets during compact layout.
    if (_sidebarContentWidth.active!=wide) _sidebarContentWidth.active=wide;
    _sidebar.hidden=!wide; _destinationPicker.hidden=wide || _viewerExpanded;
    _viewerSize.hidden=_selectedDestination!=(NSInteger)elichika::Destination::viewer;
    [_viewerSize setImage:[UIImage systemImageNamed:_viewerExpanded ? @"arrow.down.right.and.arrow.up.left" : @"arrow.up.left.and.arrow.down.right"] forState:UIControlStateNormal];
    _viewerSize.accessibilityLabel=_viewerExpanded ? ELButtonText(@"Exit full screen",@"전체 화면 종료",@"全画面を終了") :
        ELButtonText(@"Full screen",@"전체 화면",@"全画面");
}
- (void)destinationPressed:(UIButton *)sender { [self selectDestination:sender.tag]; }
- (void)chooseDestination {
    [self restoreOriginalMVViewport];
    UIAlertController *menu=[UIAlertController alertControllerWithTitle:@"Elichika" message:nil
        preferredStyle:ELClientRunsOnMac() ? UIAlertControllerStyleAlert : UIAlertControllerStyleActionSheet];
    for (const auto destination : elichika::navigationOrder) {
        const NSInteger index=(NSInteger)destination;
        UIAlertAction *action=[UIAlertAction actionWithTitle:[self destinationTitle:index] style:UIAlertActionStyleDefault
            handler:^(__unused UIAlertAction *selected) { [self selectDestination:index]; }];
        action.enabled=_managementAvailable || index==(NSInteger)elichika::Destination::gameSettings;
        [menu addAction:action];
    }
    [menu addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Cancel",@"취소",@"キャンセル") style:UIAlertActionStyleCancel handler:nil]];
    menu.popoverPresentationController.sourceView=_destinationPicker;
    menu.popoverPresentationController.sourceRect=_destinationPicker.bounds;
    [self presentViewController:menu animated:YES completion:nil];
}
- (void)selectDestination:(NSInteger)destination {
    if (destination<0 || destination>=(NSInteger)elichika::Destination::count) return;
    if (_viewerExpanded && destination!=(NSInteger)elichika::Destination::viewer) [self toggleViewerSize];
    if (destination!=(NSInteger)elichika::Destination::mv) [self suspendOriginalMVPreview];
    const auto choice=static_cast<elichika::Destination>(destination);
    if (choice==elichika::Destination::gameSettings) {
        _selectedDestination=destination;
        _selectedWebSection=-1;
        _requestedContentScript=nil; _openCostumeTool=NO;
        [self showGameSettings]; return;
    }
    if (!_managementAvailable) return;
    if (choice!=elichika::Destination::content) _requestedContentScript=nil;
    if (choice!=elichika::Destination::assetTools) _openCostumeTool=NO;
    [self.view setNeedsLayout];
    _selectedDestination=destination; _selectedWebSection=elichika::webSection(choice);
    if (const char *page=elichika::managementPage(choice)) _managementPage=[NSString stringWithUTF8String:page];
    if (const char *page=elichika::editorPage(choice)) _editorPage=[NSString stringWithUTF8String:page];
    [self openSection];
}
- (void)applyDestinationToWebView:(WKWebView *)web {
    if (!web || web.loading || !ELIsPanelURL(web.URL)) return;
    NSString *script=nil;
    if (web==_sectionWebViews[@0]) script=[NSString stringWithFormat:
        @"window.ElichikaManagementNavigate&&window.ElichikaManagementNavigate(%@)",ELJSON(_managementPage ?: @"server")];
    else if (web==_sectionWebViews[@2] && _requestedContentScript && _selectedWebSection==2) {
        script=_requestedContentScript;
        _requestedContentScript=nil;
    }
    else if (web==_sectionWebViews[@3] && _openCostumeTool && _selectedWebSection==3) {
        _openCostumeTool=NO;
        script=@"window.ElichikaNavigation&&window.ElichikaNavigation.openHomeCostume()";
    }
    else if (web==_sectionWebViews[@3]) script=[NSString stringWithFormat:
        @"window.ElichikaNavigation&&window.ElichikaNavigation.showSection(%@,{notify:false})",ELJSON(_editorPage ?: @"tools")];
    if (script) [web evaluateJavaScript:script completionHandler:nil];
}
- (void)applyLanguageToWebView:(WKWebView *)web {
    if (!web || web.loading || !ELIsPanelURL(web.URL)) return;
    if (web==_sectionWebViews[@1]) {
        if (!_pendingAccountLanguage) return;
        // Refresh only the current local account route. Keep explicit choices,
        // selected files, unfinished edits and active requests intact.
        NSString *script=[NSString stringWithFormat:
            @"(()=>{const code=%@,u=new URL(location.href);"
            "if(!/^\\/(?:ios\\/server\\/)?webui\\/user(?:\\/|$)/.test(u.pathname)||"
            "u.searchParams.get('l')===code||localStorage.getItem('user_locale_chosen')||"
            "document.body.hasAttribute('disabled'))return;"
            "for(const e of document.querySelectorAll('input,textarea,select')){"
            "if(e.id==='user_locale'||e.type==='hidden'||e.readOnly)continue;"
            "if(e.type==='file'?e.files.length:e.type==='checkbox'||e.type==='radio'?e.checked!==e.defaultChecked:"
            "e.tagName==='SELECT'?Array.from(e.options).some(o=>o.selected!==o.defaultSelected):e.value!==e.defaultValue)return;}"
            "u.searchParams.set('l',code);location.replace(u.href)})();",ELJSON(_pendingAccountLanguage)];
        _pendingAccountLanguage=nil;
        [web evaluateJavaScript:script completionHandler:nil];
        return;
    }
    NSString *apply=nil;
    if (web==_sectionWebViews[@0]) apply=@"window.ElichikaManagementSetLanguage";
    else if (web==_sectionWebViews[@2]) apply=@"window.ElichikaContentSetLanguage";
    else if (web==_sectionWebViews[@3]) apply=@"window.ElichikaEditorSetLanguage";
    if (!apply) return;
    NSString *script=[NSString stringWithFormat:
        @"window.ElichikaIOSLanguage=%@;if(typeof %@==='function')%@ (window.ElichikaIOSLanguage);",
        ELJSON(ELAppUILanguage()),apply,apply];
    [web evaluateJavaScript:script completionHandler:nil];
}
- (void)showCornerHoldChoice:(BOOL)area {
    UIViewController *presenter=ElichikaHostPresenter();
    if (!presenter || presenter.presentedViewController || presenter.isBeingPresented || presenter.isBeingDismissed) return;
    const auto choice=ELConfiguredCornerHold();
    UIAlertController *menu=[UIAlertController alertControllerWithTitle:area
        ? ELButtonText(@"Corner hold area",@"길게 누를 영역",@"長押しの範囲",@"角落長按範圍")
        : ELButtonText(@"Corner hold duration",@"길게 누를 시간",@"長押しの時間",@"角落長按時間")
        message:ElichikaHostCornerHoldHint() preferredStyle:UIAlertControllerStyleAlert];
    __weak ELPanelController *panel=self;
    void (^add)(NSString *,long,BOOL)=^(NSString *label,long value,BOOL selected) {
        NSString *title=selected ? [@"✓ " stringByAppendingString:label] : label;
        [menu addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
            NSString *key=area ? ELCornerHoldPointsKey : ELCornerHoldMillisecondsKey;
            const long defaultValue=area ? 0 : elichika::corner::originalMilliseconds;
            if (value==defaultValue) [NSUserDefaults.standardUserDefaults removeObjectForKey:key];
            else [NSUserDefaults.standardUserDefaults setInteger:value forKey:key];
            ELMenuRestoreHold.minimumPressDuration=ELConfiguredCornerHold().durationSeconds();
            [panel refresh];
        }]];
    };
    if (area) {
        add(ELCornerAreaLabel(0),0,choice.points==0);
        for (long points:elichika::corner::pointChoices) add(ELCornerAreaLabel(points),points,choice.points==points);
    } else {
        for (long milliseconds:elichika::corner::millisecondChoices)
            add(ELCornerDurationLabel(milliseconds),milliseconds,choice.milliseconds==milliseconds);
    }
    [menu addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Cancel",@"취소",@"キャンセル",@"取消") style:UIAlertActionStyleCancel handler:nil]];
    [presenter presentViewController:menu animated:YES completion:nil];
}
- (void)disconnectCostume {
    if (!_costumeConnected && !_costumeConnecting) return;
    ++_costumeAttempt;
    _costumeConnected=_costumeConnecting=_openCostumeTool=NO;
    SIFASMVBindingsStopPreview();
    ElichikaPythonCall(@"_disconnect_home_costume",^(__unused NSDictionary *reply) {
        if (self.costumeConnecting || self.costumeConnected) return;
        WKWebView *editor=self.sectionWebViews[@3];
        if (editor && !editor.loading && ELIsPanelURL(editor.URL))
            [editor evaluateJavaScript:@"window.ElichikaNavigation&&window.ElichikaNavigation.refreshHomeCostume()" completionHandler:nil];
    });
}
- (void)costumeUnavailable {
    [self disconnectCostume];
    UIViewController *presenter=ElichikaHostPresenter();
    if (!presenter || presenter.presentedViewController || UIApplication.sharedApplication.applicationState!=UIApplicationStateActive) return;
    UIAlertController *message=[UIAlertController alertControllerWithTitle:ELButtonText(@"Preview unavailable",@"미리보기를 연결할 수 없습니다",@"プレビューに接続できません",@"無法連接預覽")
        message:ELButtonText(@"Open Home or a 3D MV. Wait for the server to be ready and for any export to finish, then try again. You can still check files.",
            @"홈이나 3D MV를 열고 서버 준비와 내보내기가 끝난 뒤 다시 시도하세요. 파일 검사는 계속 사용할 수 있습니다.",
            @"ホームまたは3D MVを開き、サーバーの準備と書き出しが終わってから再度お試しください。ファイル確認は引き続き使えます。",
            @"請開啟主頁或 3D MV，等待伺服器就緒及匯出完成後再試。仍可檢查檔案。") preferredStyle:UIAlertControllerStyleAlert];
    [message addAction:[UIAlertAction actionWithTitle:ELButtonText(@"OK",@"확인",@"OK",@"確定") style:UIAlertActionStyleCancel handler:nil]];
    [presenter presentViewController:message animated:YES completion:nil];
}
- (void)openCostumeForm {
    if (!_costumeConnected || !SIFASMVBindingsPreviewActive()) { [self costumeUnavailable]; return; }
    _openCostumeTool=YES;
    [self selectDestination:(NSInteger)elichika::Destination::assetTools];
}
- (void)checkCostume:(NSUInteger)attempt until:(NSTimeInterval)deadline {
    ElichikaPythonCall(@"_home_costume_status",^(NSDictionary *reply) {
        if (attempt!=self.costumeAttempt || !self.costumeConnecting) return;
        if (!SIFASMVBindingsPreviewActive() || !ELCore().ready() || !self.managementAvailable ||
            NSProcessInfo.processInfo.systemUptime>=deadline) { [self costumeUnavailable]; return; }
        if ([reply[@"connected"] isEqual:@YES]) {
            self.costumeConnecting=NO;
            self.costumeConnected=YES;
            [self openCostumeForm];
            return;
        }
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,100*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
            if (attempt==self.costumeAttempt && self.costumeConnecting) [self checkCostume:attempt until:deadline];
        });
    });
}
- (void)connectCostume {
    if (_costumeConnecting || _costumeConnected) return;
    if (!ELProfileSupported || !ELCore().ready() || !_managementAvailable ||
        !SIFASMVBindingsCanPreviewHome()) { [self costumeUnavailable]; return; }
    _costumeConnecting=YES;
    NSUInteger attempt=++_costumeAttempt;
    uint64_t generation=ELCore().generation();
    ElichikaPythonOfferHomeCostume(^(int fd,NSData *key) {
        if (attempt!=self.costumeAttempt || !self.costumeConnecting) { if (fd>=0) ::close(fd); return; }
        if (fd<0 || key.length!=32 || generation!=ELCore().generation() || !ELCore().ready() ||
            !self.managementAvailable || !SIFASMVBindingsCanPreviewHome()) {
            if (fd>=0) ::close(fd);
            [self costumeUnavailable];return;
        }
        if (!SIFASMVBindingsConnectCostume(fd,0,key)) { [self costumeUnavailable];return; }
        [self checkCostume:attempt until:NSProcessInfo.processInfo.systemUptime+4.0];
    });
}
- (void)presentCostume {
    UIViewController *presenter=ElichikaHostPresenter();
    if (!presenter || presenter.presentedViewController) return;
    NSString *info=ELButtonText(@"Select a member and costume shown once on Home or in the current 3D MV. Send a saved iOS .unity to preview its body. Leaving the scene or disconnecting restores it. Restore before MP4 export.",
        @"홈이나 현재 3D MV에 한 번만 등장하는 멤버와 의상을 고르고 저장한 iOS용 .unity 파일을 보내세요. 호환되는 몸체만 미리 봅니다. 화면을 떠나거나 연결을 끊으면 복원됩니다. MP4 저장 전에는 먼저 원복하세요.",
        @"ホームまたは3D MVで一度だけ登場するメンバーと衣装を選び、保存したiOS用 .unity を送信します。ボディのみ表示します。画面を離れるか切断すると元に戻ります。MP4出力前に元に戻してください。",
        @"請選擇主頁或目前 3D MV 中只出現一次的成員及服裝，傳送已儲存的 iOS .unity 檔案。僅預覽相容的身體模型。離開畫面或中斷連線就會還原。匯出 MP4 前請先還原。");
    UIAlertController *menu=[UIAlertController alertControllerWithTitle:ELButtonText(@"Home & MV costume preview",@"홈·MV 의상 미리보기",@"ホーム・MV衣装プレビュー",@"首頁與 MV 服裝預覽")
        message:info preferredStyle:UIAlertControllerStyleAlert];
    __weak UIAlertController *weakMenu=menu;
    if (!_costumeConnecting) {
        BOOL connected=_costumeConnected;
        NSString *title=connected?ELButtonText(@"Open costume tool",@"의상 도구 열기",@"衣装ツールを開く",@"開啟服裝工具")
            :ELButtonText(@"Connect to this game",@"이 게임에 연결",@"このゲームに接続",@"連接此遊戲");
        [menu addAction:[UIAlertAction actionWithTitle:title style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
            ELAfterMenuDismissal(weakMenu,^{ if (connected) [self openCostumeForm]; else [self connectCostume]; });
        }]];
    }
    if (_costumeConnected || _costumeConnecting)
        [menu addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Disconnect and restore",@"연결 끊고 원복",@"切断して元に戻す",@"中斷連線並還原")
            style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) { [self disconnectCostume]; }]];
    [menu addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Close",@"닫기",@"閉じる",@"關閉") style:UIAlertActionStyleCancel handler:nil]];
    [presenter presentViewController:menu animated:YES completion:nil];
}
// A native destination alongside the four retained WebKit documents.
// The row descriptors contain values only, never blocks retaining this controller.
- (void)updateGameSettings {
    if (_selectedDestination!=(NSInteger)elichika::Destination::gameSettings) return;
    BOOL ready=ELClientControlsAvailable();
    NSNumber *outline=ready ? SIFASMVBindingsPlaybackOutlines() : nil;
    NSNumber *fabric=ready ? SIFASMVBindingsPlaybackFabric() : nil;
    id<SIFASMVDeviceCheckMenu> picker=ready ? SIFASMVDeviceCheckMenuProvider() : nil;
    NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;
    auto corner=ELConfiguredCornerHold();
    NSArray *key=@[ELAppUILanguage() ?: @"", @(ready), @(_managementAvailable), @(picker!=nil),
        outline ?: NSNull.null, fabric ?: NSNull.null, @([defaults boolForKey:@"SIFASFastIntro"]),
        @(corner.points), @(corner.milliseconds), @(ELMVLanguageIndex())];
    if ([_settingsKey isEqual:key]) return;
    _settingsKey=key;
    NSMutableArray *sections=[NSMutableArray array];
    void (^group)(NSString *,NSString *)=^(NSString *title,NSString *hint) {
        [sections addObject:@{@"title":title,@"hint":hint ?: @"",@"rows":[NSMutableArray array]}];
    };
    void (^row)(NSString *,NSString *,NSString *,id)=^(NSString *route,NSString *title,NSString *icon,id value) {
        [sections.lastObject[@"rows"] addObject:@{@"route":route,@"title":title,@"icon":icon,@"value":value ?: NSNull.null}];
    };
    if (!ready) {
        group([self destinationTitle:(NSInteger)elichika::Destination::gameSettings],
              ELButtonText(@"Open Game at the top right once to enable these controls.",
               @"오른쪽 위 ‘게임으로’를 눌러 게임을 한 번 열면 설정을 사용할 수 있어요.",
               @"右上の「ゲームへ」で一度ゲームを開いてください。",@"請先點右上角的按鈕開啟遊戲。"));
    } else {
        group(ELButtonText(@"Display & startup",@"화면 및 시작",@"表示と起動",@"顯示與啟動"),nil);
        row(@"showCamera",ELButtonText(@"Field of view (FOV)",@"시야각(FOV) 조절",@"視野角(FOV)調整",@"調整視角（FOV）"),@"camera",nil);
        row(@"showOrientation",ELButtonText(@"Orientation lock",@"화면 방향 고정",@"画面の向きを固定",@"鎖定螢幕方向"),@"lock.rotation",nil);
        if (_managementAvailable) row(@"quality",ELButtonText(@"Game graphics quality (60 fps)",@"게임 화질 설정 (60fps)",@"ゲーム画質設定 (60fps)",@"遊戲畫質設定（60 fps）"),@"display",nil);
        row(@"intro",ELButtonText(@"Fast intro",@"인트로 빠르게",@"イントロ高速",@"快速開場"),@"forward.fill",@([defaults boolForKey:@"SIFASFastIntro"]));
        group(ELButtonText(@"MV & costumes",@"MV 및 의상",@"MVと衣装",@"MV 與服裝"),nil);
        if (outline) row(@"outline",ELButtonText(@"SIFAC MV · Thin distant outlines",@"SIFAC MV · 먼 인물 외곽선 가늘게",@"SIFAC MV · 遠くの輪郭線を細くする",@"SIFAC MV · 細化遠處人物輪廓"),@"person.crop.circle",outline);
        if (fabric) row(@"fabric",ELButtonText(@"Smooth costume patterns",@"의상 무늬 부드럽게",@"衣装の模様を滑らかにする",@"平滑服裝圖樣"),@"square.grid.2x2",fabric);
        if (picker) row(@"slots",[picker stageSlotsTitle],@"rectangle.3.offgrid",nil);
        if (_managementAvailable) {
            row(@"stage",ELButtonText(@"Choose SIFAC stage",@"SIFAC 무대 선택",@"SIFACステージ選択",@"選擇 SIFAC 舞台"),@"photo",nil);
            row(@"costume",ELButtonText(@"Home & MV costume preview",@"홈·MV 의상 미리보기",@"ホーム・MV衣装プレビュー",@"首頁與 MV 服裝預覽"),@"eye",nil);
        }
        row(@"export",ELButtonText(@"Export MV as MP4",@"MV를 MP4로 내보내기",@"MVをMP4に書き出す",@"將 MV 匯出為 MP4"),@"square.and.arrow.up",nil);
        group(ELButtonText(@"Menu shortcut",@"메뉴 열기",@"メニュー操作",@"選單捷徑"),ElichikaHostCornerHoldHint());
        row(@"area",ELButtonText(@"Corner hold area",@"길게 누를 영역",@"長押しの範囲",@"角落長按範圍"),@"hand.point.up",ELCornerAreaLabel(corner.points));
        row(@"duration",ELButtonText(@"Hold duration",@"길게 누를 시간",@"長押しの時間",@"角落長按時間"),@"timer",ELCornerDurationLabel(corner.milliseconds));
        group(ELButtonText(@"Diagnostics & reset",@"점검 및 초기화",@"診断とリセット",@"診斷與重置"),nil);
        if (picker) row(@"check",[picker deviceCheckTitle],@"waveform.path.ecg",nil);
        row(@"reset",ELButtonText(@"Restore game view defaults",@"게임 보기 설정 초기화",@"ゲーム表示設定を初期化",@"還原遊戲顯示設定"),@"arrow.counterclockwise",nil);
    }
    _settingsSections=sections;
    [_settingsTable reloadData];
}
- (NSInteger)numberOfSectionsInTableView:(UITableView *)table { return _settingsSections.count; }
- (NSInteger)tableView:(UITableView *)table numberOfRowsInSection:(NSInteger)s { return [_settingsSections[s][@"rows"] count]; }
- (NSString *)tableView:(UITableView *)table titleForHeaderInSection:(NSInteger)s { return _settingsSections[s][@"title"]; }
- (NSString *)tableView:(UITableView *)table titleForFooterInSection:(NSInteger)s {
    NSString *hint=_settingsSections[s][@"hint"]; return hint.length ? hint : nil;
}
- (UITableViewCell *)tableView:(UITableView *)table cellForRowAtIndexPath:(NSIndexPath *)index {
    NSDictionary *item=_settingsSections[index.section][@"rows"][index.row];
    NSString *route=item[@"route"];
    UITableViewCell *cell=[table dequeueReusableCellWithIdentifier:route];
    if (!cell) cell=[[UITableViewCell alloc] initWithStyle:UITableViewCellStyleSubtitle reuseIdentifier:route];
    cell.accessibilityIdentifier=[@"game." stringByAppendingString:route];
    cell.textLabel.text=item[@"title"];
    cell.textLabel.font=[UIFont preferredFontForTextStyle:UIFontTextStyleBody];
    cell.textLabel.adjustsFontForContentSizeCategory=YES;
    cell.textLabel.numberOfLines=0;
    BOOL reset=[route isEqual:@"reset"];
    cell.backgroundColor=ELPanelSurface(YES);
    cell.textLabel.textColor=reset ? UIColor.systemRedColor : UIColor.labelColor;
    cell.imageView.image=[UIImage systemImageNamed:item[@"icon"]];
    cell.imageView.tintColor=reset ? UIColor.systemRedColor : self.view.tintColor;
    id value=item[@"value"];
    if ([value isKindOfClass:NSNumber.class]) {
        UISwitch *toggle=[UISwitch new];
        toggle.accessibilityIdentifier=route;
        toggle.accessibilityLabel=item[@"title"];
        toggle.on=[value boolValue];
        [toggle addTarget:self action:@selector(gameSwitchChanged:) forControlEvents:UIControlEventValueChanged];
        cell.accessoryView=toggle;
        cell.selectionStyle=UITableViewCellSelectionStyleNone;
    } else {
        cell.detailTextLabel.text=[value isKindOfClass:NSString.class] ? value : nil;
        cell.detailTextLabel.textColor=UIColor.secondaryLabelColor;
        cell.detailTextLabel.numberOfLines=0;
        cell.detailTextLabel.adjustsFontForContentSizeCategory=YES;
        cell.accessoryType=reset ? UITableViewCellAccessoryNone : UITableViewCellAccessoryDisclosureIndicator;
    }
    return cell;
}
- (void)gameSwitchChanged:(UISwitch *)sender {
    NSString *route=sender.accessibilityIdentifier;
    if ([route isEqual:@"outline"]) SIFASMVBindingsSetPlaybackOutlines(sender.on);
    else if ([route isEqual:@"fabric"]) SIFASMVBindingsSetPlaybackFabric(sender.on);
    else if ([route isEqual:@"intro"]) {
        [NSUserDefaults.standardUserDefaults setBool:sender.on forKey:@"SIFASFastIntro"];
        ELClientApplyPreferences();
    }
    [self updateGameSettings];
}
- (void)tableView:(UITableView *)table didSelectRowAtIndexPath:(NSIndexPath *)index {
    [table deselectRowAtIndexPath:index animated:YES];
    if (!ELClientControlsAvailable() || self.presentedViewController) return;
    NSString *route=_settingsSections[index.section][@"rows"][index.row][@"route"];
    UISwitch *toggle=(UISwitch *)[table cellForRowAtIndexPath:index].accessoryView;
    if ([toggle isKindOfClass:UISwitch.class]) {
        [toggle setOn:!toggle.on animated:YES]; [self gameSwitchChanged:toggle]; return;
    }
    if ([route isEqual:@"showCamera"] || [route isEqual:@"showOrientation"]) ELClientOpenControl(route);
    else if ([route isEqual:@"slots"]) [SIFASMVDeviceCheckMenuProvider() presentStageSlots];
    else if ([route isEqual:@"check"]) [SIFASMVDeviceCheckMenuProvider() presentDeviceCheck];
    else if ([route isEqual:@"costume"]) [self presentCostume];
    else if ([route isEqual:@"area"] || [route isEqual:@"duration"]) [self showCornerHoldChoice:[route isEqual:@"area"]];
    else if ([route isEqual:@"export"]) ElichikaPresentMVExportMenu(ElichikaHostPresenter());
    else if ([route isEqual:@"stage"] && _managementAvailable) {
        // Pass only a song code and a slot label to the installed-stage form.
        // Opening the form must never stop the server or change an assignment.
        NSString *arguments=@"";
        if (![SIFASMVExportStatus()[@"busy"] boolValue]) {
            NSDictionary *picker=SIFASMVBindingsStagePicker(nil,0);
            NSInteger song=[picker[@"live"] integerValue]-93000;
            int index=elichika::stageSlots::slot([picker[@"current"] intValue]);
            NSString *slot=index<0?nil:@[@"hall",@"outdoor",@"special"][index];
            if (song>0 && song<2000 && slot)
                arguments=[NSString stringWithFormat:@"'%04ld','%@'",(long)song,slot];
        }
        self.requestedContentScript=[NSString stringWithFormat:@"window.ElichikaOpenSifacStage&&window.ElichikaOpenSifacStage(%@)",arguments];
        [self selectDestination:(NSInteger)elichika::Destination::content];

    } else if ([route isEqual:@"quality"] && _managementAvailable) {
        self.requestedContentScript=@"window.ElichikaOpenGameQuality&&window.ElichikaOpenGameQuality()";
        [self selectDestination:(NSInteger)elichika::Destination::content];
    } else if ([route isEqual:@"reset"]) {
        UIAlertController *confirm=[UIAlertController alertControllerWithTitle:[table cellForRowAtIndexPath:index].textLabel.text
            message:ELButtonText(@"Reset FOV, orientation and fast intro?",@"시야각, 화면 방향, 빠른 인트로를 기본값으로 되돌릴까요?",@"視野角、画面の向き、イントロ高速を初期化しますか？",@"重置視角、螢幕方向和快速開場？") preferredStyle:UIAlertControllerStyleAlert];
        [confirm addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Cancel",@"취소",@"キャンセル",@"取消") style:UIAlertActionStyleCancel handler:nil]];
        [confirm addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Reset",@"초기화",@"リセット",@"重置") style:UIAlertActionStyleDestructive handler:^(__unused UIAlertAction *action) {
            NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;
            [defaults setDouble:0.75 forKey:@"SIFASFOVMinimum"]; [defaults setDouble:1.0 forKey:@"SIFASFOVMaximum"];
            [defaults setBool:NO forKey:@"SIFASFastIntro"]; [defaults setInteger:0 forKey:@"SIFASOrientation"];
            ELClientApplyPreferences(); [self updateGameSettings];
        }]];
        [self presentViewController:confirm animated:YES completion:nil];
    }
}
- (void)showGameSettings {
    if (!_settingsTable) {
        _settingsTable=[[UITableView alloc] initWithFrame:CGRectZero style:UITableViewStyleInsetGrouped];
        _settingsTable.translatesAutoresizingMaskIntoConstraints=NO;
        _settingsTable.dataSource=self; _settingsTable.delegate=self;
        _settingsTable.estimatedRowHeight=54;
        _settingsTable.backgroundColor=ELPanelSurface(NO);
        _settingsTable.rowHeight=UITableViewAutomaticDimension;
        _settingsTable.cellLayoutMarginsFollowReadableWidth=YES;
        [_webContainer addSubview:_settingsTable];
        [NSLayoutConstraint activateConstraints:@[
            [_settingsTable.leadingAnchor constraintEqualToAnchor:_webContainer.leadingAnchor],
            [_settingsTable.trailingAnchor constraintEqualToAnchor:_webContainer.trailingAnchor],
            [_settingsTable.topAnchor constraintEqualToAnchor:_webContainer.topAnchor],
            [_settingsTable.bottomAnchor constraintEqualToAnchor:_webContainer.bottomAnchor]]];
    }
    [self.view endEditing:YES];
    for (WKWebView *view in _sectionWebViews.allValues) view.hidden=YES;
    _web=nil;
    _settingsTable.hidden=NO; [_webContainer bringSubviewToFront:_settingsTable];
    [self.view setNeedsLayout]; [self refresh];
}
- (void)dealloc {
    for (WKWebView *web in _sectionWebViews.allValues)
        [web.configuration.userContentController removeScriptMessageHandlerForName:@"elichika"];
}
- (void)close { if (ELCore().started()) ELHidePanel(); }
- (void)toggleServerButton {
    ELButtonPolicy().toggle();
    [NSUserDefaults.standardUserDefaults setBool:ELButtonPolicy().visible() forKey:ELShowServerButtonKey];
    ELRefreshMenu(); [self refresh];
}
- (void)retrySetup {
    if (_web && [_failedPanels containsObject:_web]) {
        NSNumber *section=@(_selectedWebSection); NSString *entry=_sectionTargets[section];
        NSURL *target=_web.URL ?: [NSURL URLWithString:entry ?: @""];
        if (ELIsPanelURL(target)) {
            [_failedPanels removeObject:_web]; [self loadPanelURL:target];
            if (entry) _sectionTargets[section]=entry; [self refresh];
        }
        return;
    }
    if (!ELProfileSupported || !ELRoutingPrepared) return;
    [self.retry setEnabled:NO];
    ElichikaPythonCall(@"status",^(NSDictionary *status) {
        if ([status[@"ready"] boolValue]) {
            const auto generation=ELCore().begin(); ELHookError=nil;
            ELReceiveStatus(status,generation);
        }
        else ELBeginBackend();
    });
}
- (void)reselectStorage {
    if (!ELStorageError || ELCore().started()) return;
    _storageReselect.enabled=NO;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        NSError *error=nil; NSDictionary *result=ELChooseAssetDirectory(&error);
        dispatch_async(dispatch_get_main_queue(),^{
            self.storageReselect.enabled=YES;
            if (error || !result) {
                if (!(error.code==2 && [error.domain isEqual:@"ElichikaDocument"])) ELHookError=error.localizedDescription;
                [self refresh]; return;
            }
            // Recovery precedes successful setup, so no Python scope/jobs use
            // an old library. A running session still needs a process restart.
            if (!ELCore().started()) {
                ELStorageError=NO; ELConfiguration=nil; ELHookError=nil; ELBeginBackend();
            }
        });
    });
}
- (void)restoreStorage {
    if (!ELStorageError || ELCore().started()) return;
    NSError *error=nil;
    if (!ELRestoreAssetDirectory(&error)) { ELHookError=error.localizedDescription; [self refresh]; return; }
    ELStorageError=NO; ELConfiguration=nil; ELHookError=nil; ELBeginBackend();
}
- (void)refresh {
    if (!self.isViewLoaded) return;
    _candidateLabel.hidden=!ELExperimentalArchivePending;
    _buttonVisibility.title=ELButtonPolicy().visible()
        ? ELButtonText(@"Hide button",@"버튼 숨기기",@"ボタンを隠す")
        : ELButtonText(@"Show button",@"버튼 표시",@"ボタンを表示");
    _buttonVisibility.accessibilityLabel=ELButtonPolicy().visible()
        ? ELButtonText(@"Hide server button",@"서버 버튼 숨기기",@"サーバーボタンを隠す")
        : ELButtonText(@"Show server button",@"서버 버튼 표시",@"サーバーボタンを表示");
    NSString *error=ELHookError ?: [NSString stringWithUTF8String:ELCore().error().c_str()];
    _statusLabel.numberOfLines=error.length ? 0 : 1;
    if (error.length) _statusLabel.text=[NSString stringWithFormat:ELButtonText(@"Setup could not finish.\n%@",@"준비를 마치지 못했어요.\n%@",@"セットアップを完了できませんでした。\n%@",@"無法完成設定。\n%@"),error];
    else if (ELCore().started() && !ELCore().ready() && ELPanelReady()) {
        NSDictionary *server=ELRuntimeStatus[@"server"];
        NSString *state=[server[@"state"] isKindOfClass:NSString.class] ? server[@"state"] : server[@"phase"];
        NSString *serverError=ELMessage(server[@"error"]);
        _statusLabel.text=serverError.length ? [ELButtonText(@"Server: ",@"서버 오류 · ",@"サーバーエラー · ",@"伺服器錯誤 · ") stringByAppendingString:serverError]
            : [NSString stringWithFormat:ELButtonText(@"Server %@ · management available",@"서버 %@ · 관리 화면 사용 가능",@"サーバー%@ · 管理画面を使用できます",@"伺服器%@ · 可使用管理介面"),ELServerStateTitle(state)];
    }
    else if (ELCore().ready()) _statusLabel.text=[ELConfiguration[@"core_only"] boolValue]
        ? ELButtonText(@"Core server probe ready",@"서버 점검 준비됨",@"サーバーの確認準備が完了しました",@"伺服器檢查已就緒")
        : (ELExperimentalArchivePending ? ELButtonText(@"Local ready",@"로컬 서버 준비됨",@"ローカル準備完了")
           : ELButtonText(@"Ready",@"준비됨",@"準備完了"));
    else _statusLabel.text=ELProgress ?: ELButtonText(@"Preparing your local server and tools…",@"로컬 서버와 도구 준비 중…",@"ローカルサーバーとツールを準備中…",@"正在準備本機伺服器與工具…");
    BOOL busy=!ELCore().ready() && !error.length && !(ELCore().started() && ELPanelReady());
    if (busy) [_spinner startAnimating]; else [_spinner stopAnimating];
    BOOL pageFailed=_web && [_failedPanels containsObject:_web];
    if (pageFailed) {
        _statusLabel.numberOfLines=0;
        NSString *notice=ELButtonText(@"This page stopped. Unsaved edits may be lost; retry reloads this page only.",
            @"이 페이지가 중지되었습니다. 저장 전 편집은 사라졌을 수 있습니다. 다시 시도하면 이 페이지만 새로 엽니다.",
            @"ページが停止しました。未保存の編集は失われた可能性があります。再試行でこのページだけを開き直します。");
        _statusLabel.text=[NSString stringWithFormat:@"%@\n%@",notice,[_panelErrors objectForKey:_web] ?: @""];
    }
    [_retry setTitle:pageFailed ? ELButtonText(@"Reload page",@"페이지 다시 열기",@"ページを再読み込み") : ELButtonText(@"Retry setup",@"준비 다시 시도",@"セットアップを再試行") forState:UIControlStateNormal];
    _retry.hidden=!error.length && !pageFailed; _retry.enabled=ELProfileSupported && ELRoutingPrepared;
    _storageRecovery.hidden=!ELStorageError;
    _storageReselect.hidden=!ELStorageError;
    if (_viewerExpanded && (pageFailed || error.length || ELStorageError)) {
        _viewerExpanded=NO;
        _viewerHeader.arrangedSubviews.firstObject.hidden=NO;
        _viewerHeader.arrangedSubviews[2].hidden=NO;
        [self.navigationController setNavigationBarHidden:NO animated:NO];
        [self.view setNeedsLayout];
    }
    _managementAvailable=elichika::managementAvailable(ELCore().started(),ELCore().ready(),ELPanelReady())
        && ![ELConfiguration[@"core_only"] boolValue];
    NSString *language=ELAppUILanguage();
    if ((_costumeConnecting || _costumeConnected) &&
        (!_managementAvailable || !ELCore().ready() || (_costumeConnected && !SIFASMVBindingsPreviewActive())))
        [self disconnectCostume];
    if (_renderedDestination!=_selectedDestination || _renderedAvailable!=_managementAvailable || ![_renderedLanguage isEqual:language]) {
        _renderedDestination=_selectedDestination; _renderedAvailable=_managementAvailable; _renderedLanguage=language;
        self.navigationItem.rightBarButtonItem.title=ELButtonText(@"Game",@"게임으로",@"ゲームへ");
        _candidateLabel.text=ELButtonText(@"Preview",@"미리보기",@"プレビュー");
        [_storageRecovery setTitle:ELButtonText(@"Use default asset folder",@"앱 기본 보관 폴더 사용",@"アプリの既定フォルダを使用") forState:UIControlStateNormal];
        [_storageReselect setTitle:ELButtonText(@"Choose asset folder again",@"에셋 보관 폴더 다시 선택",@"アセット保管フォルダを再選択") forState:UIControlStateNormal];
        for (UIButton *button in _destinationButtons) {
            [button setTitle:[self destinationTitle:button.tag] forState:UIControlStateNormal];
            button.enabled=_managementAvailable || button.tag==(NSInteger)elichika::Destination::gameSettings;
            button.backgroundColor=button.tag==_selectedDestination ? [self.view.tintColor colorWithAlphaComponent:0.14] : UIColor.clearColor;
        }
        [_destinationPicker setTitle:[[self destinationTitle:_selectedDestination] stringByAppendingString:@"  ▾"] forState:UIControlStateNormal];
    }
    NSString *cornerHint=ElichikaHostCornerHoldHint();
    _cornerGuidance.text=cornerHint;
    _buttonVisibility.accessibilityHint=cornerHint;
    self.navigationItem.rightBarButtonItem.enabled=ELCore().started();
    [self updateGameSettings];
    if (_selectedDestination==(NSInteger)elichika::Destination::gameSettings) return;
    if (_managementAvailable && !_initialPanelLoaded) { _initialPanelLoaded=YES; [self openSection]; }
}
- (void)openSection {
    NSString *url;
    if (_selectedWebSection==0) {
        NSURLComponents *parts=[NSURLComponents componentsWithString:ELRuntimeStatus[@"admin_url"] ?: @""];
        parts.path=@"/ios/"; parts.fragment=nil; url=parts.URL.absoluteString;
    }
    else if (_selectedWebSection==1) url=[ELAccountsURL() absoluteString];
    else if (_selectedWebSection==2) url=ELRuntimeStatus[@"admin_url"];
    else url=ELRuntimeStatus[@"tools_url"];
    NSURL *target=[NSURL URLWithString:url ?: @""];
    if (!ELIsPanelURL(target)) return;
    NSInteger section=_selectedWebSection;
    WKWebView *web=[self activateSection:section]; if (!web) return;
    // Internal navigation belongs to this retained document. Comparing its
    // original entry URL (including auth/origin) avoids reloading editors when
    // a tab is revisited, while a server-origin change still gets a fresh page.
    if (![_sectionTargets[@(section)] isEqual:target.absoluteString]) [self loadPanelURL:target];
    else [self applyDestinationToWebView:web];
    [self refresh];
}
- (WKWebView *)activateSection:(NSInteger)section {
    if (section<0 || section>3) return nil;
    NSNumber *key=@(section); WKWebView *web=_sectionWebViews[key];
    if (!web) {
        WKWebViewConfiguration *configuration=[WKWebViewConfiguration new];
        configuration.websiteDataStore=WKWebsiteDataStore.defaultDataStore;
        // MV Studio starts its sound from the motion clock, which may run
        // after WebKit's gesture token for the Play button has expired.
        if (section==3) configuration.mediaTypesRequiringUserActionForPlayback=WKAudiovisualMediaTypeNone;
        ELPanelMessageHandler *handler=[ELPanelMessageHandler new]; handler.target=self;
        [configuration.userContentController addScriptMessageHandler:handler name:@"elichika"];
        // A reply also carries this document's nonce: navigating the same WK
        // while a picker is open cannot resolve a newer document's request ID.
        NSString *script=@"(()=>{window.ElichikaUnifiedNavigation=true;const p=new Map();let n=0;const d=(globalThis.crypto&&crypto.randomUUID)?crypto.randomUUID():String(Date.now())+'-'+Math.random();window.__elichikaNativeDocument=d;window.ElichikaIOS=Object.freeze({request:(action,options={})=>new Promise((resolve,reject)=>{const id=String(++n);p.set(id,{resolve,reject});window.webkit.messageHandlers.elichika.postMessage({...options,id,action,document:d});})});window.addEventListener('elichika-native-result',e=>{const x=e.detail;if(!x||x.document!==d)return;const j=p.get(x.id);if(j){p.delete(x.id);x.error?j.reject(Error(x.error)):j.resolve(x.result)}})})();";
        [configuration.userContentController addUserScript:[[WKUserScript alloc] initWithSource:script injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
        if (section==3) {
            [configuration.userContentController addUserScript:[[WKUserScript alloc]
                initWithSource:ELOriginalMVBridgeScript() injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
        }
        if (section==0 || section==3) {
            NSString *languageScript=[NSString stringWithFormat:@"window.ElichikaIOSLanguage=%@;",ELJSON(ELAppUILanguage())];
            [configuration.userContentController addUserScript:[[WKUserScript alloc] initWithSource:languageScript injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
        }
        if (@available(iOS 14.5,*)) {} else {
            [configuration.userContentController addUserScript:[[WKUserScript alloc]
                initWithSource:ELPageDownloadScript() injectionTime:WKUserScriptInjectionTimeAtDocumentStart forMainFrameOnly:YES]];
        }
        web=[[WKWebView alloc] initWithFrame:CGRectZero configuration:configuration];
        web.navigationDelegate=self; web.UIDelegate=self; web.translatesAutoresizingMaskIntoConstraints=NO;
        _sectionWebViews[key]=web; [_webContainer addSubview:web];
        [NSLayoutConstraint activateConstraints:@[[web.topAnchor constraintEqualToAnchor:_webContainer.topAnchor],
            [web.leadingAnchor constraintEqualToAnchor:_webContainer.leadingAnchor],
            [web.trailingAnchor constraintEqualToAnchor:_webContainer.trailingAnchor],
            [web.bottomAnchor constraintEqualToAnchor:_webContainer.bottomAnchor]]];
    }
    // Lazy, bounded to four documents. Hidden views stay attached and retain
    // JS/undo/form state; WebKit need not paint their layers while hidden.
    for (WKWebView *other in _sectionWebViews.allValues) other.hidden=(other!=web);
    _settingsTable.hidden=YES;
    _web=web; [_webContainer bringSubviewToFront:web];
    return web;
}
- (WKNavigation *)loadPanelURL:(NSURL *)target {
    if (!ELIsPanelURL(target)) return nil;
    NSInteger section=_selectedWebSection;
    WKWebView *web=[self activateSection:section]; if (!web) return nil;
    _sectionTargets[@(section)]=target.absoluteString; [_failedPanels removeObject:web]; [_panelErrors removeObjectForKey:web];
    NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:target];
    [request setValue:ELConfiguration[@"token"] forHTTPHeaderField:@"X-Elichika-Local-Access"];
    return [web loadRequest:request];
}
- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web {
    if (web==_sectionWebViews[@3]) {
        ++_originalMVDocumentGeneration;
        _originalMVDocument=nil;
        [self detachOriginalMVPreview];
    }
    if (![_sectionWebViews.allValues containsObject:web]) return;
    [_failedPanels addObject:web];
    [_panelErrors setObject:ELButtonText(@"WebKit ended the page's content process.",@"WebKit이 페이지의 웹 프로세스를 종료했습니다.",@"WebKitがページのコンテンツプロセスを終了しました。") forKey:web];
    if (web==_web) [self refresh];
}
- (void)webView:(WKWebView *)web didStartProvisionalNavigation:(WKNavigation *)navigation {
    if (web==_sectionWebViews[@3]) {
        ++_originalMVDocumentGeneration;
        _originalMVDocument=nil;
        [self detachOriginalMVPreview];
    }
    [_failedPanels removeObject:web]; [_panelErrors removeObjectForKey:web];
#if ELICHIKA_SIMULATOR_PROBE
    if (web==_web && _managementProbeReply && _managementProbeStep==2) _managementProbeNavigation=navigation;
#endif
}
- (void)webView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation {
    if (web==_sectionWebViews[@3] && ELIsOriginalMVEditorURL(web.URL)) {
        const NSUInteger generation=_originalMVDocumentGeneration;
        [web evaluateJavaScript:@"window.__elichikaNativeDocument" completionHandler:^(id value, NSError *error) {
            if (!error && generation==self.originalMVDocumentGeneration && web==self.sectionWebViews[@3] &&
                ELIsOriginalMVEditorURL(web.URL) && [value isKindOfClass:NSString.class] &&
                [value length] && [value length]<=128) self.originalMVDocument=value;
        }];
    }
    [self applyLanguageToWebView:web];
    [self applyDestinationToWebView:web];
#if ELICHIKA_SIMULATOR_PROBE
    [self probeWebView:web didFinishNavigation:navigation];
#else
    (void)navigation;
#endif
}
- (void)webView:(WKWebView *)web didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    if (!([error.domain isEqual:NSURLErrorDomain] && error.code==NSURLErrorCancelled)) {
        [_failedPanels addObject:web];
        [_panelErrors setObject:[NSString stringWithFormat:@"%@ (%ld): %@",error.domain,(long)error.code,error.localizedDescription] forKey:web];
        if (web==_web) [self refresh];
    }
#if ELICHIKA_SIMULATOR_PROBE
    if (web==_web && _managementProbeReply && _managementProbeStep==2 &&
        [error.domain isEqual:NSURLErrorDomain] && error.code==NSURLErrorCancelled) return;
    if (web==_web && _managementProbeReply && navigation==_managementProbeNavigation) { [self finishManagementProbe:@"Management navigation failed."]; return; }
    if (web==_web && _storageProbeReply && navigation==_storageProbeNavigation)
        [self finishStorageProbe:[self failedStorageProbe:@"Management navigation failed."]];
#endif
}
- (void)webView:(WKWebView *)web didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self webView:web didFailNavigation:navigation withError:error];
}
#if ELICHIKA_SIMULATOR_PROBE
- (void)finishStorageProbe:(NSDictionary *)reply {
    void (^completion)(NSDictionary *)=_storageProbeReply;
    if (!completion) return;
    _storageProbeReply=nil; _storageProbeNavigation=nil; ++_storageProbeGeneration;
    completion(reply);
}
- (NSDictionary *)failedStorageProbe:(NSString *)message {
    return @{@"ready":@NO,@"persisted":@NO,@"seeded":@NO,
        @"origin_port":@([NSURL URLWithString:_storageProbeOrigin].port.integerValue),@"error":message};
}
- (void)probeStorageService:(NSString *)service port:(NSInteger)port launch:(NSUInteger)launch completion:(void (^)(NSDictionary *))completion {
    if (_storageProbeReply) { completion(@{@"ready":@NO,@"error":@"A management WebView probe is already active."}); return; }
    _storageProbeReply=[completion copy]; _storageProbeService=service; _storageProbeLaunch=launch;
    _storageProbeOrigin=[NSString stringWithFormat:@"http://127.0.0.1:%ld",(long)port];
    _storageProbeHTTPStatus=0; NSUInteger generation=++_storageProbeGeneration;
    NSString *url=ELRuntimeStatus[[service stringByAppendingString:@"_url"]];
    NSURL *target=[NSURL URLWithString:url ?: @""];
    if (![target.scheme isEqual:@"http"] || ![target.host isEqual:@"127.0.0.1"] || target.port.integerValue!=port ||
        !_web.configuration.websiteDataStore.persistent) {
        [self finishStorageProbe:[self failedStorageProbe:@"Management origin or persistent data store does not match."]]; return;
    }
    _selectedWebSection=[service isEqual:@"admin"] ? 2 : 3;
    _storageProbeNavigation=[self loadPanelURL:target];
    if (!_storageProbeNavigation) { [self finishStorageProbe:[self failedStorageProbe:@"Could not navigate the actual management WebView."]]; return; }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,30*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        if (self.storageProbeReply && self.storageProbeGeneration==generation)
            [self finishStorageProbe:[self failedStorageProbe:@"Management WebView storage probe timed out."]];
    });
}
- (void)probeWebView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation {
    if (web==_web && _managementProbeReply && navigation==_managementProbeNavigation) {
        // Accounts has its own scheduled poll and can finish through a redirect
        // that replaces the original navigation token.
        if (_managementProbeStep==2) return;
        if (_managementProbeHTTPStatus!=200) { [self finishManagementProbe:@"The management page did not return HTTP 200."]; return; }
        _managementProof[@"page_loaded"]=@YES; [self pollManagementProbe]; return;
    }
    if (web!=_web || !_storageProbeReply || navigation!=_storageProbeNavigation) return;
    if (_storageProbeHTTPStatus!=200) { [self finishStorageProbe:[self failedStorageProbe:@"The real management page did not return HTTP 200."]]; return; }
    NSDictionary *arguments=@{@"origin":_storageProbeOrigin,@"service":_storageProbeService,@"launch":@(_storageProbeLaunch)};
    NSString *script=[NSString stringWithFormat:@"(()=>{const a=%@,k='elichika.simulator.preferences-persistence.v1',v=a.service+'-v1',p=localStorage.getItem(k);let seeded=false;if(a.launch===1){localStorage.setItem(k,v);seeded=localStorage.getItem(k)===v;}return{origin_matches:location.origin===a.origin,prior_present:p!==null,persisted:a.launch===2&&p===v,seeded};})()",ELJSON(arguments)];
    NSUInteger generation=_storageProbeGeneration;
    [web evaluateJavaScript:script completionHandler:^(id value,NSError *error) {
        if (!self.storageProbeReply || self.storageProbeGeneration!=generation) return;
        if (error || ![value isKindOfClass:NSDictionary.class]) {
            [self finishStorageProbe:[self failedStorageProbe:ELProbeJavaScriptFailure(@"Management localStorage evaluation failed.",error)]]; return;
        }
        BOOL persisted=[value[@"persisted"] boolValue],seeded=[value[@"seeded"] boolValue];
        BOOL ready=[value[@"origin_matches"] boolValue] && web.configuration.websiteDataStore.persistent &&
            (self.storageProbeLaunch==1 ? seeded && ![value[@"prior_present"] boolValue] : persisted);
        NSDictionary *reply=@{@"ready":@(ready),@"persisted":@(persisted),@"seeded":@(seeded),
            @"origin_port":@([NSURL URLWithString:self.storageProbeOrigin].port.integerValue)};
        // The next process verifies persistence; this bounded asynchronous
        // interval merely lets WebKit finish its ordinary disk scheduling.
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,self.storageProbeLaunch==1 ? NSEC_PER_SEC : 0),dispatch_get_main_queue(),^{
            if (self.storageProbeReply && self.storageProbeGeneration==generation) [self finishStorageProbe:reply];
        });
    }];
}
- (void)finishManagementProbe:(NSString *)error {
    void (^completion)(NSDictionary *)=_managementProbeReply; if (!completion) return;
    _managementProbeReply=nil; _managementProbeNavigation=nil; _managementAccountNonce=nil; _retentionProbeRunning=NO; ++_managementProbeGeneration;
    _managementProof[@"error"]=error.length ? (id)error : (id)@NO;
    BOOL ready=!error.length;
    for (NSString *key in @[@"actual_management_webview",@"page_loaded",@"javascript_ready",@"state_fetch",@"controls_present",@"native_binding",@"retained_panels",@"go_stopped",@"offline_accounts",@"server_restarted"])
        ready=ready && [_managementProof[key] boolValue];
    _managementProof[@"ready"]=@(ready); completion([_managementProof copy]);
}
- (void)probeRetainedPanels {
    // This is a real WK document-lifetime and reply-routing check, not a 3D
    // render test. Storage probing already visited the Content and Tools pages.
    NSUInteger generation=_managementProbeGeneration;
    WKWebView *manage=_sectionWebViews[@0],*content=_sectionWebViews[@2],*tools=_sectionWebViews[@3];
    if (_web!=manage || !manage || !content || !tools || manage==content || manage==tools || content==tools ||
        manage.loading || content.loading || tools.loading || !ELIsPanelURL(manage.URL) ||
        !ELIsPanelURL(content.URL) || !ELIsPanelURL(tools.URL)) {
        [self finishManagementProbe:@"The lazy retained management documents were unavailable."]; return;
    }
    _retentionProbeRunning=YES;
    NSString *token=NSUUID.UUID.UUIDString;
    NSDictionary *arguments=@{@"token":token};
    NSString *seed=[NSString stringWithFormat:@"(()=>{const a=%@,field=document.createElement('textarea');field.id='elichika-retention-draft';field.hidden=true;field.value='unsaved draft';document.body.appendChild(field);const p={token:a.token,undo:[{vertex:7,before:1,after:2}],selection:[7,11],pagehide:0,reply:false};window.__elichikaRetentionProbe=p;window.addEventListener('pagehide',()=>++p.pagehide);return true;})()",ELJSON(arguments)];
    NSString *check=[NSString stringWithFormat:@"(()=>{const a=%@,p=window.__elichikaRetentionProbe,f=document.getElementById('elichika-retention-draft');return{same:!!p&&p.token===a.token&&p.pagehide===0&&p.undo.length===1&&p.undo[0].after===2&&p.selection.join(',')==='7,11'&&!!f&&f.value==='unsaved draft',reply:!!p&&p.reply===true};})()",ELJSON(arguments)];
    [manage evaluateJavaScript:seed completionHandler:^(id value,NSError *error) {
        if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
        if (error || ![value isEqual:@YES]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"Could not seed the actual management document's unsaved state.",error)]; return; }
        [content evaluateJavaScript:seed completionHandler:^(id contentSeed,NSError *contentError) {
            if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
            if (contentError || ![contentSeed isEqual:@YES]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"Could not seed the actual Content document's unsaved state.",contentError)]; return; }
        self.selectedWebSection=3; [self openSection];
        if (self.web!=tools) { [self finishManagementProbe:@"Revisiting Tools replaced its retained WebView."]; return; }
        NSString *toolSeed=[seed stringByAppendingString:@";window.ElichikaIOS.request('__probe_deferred_status').then(v=>{window.__elichikaRetentionProbe.reply=v.returned_to_origin===true&&v.other_tab_active===true});true;"];
        [tools evaluateJavaScript:toolSeed completionHandler:^(id seeded,NSError *seedError) {
            if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
            if (seedError || ![seeded isEqual:@YES]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"Could not seed the actual Tools document and deferred native request.",seedError)]; return; }
            self.selectedWebSection=0; [self openSection];
            if (self.web!=manage) { [self finishManagementProbe:@"Revisiting Manage replaced its retained WebView."]; return; }
            self.selectedWebSection=2; [self openSection];
            if (self.web!=content) { [self finishManagementProbe:@"Revisiting Content replaced its retained WebView."]; return; }
            ELHidePanel(); ElichikaHostShowManagement();
            if (self.web!=content || ![content isDescendantOfView:self.view] || content.hidden || ELPanelWindow.hidden) {
                [self finishManagementProbe:@"Hiding and reopening management replaced the active document."]; return;
            }
            // The deferred native reply must reach hidden Tools, while Content
            // is active, rather than the current alias or a different document.
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,2*NSEC_PER_SEC/5),dispatch_get_main_queue(),^{
                if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
                [self pollRetainedTools:tools manage:manage script:check generation:generation];
            });
        }];
        }];
    }];
}
- (void)pollRetainedTools:(WKWebView *)tools manage:(WKWebView *)manage script:(NSString *)check generation:(NSUInteger)generation {
    if (!_managementProbeReply || _managementProbeGeneration!=generation) return;
    // Keep Content active until the delayed reply reaches hidden Tools. Poll
    // under the original management deadline; a busy WebKit queue cannot turn
    // a fixed sleep into either a false PASS or an unnecessary failure.
    [tools evaluateJavaScript:check completionHandler:^(id retained,NSError *error) {
        if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
        if (error || ![retained isKindOfClass:NSDictionary.class] || ![retained[@"same"] isEqual:@YES]) {
            [self finishManagementProbe:ELProbeJavaScriptFailure(@"Tools lost its unsaved document state while another tab was active.",error)]; return;
        }
        if (![retained[@"reply"] isEqual:@YES]) {
            dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC/4),dispatch_get_main_queue(),^{
                [self pollRetainedTools:tools manage:manage script:check generation:generation];
            }); return;
        }
        self.selectedWebSection=3; [self openSection];
        if (self.web!=tools) { [self finishManagementProbe:@"Tools was recreated after hiding and reopening management."]; return; }
        [tools evaluateJavaScript:check completionHandler:^(id visible,NSError *visibleError) {
            if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
            if (visibleError || ![visible isKindOfClass:NSDictionary.class] || ![visible[@"same"] isEqual:@YES] || ![visible[@"reply"] isEqual:@YES]) {
                [self finishManagementProbe:ELProbeJavaScriptFailure(@"Revisiting Tools discarded its document state or deferred native reply.",visibleError)]; return;
            }
            self.selectedWebSection=0; [self openSection];
            if (self.web!=manage) { [self finishManagementProbe:@"The management document was recreated after revisiting other tabs."]; return; }
            [manage evaluateJavaScript:check completionHandler:^(id preserved,NSError *preservedError) {
                if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
                if (preservedError || ![preserved isKindOfClass:NSDictionary.class] || ![preserved[@"same"] isEqual:@YES]) {
                    [self finishManagementProbe:ELProbeJavaScriptFailure(@"Manage lost its unsaved document state after tab switching.",preservedError)]; return;
                }
                WKWebView *content=self.sectionWebViews[@2];
                [content evaluateJavaScript:check completionHandler:^(id contentState,NSError *contentError) {
                    if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
                    if (contentError || ![contentState isKindOfClass:NSDictionary.class] || ![contentState[@"same"] isEqual:@YES]) {
                        [self finishManagementProbe:ELProbeJavaScriptFailure(@"Content lost its unsaved document state after tab switching.",contentError)]; return;
                    }
                    self.retentionProbeRunning=NO; self.retainedDocumentsChecked=YES;
                    [self pollManagementProbe];
                }];
            }];
        }];
    }];
}
- (void)probeRetainedAccounts {
    NSUInteger generation=_managementProbeGeneration;
    WKWebView *accounts=_sectionWebViews[@1];
    if (!accounts || accounts!=_web || accounts.loading || ![accounts.URL.path isEqual:@"/ios/server/webui/user/login"]) {
        [self finishManagementProbe:@"The stopped-server Accounts document was unavailable for retention verification."]; return;
    }
    NSString *token=NSUUID.UUID.UUIDString;
    NSDictionary *arguments=@{@"token":token};
    NSString *seed=[NSString stringWithFormat:@"(()=>{const a=%@,f=document.createElement('input');f.hidden=true;f.id='elichika-retention-account-draft';f.value='unsaved account draft';document.body.appendChild(f);window.__elichikaAccountRetention={token:a.token,pagehide:0};window.addEventListener('pagehide',()=>++window.__elichikaAccountRetention.pagehide);return true;})()",ELJSON(arguments)];
    [accounts evaluateJavaScript:seed completionHandler:^(id value,NSError *error) {
        if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
        if (error || ![value isEqual:@YES]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"Could not seed the actual Accounts document's unsaved form state.",error)]; return; }
        for (NSNumber *section in @[@0,@2,@3,@1]) {
            WKWebView *retained=self.sectionWebViews[section];
            self.selectedWebSection=section.integerValue; [self openSection];
            if (self.web!=retained) { [self finishManagementProbe:@"A management tab was recreated during the Accounts retention check."]; return; }
        }
        NSString *check=[NSString stringWithFormat:@"(()=>{const a=%@,p=window.__elichikaAccountRetention,f=document.getElementById('elichika-retention-account-draft');return !!p&&p.token===a.token&&p.pagehide===0&&!!f&&f.value==='unsaved account draft';})()",ELJSON(arguments)];
        [accounts evaluateJavaScript:check completionHandler:^(id retained,NSError *retainedError) {
            if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
            if (retainedError || ![retained isEqual:@YES]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"Accounts lost its unsaved form state after visiting the other three tabs.",retainedError)]; return; }
            self.selectedWebSection=0; [self openSection];
            if (!self.web || self.web!=self.sectionWebViews[@0] || !self.retainedDocumentsChecked) {
                [self finishManagementProbe:@"Could not return to retained management after the offline Accounts check."]; return;
            }
            self.managementProof[@"retained_panels"]=@YES; self.managementProbeNavigation=nil;
            [self pollManagementProbe];
        }];
    }];
}
- (void)scheduleManagementPoll:(NSUInteger)generation {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC/4),dispatch_get_main_queue(),^{
        if (self.managementProbeReply && self.managementProbeGeneration==generation) [self pollManagementProbe];
    });
}
- (void)observeManagementRestart:(NSDictionary *)value {
    using Observation = elichika::ManagementRestartObservation;
    NSString *state=value[@"server_state"];
    NSUInteger current=[value[@"server_generation"] unsignedIntegerValue];
    Observation observed=elichika::observeManagementRestart(_managementStoppedServerGeneration,current,
        [state isEqual:@"stopped"],[state isEqual:@"starting"],[state isEqual:@"ready"] && [value[@"server_ready"] boolValue]);
    if (observed==Observation::Invalid || (_managementRestartAccepted && observed==Observation::Waiting)) {
        [self finishManagementProbe:@"The management service did not retain the accepted Go restart generation."]; return;
    }
    if (observed==Observation::Waiting) return;
    if (!_managementRestartAccepted) {
        if (NSProcessInfo.processInfo.systemUptime>=_managementInteractionDeadline) {
            [self finishManagementProbe:@"Management did not accept the Go restart before its interaction deadline."]; return;
        }
        _managementRestartAccepted=YES;
        _managementProof[@"accepted_restart_server_generation"]=@(current);
        ElichikaHostProbeStage(@"management_restart_accepted");
    }
    if (observed==Observation::Ready && ELCore().ready() && _managementAvailable) {
        _managementProof[@"ready_restart_server_generation"]=@(current);
        _managementProof[@"server_restarted"]=@YES;
        [self finishManagementProbe:nil];
    }
}
- (void)pollManagementProbe {
    if (!_managementProbeReply) return;
    if (_managementProbeStep==0 && !_retainedDocumentsChecked) {
        if (!_retentionProbeRunning) [self probeRetainedPanels];
        return;
    }
    NSUInteger generation=_managementProbeGeneration;
    if (_managementProbeStep==2) {
        WKWebView *accounts=_sectionWebViews[@1];
        if (!accounts || _web!=accounts) {
            [self finishManagementProbe:@"The active WebView changed during the offline Accounts check."]; return;
        }
        if (accounts.loading || !ELIsOfflineAccountProbeURL(accounts.URL) || !_managementProbeHTTPStatus) {
            _managementProof[@"offline_accounts_phase"]=@"navigation_pending";
            [self scheduleManagementPoll:generation]; return;
        }
        if (_managementProbeHTTPStatus!=200) {
            [self finishManagementProbe:@"The stopped-server Accounts page did not return HTTP 200."]; return;
        }
        _managementProof[@"offline_accounts_http_status"]=@(_managementProbeHTTPStatus);
    }
    BOOL nativeStopped=ELCore().started() && !ELCore().ready() && ELPanelReady() && _managementAvailable;
    NSDictionary *arguments=@{@"step":@(_managementProbeStep),@"allowStart":@(nativeStopped),
                             @"accountNonce":_managementAccountNonce ?: @"",@"accountGeneration":@(generation)};
    NSString *script=_managementProbeStep==2
        ? ELAccountResponseValidationScript()
        : @"if(!window.ElichikaManagementReady||typeof window.ElichikaManagementProbe!=='function')return{waiting:true};"
        "const p=await window.ElichikaManagementProbe();if(p.error)return{error:true};"
        "const s=window.ElichikaManagementProof||{};const g=Number.isSafeInteger(p.server_generation)&&p.server_generation>0?p.server_generation:0;"
        "const r={javascript_ready:!!p.javascript_ready,state_fetch:!!p.state_fetch,controls_present:!!p.controls_present,native_binding:!!p.native_binding,server_ready:!!p.server_ready,server_state:p.server_state||'unknown',server_generation:g};"
        "if(step===0){const b=document.getElementById('server-stop');if(!b||b.disabled||!r.server_ready)return{waiting:true};b.click();r.requested='stop';}"
        "else if(step===1){if(r.server_ready||s.server_state!=='stopped'||!allowStart)return{waiting:true};r.requested='offline_accounts';}"
        "else if(step===3){if(r.server_ready||r.server_state!=='stopped'||!g||!allowStart)return{waiting:true};const b=document.getElementById('server-start');if(!b||b.disabled)return{waiting:true};b.click();r.requested='start';}"
        "return r;";
    if (@available(iOS 14.0,*)) {
        WKWebView *origin=_web;
        [origin callAsyncJavaScript:script arguments:arguments inFrame:nil inContentWorld:WKContentWorld.pageWorld completionHandler:^(id value,NSError *error){
            if (!self.managementProbeReply || self.managementProbeGeneration!=generation) return;
            if (self.web!=origin) { [self finishManagementProbe:@"The active management document changed during its API probe."]; return; }
            if (error || ![value isKindOfClass:NSDictionary.class] || [value[@"error"] boolValue]) { [self finishManagementProbe:ELProbeJavaScriptFailure(@"The actual management JavaScript/API probe failed.",error)]; return; }
            if (self.managementProbeStep==2 && [value[@"waiting"] boolValue]) {
                NSArray *phases=@[@"accounts_route",@"picker_pending",@"request_not_observed",@"observer_binding",@"response_pending",@"picker_render_pending"];
                if ([phases containsObject:value[@"reason"] ?: @""]) self.managementProof[@"offline_accounts_phase"]=value[@"reason"];
            }
            if (![value[@"waiting"] boolValue]) {
                if (self.managementProbeStep==2) {
                    if (![value[@"offline_accounts"] isEqual:@YES] || !ELCore().started() || ELCore().ready() || !ELPanelReady() || !self.managementAvailable) {
                        [self finishManagementProbe:@"The stopped-server Accounts page or native account directory was unavailable."]; return;
                    }
                    self.managementProof[@"offline_accounts"]=@YES;
                    self.managementProof[@"offline_accounts_phase"]=@"verified"; self.managementProbeStep=3;
                    [self probeRetainedAccounts]; return;
                }
                for (NSString *key in @[@"javascript_ready",@"state_fetch",@"controls_present",@"native_binding"]) {
                    if (![value[key] boolValue]) { [self finishManagementProbe:@"Management controls or native binding were unavailable."]; return; }
                    self.managementProof[key]=@YES;
                }
                if (self.managementProbeStep==0 && [value[@"requested"] isEqual:@"stop"]) self.managementProbeStep=1;
                else if (self.managementProbeStep==1 && [value[@"requested"] isEqual:@"offline_accounts"]) {
                    self.managementProof[@"go_stopped"]=@YES; self.managementProbeStep=2; self.selectedWebSection=1;
                    self.managementProbeHTTPStatus=0; self.managementProbeNavigation=[self loadPanelURL:ELAccountsURL()];
                    if (!self.managementProbeNavigation) [self finishManagementProbe:@"Could not open Accounts while the game server was stopped."];
                    else [self scheduleManagementPoll:generation];
                    return;
                }
                else if (self.managementProbeStep==3 && [value[@"requested"] isEqual:@"start"]) {
                    self.managementStoppedServerGeneration=[value[@"server_generation"] unsignedIntegerValue];
                    self.managementProof[@"stopped_server_generation"]=@(self.managementStoppedServerGeneration);
                    self.managementProbeStep=4;
                } else if (self.managementProbeStep==4) {
                    [self observeManagementRestart:value];
                }
            }
            [self scheduleManagementPoll:generation];
        }];
    } else [self finishManagementProbe:@"The test runtime lacks asynchronous WebKit evaluation."];
}
- (void)probeManagement:(void (^)(NSDictionary *))completion {
    if (_managementProbeReply || _storageProbeReply) { completion(@{@"ready":@NO,@"error":@"A management WebView probe is already running."}); return; }
    _managementProbeReply=[completion copy]; NSUInteger generation=++_managementProbeGeneration;
    _managementProbeStep=0; _managementProbeHTTPStatus=0; _managementAccountNonce=NSUUID.UUID.UUIDString; _retainedDocumentsChecked=NO; _retentionProbeRunning=NO;
    _managementStoppedServerGeneration=0; _managementRestartAccepted=NO;
    _managementInteractionDeadline=NSProcessInfo.processInfo.systemUptime+115;
    _managementProof=[@{@"schema":@1,@"ready":@NO,@"actual_management_webview":@(_web && [_web isDescendantOfView:self.view] && _web.navigationDelegate==self),
        @"page_loaded":@NO,@"javascript_ready":@NO,@"state_fetch":@NO,@"controls_present":@NO,@"native_binding":@NO,@"retained_panels":@NO,@"go_stopped":@NO,@"offline_accounts":@NO,@"server_restarted":@NO,@"error":@NO} mutableCopy];
    NSURLComponents *parts=[NSURLComponents componentsWithString:ELRuntimeStatus[@"admin_url"] ?: @""];
    parts.path=@"/ios/"; parts.fragment=nil; _selectedWebSection=0;
    _managementProbeNavigation=[self loadPanelURL:parts.URL];
    if (!_managementProbeNavigation) { [self finishManagementProbe:@"The actual management page URL was unavailable."]; return; }
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,115*NSEC_PER_SEC),dispatch_get_main_queue(),^{
        if (self.managementProbeReply && self.managementProbeGeneration==generation && !self.managementRestartAccepted)
            [self finishManagementProbe:@"Management interaction and restart acceptance exceeded the fixed deadline."];
    });
}
#endif
- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action decisionHandler:(void (^)(WKNavigationActionPolicy))decision {
    (void)web;
    NSURL *url=action.request.URL;
    if (ELIsPanelURL(url) || [url.absoluteString isEqual:@"about:blank"] || [url.scheme isEqual:@"blob"]) {
        if (@available(iOS 14.5,*)) { if (action.shouldPerformDownload) { decision(WKNavigationActionPolicyDownload); return; } }
        decision(WKNavigationActionPolicyAllow); return;
    }
    decision(WKNavigationActionPolicyCancel);
    if (action.navigationType==WKNavigationTypeLinkActivated && [url.scheme.lowercaseString isEqual:@"https"])
        [UIApplication.sharedApplication openURL:url options:@{} completionHandler:nil];
}
- (void)webView:(WKWebView *)web decidePolicyForNavigationResponse:(WKNavigationResponse *)response decisionHandler:(void (^)(WKNavigationResponsePolicy))decision {
#if ELICHIKA_SIMULATOR_PROBE
    if (web==_web && _storageProbeReply && response.forMainFrame && [response.response isKindOfClass:NSHTTPURLResponse.class])
        _storageProbeHTTPStatus=((NSHTTPURLResponse *)response.response).statusCode;
    if (web==_web && _managementProbeReply && response.forMainFrame && [response.response isKindOfClass:NSHTTPURLResponse.class] &&
        (_managementProbeStep!=2 || (web==_sectionWebViews[@1] && ELIsOfflineAccountProbeURL(response.response.URL))))
        _managementProbeHTTPStatus=((NSHTTPURLResponse *)response.response).statusCode;
#endif
    NSURL *url=response.response.URL;
    if (!ELIsPanelURL(url) && ![url.scheme isEqual:@"blob"]) { decision(WKNavigationResponsePolicyCancel); return; }
    BOOL attachment=NO;
    if ([response.response isKindOfClass:NSHTTPURLResponse.class]) {
        NSString *value=[(NSHTTPURLResponse *)response.response valueForHTTPHeaderField:@"Content-Disposition"];
        attachment=[[value lowercaseString] hasPrefix:@"attachment"];
    }
    if (@available(iOS 14.5,*)) {
        if (!response.canShowMIMEType || attachment) { decision(WKNavigationResponsePolicyDownload); return; }
    }
    decision(WKNavigationResponsePolicyAllow);
}
- (void)webView:(WKWebView *)web navigationAction:(WKNavigationAction *)action didBecomeDownload:(WKDownload *)download API_AVAILABLE(ios(14.5)) {
    (void)web; (void)action; download.delegate=self;
}
- (void)webView:(WKWebView *)web navigationResponse:(WKNavigationResponse *)response didBecomeDownload:(WKDownload *)download API_AVAILABLE(ios(14.5)) {
    (void)web; (void)response; download.delegate=self;
}
- (NSURL *)downloadTarget:(NSString *)suggested length:(long long)length {
    NSUInteger active=_pageDownloads.count;
    if (@available(iOS 14.5,*)) active+=_downloads.count;
    if (active>=8 || length>2LL*1024*1024*1024) return nil;
    NSString *name=suggested.lastPathComponent;
    if (!name.length || [name isEqual:@"."] || [name isEqual:@".."] || name.length>240 ||
        [name rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location!=NSNotFound) name=@"download.bin";
    NSString *root=[[ELConfiguration[@"documents_root"] stringByAppendingPathComponent:@"Elichika/exports"] stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
    if (![NSFileManager.defaultManager createDirectoryAtPath:root withIntermediateDirectories:YES attributes:nil error:NULL]) return nil;
    return [NSURL fileURLWithPath:[root stringByAppendingPathComponent:name]];
}
- (void)offerDownload:(NSURL *)file {
    if (!file) return;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        NSError *error=nil; ElichikaHostExportDocument(file.path,&error);
        if (error && !(error.code==2 && [error.domain isEqual:@"ElichikaDocument"])) dispatch_async(dispatch_get_main_queue(),^{
            UIAlertController *alert=[UIAlertController alertControllerWithTitle:ELButtonText(@"Save download",@"다운로드 저장",@"ダウンロードを保存",@"儲存下載的檔案") message:error.localizedDescription preferredStyle:UIAlertControllerStyleAlert];
            [alert addAction:[UIAlertAction actionWithTitle:ELButtonText(@"OK",@"확인",@"OK",@"確定") style:UIAlertActionStyleDefault handler:nil]];
            [ElichikaHostPresenter() presentViewController:alert animated:YES completion:nil];
        });
    });
}
- (void)download:(WKDownload *)download decideDestinationUsingResponse:(NSURLResponse *)response suggestedFilename:(NSString *)suggested completionHandler:(void (^)(NSURL *))completion API_AVAILABLE(ios(14.5)) {
    NSURL *target=[self downloadTarget:suggested length:response.expectedContentLength];
    if (target) [_downloads setObject:target forKey:download];
    completion(target);
}
- (void)downloadDidFinish:(WKDownload *)download API_AVAILABLE(ios(14.5)) {
    NSURL *file=[_downloads objectForKey:download]; [_downloads removeObjectForKey:download];
    [self offerDownload:file];
}
// The three steps of ELPageDownloadScript.
- (id)pageDownload:(NSString *)action request:(NSDictionary *)request web:(WKWebView *)web document:(NSString *)document error:(NSString **)error {
    if ([action isEqual:@"downloadStart"]) {
        for (NSString *key in _pageDownloads.allKeys) {
            ELPageDownload *old=_pageDownloads[key];
            if (old.web && (old.web!=web || [old.document isEqual:document])) continue;
            old.size=ULLONG_MAX; [old close]; [_pageDownloads removeObjectForKey:key];
        }
        NSString *name=[request[@"name"] isKindOfClass:NSString.class] ? request[@"name"] : nil;
        const long long size=[request[@"size"] isKindOfClass:NSNumber.class] ? [request[@"size"] longLongValue] : -1;
        NSURL *target=size<0 ? nil : [self downloadTarget:name length:size];
        if (target && [NSFileManager.defaultManager createFileAtPath:target.path contents:nil attributes:nil]) {
            ELPageDownload *download=[ELPageDownload new];
            download.file=target; download.handle=[NSFileHandle fileHandleForWritingToURL:target error:NULL];
            download.web=web; download.document=document; download.size=size;
            NSString *key=NSUUID.UUID.UUIDString;
            if (download.handle) { _pageDownloads[key]=download; return key; }
        }
    } else {
        NSString *key=[request[@"download"] isKindOfClass:NSString.class] ? request[@"download"] : @"";
        ELPageDownload *download=_pageDownloads[key];
        if (download.web==web && [download.document isEqual:document]) {
            if ([action isEqual:@"downloadData"]) {
                NSError *failure=nil;
                if ([download append:request[@"data"] error:&failure]) return @YES;
                if (failure) { *error=failure.localizedDescription; return nil; }
            } else {
                [_pageDownloads removeObjectForKey:key];
                NSURL *file=[download close];
                if (file) { [self offerDownload:file]; return @YES; }
            }
        }
    }
    *error=ELButtonText(@"The download could not be saved.",@"다운로드를 저장하지 못했습니다.",@"ダウンロードを保存できませんでした。",@"無法儲存下載的檔案。");
    return nil;
}
- (void)download:(WKDownload *)download didFailWithError:(NSError *)error resumeData:(NSData *)data API_AVAILABLE(ios(14.5)) {
    (void)error; (void)data; NSURL *file=[_downloads objectForKey:download]; [_downloads removeObjectForKey:download];
    if (file) [NSFileManager.defaultManager removeItemAtURL:file error:NULL];
}
- (WKWebView *)webView:(WKWebView *)web createWebViewWithConfiguration:(WKWebViewConfiguration *)configuration forNavigationAction:(WKNavigationAction *)action windowFeatures:(WKWindowFeatures *)features {
    (void)configuration; (void)features; NSURL *url=action.request.URL;
    if (ELIsPanelURL(url) || [url.scheme isEqual:@"blob"]) [web loadRequest:action.request];
    else if ([url.scheme.lowercaseString isEqual:@"https"]) [UIApplication.sharedApplication openURL:url options:@{} completionHandler:nil];
    return nil;
}
- (void)webView:(WKWebView *)web runJavaScriptAlertPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(void))completion {
    (void)web; if (!ELIsPanelURL(frame.request.URL)) { completion(); return; }
    UIAlertController *alert=[UIAlertController alertControllerWithTitle:@"Elichika" message:message preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:ELButtonText(@"OK",@"확인",@"OK") style:UIAlertActionStyleDefault handler:^(UIAlertAction *action){ (void)action; completion(); }]];
    [ElichikaHostPresenter() presentViewController:alert animated:YES completion:nil];
}
- (void)webView:(WKWebView *)web runJavaScriptConfirmPanelWithMessage:(NSString *)message initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(BOOL))completion {
    (void)web; if (!ELIsPanelURL(frame.request.URL)) { completion(NO); return; }
    UIAlertController *alert=[UIAlertController alertControllerWithTitle:@"Elichika" message:message preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Cancel",@"취소",@"キャンセル") style:UIAlertActionStyleCancel handler:^(UIAlertAction *action){ (void)action; completion(NO); }]];
    [alert addAction:[UIAlertAction actionWithTitle:ELButtonText(@"Continue",@"계속",@"続ける") style:UIAlertActionStyleDefault handler:^(UIAlertAction *action){ (void)action; completion(YES); }]];
    [ElichikaHostPresenter() presentViewController:alert animated:YES completion:nil];
}
- (void)webView:(WKWebView *)web runOpenPanelWithParameters:(WKOpenPanelParameters *)parameters initiatedByFrame:(WKFrameInfo *)frame completionHandler:(void (^)(NSArray<NSURL *> *))completion {
    (void)web;
    if (!frame.isMainFrame || !ELIsPanelURL(frame.request.URL)) { completion(nil); return; }
    if (@available(iOS 18.4,*)) {
        // The iOS delegate can run with an SDK that forward-declares this
        // parameters class. Read its optional properties from the runtime.
        id options=parameters;
        SEL multipleSelection=NSSelectorFromString(@"allowsMultipleSelection");
        SEL directorySelection=NSSelectorFromString(@"allowsDirectories");
        BOOL multiple=[options respondsToSelector:multipleSelection] &&
            ((BOOL(*)(id,SEL))[options methodForSelector:multipleSelection])(options,multipleSelection);
        BOOL folders=[options respondsToSelector:directorySelection] &&
            ((BOOL(*)(id,SEL))[options methodForSelector:directorySelection])(options,directorySelection);
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            NSError *error=nil; NSArray<NSString *> *paths=ElichikaHostImportDocuments(folders ? @[@"public.folder"] : @[@"public.item"],multiple,&error);
            NSMutableArray<NSURL *> *urls=[NSMutableArray new]; for (NSString *path in paths) [urls addObject:[NSURL fileURLWithPath:path]];
            dispatch_async(dispatch_get_main_queue(),^{ completion(error ? nil : urls); });
        });
    } else completion(nil);
}
- (void)reply:(NSString *)identifier inWebView:(WKWebView *)web document:(NSString *)document result:(id)result error:(NSString *)error {
    if (!web || ![_sectionWebViews.allValues containsObject:web]) return;
    NSDictionary *value=@{@"id":identifier,@"document":document,@"result":result ?: NSNull.null,@"error":error ?: @""};
    NSString *javascript=[NSString stringWithFormat:@"(()=>{const v=%@;if(window.__elichikaNativeDocument===v.document)window.dispatchEvent(new CustomEvent('elichika-native-result',{detail:v}));})();",ELJSON(value)];
    [web evaluateJavaScript:javascript completionHandler:nil];
}
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    (void)controller;
    if (!message.frameInfo.isMainFrame || !ELIsPanelURL(message.frameInfo.request.URL) || ![message.body isKindOfClass:NSDictionary.class]) return;
    WKWebView *source=message.webView;
    if (!source || ![_sectionWebViews.allValues containsObject:source]) return;
    NSDictionary *request=message.body;
    NSString *identifier=request[@"id"],*action=request[@"action"],*document=request[@"document"];
    if (![identifier isKindOfClass:NSString.class] || identifier.length>64 || ![action isKindOfClass:NSString.class] ||
        ![document isKindOfClass:NSString.class] || !document.length || document.length>128) return;
#if ELICHIKA_SIMULATOR_PROBE
    if ([action isEqual:@"__probe_accounts_status"]) {
        BOOL current=_managementProbeReply && _managementProbeStep==2 && source==_web && source==_sectionWebViews[@1] &&
            ELIsOfflineAccountProbeURL(message.frameInfo.request.URL) && ELIsOfflineAccountProbeURL(source.URL) &&
            [request[@"nonce"] isEqual:_managementAccountNonce] && [request[@"generation"] isEqual:@(_managementProbeGeneration)];
        if (!current) { [self reply:identifier inWebView:source document:document result:nil error:@"Stale Accounts probe."]; return; }
        [self reply:identifier inWebView:source document:document result:@{@"nonce":_managementAccountNonce,
            @"generation":@(_managementProbeGeneration),@"real_backend_ready":@(ELCore().ready())} error:nil]; return;
    }
    if ([action isEqual:@"__probe_deferred_status"]) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC/5),dispatch_get_main_queue(),^{
            [self reply:identifier inWebView:source document:document result:@{@"returned_to_origin":@YES,@"other_tab_active":@(self.web!=source)} error:nil];
        }); return;
    }
#endif
    if ([action isEqual:@"status"]) {
        [self reply:identifier inWebView:source document:document result:[NSJSONSerialization JSONObjectWithData:[ElichikaHostDiagnosticsJSON() dataUsingEncoding:NSUTF8StringEncoding] options:0 error:NULL] error:nil]; return;
    }
    if ([@[@"downloadStart",@"downloadData",@"downloadEnd"] containsObject:action]) {
        NSString *failure=nil;
        id result=[self pageDownload:action request:request web:source document:document error:&failure];
        [self reply:identifier inWebView:source document:document result:result error:failure]; return;
    }
    if ([action isEqual:@"originalMV"]) {
        if (source!=_sectionWebViews[@3] || !ELIsOriginalMVEditorURL(message.frameInfo.request.URL) ||
            !ELIsOriginalMVEditorURL(source.URL) || ![_originalMVDocument isEqual:document]) {
            [self reply:identifier inWebView:source document:document result:nil error:@"The original MV bridge is available only in Elichika's local editor."];
            return;
        }
        NSDictionary *control=request[@"request"];
        if (![control isKindOfClass:NSDictionary.class]) {
            [self reply:identifier inWebView:source document:document result:nil error:@"Invalid original MV request."];
            return;
        }
        const BOOL viewportRequest=[control[@"command"] isEqual:@"viewport"];
        const BOOL opening=[control[@"command"] isEqual:@"open"];
        NSDictionary *nativeRequest=viewportRequest ? @{@"version":control[@"version"] ?: @0,@"command":@"status"} : control;
        UIWindow *game=ELFindGameWindow();
        BOOL editorVisible=ELCore().started() && !ELPanelWindow.hidden && _web==source &&
            _selectedDestination==(NSInteger)elichika::Destination::mv &&
            UIApplication.sharedApplication.applicationState==UIApplicationStateActive;
        BOOL mayCompose=editorVisible && _originalMVViewport.supported(ELCapturedController,game,ELPanelWindow,source) &&
            ![SIFASMVExportStatus()[@"busy"] boolValue];
        NSDictionary *server=[ELRuntimeStatus[@"server"] isKindOfClass:NSDictionary.class] ? ELRuntimeStatus[@"server"] : nil;
        BOOL canOpen=mayCompose && [server[@"ready"] boolValue];
        if (opening && !canOpen) {
            [self restoreOriginalMVViewport];
            [self reply:identifier inWebView:source document:document result:nil error:@"The original Unity viewport or local game server is unavailable."];
            return;
        }
        if (editorVisible) SIFASMVBindingsEditorSetVisibility(SIFASMVEditorVisible);

        NSString *controlError=nil;
        NSDictionary *result=SIFASMVBindingsEditorRequest(nativeRequest,&controlError);
        NSString *session=[result[@"session"] isKindOfClass:NSString.class] ? result[@"session"] : nil;
        BOOL ready=mayCompose && session && [result[@"phase"] isEqual:@"ready"];
        if (_originalMVViewport.session() && (!ready || !_originalMVViewport.attached() ||
            ![_originalMVViewport.session() isEqual:session])) [self restoreOriginalMVViewport];
        if (viewportRequest) {
            id viewport=control[@"viewport"];
            id visibility=[viewport isKindOfClass:NSDictionary.class] ? viewport[@"visible"] : nil;
            const BOOL releasing=[visibility isKindOfClass:NSNumber.class] && [visibility isEqual:@NO];
            if (![session isEqual:control[@"session"]]) {
                [self reply:identifier inWebView:source document:document result:nil error:@"The original MV scene changed. Reconnect the preview."];
                return;
            }
            if ((!ready && !releasing) ||
                !_originalMVViewport.update(ELCapturedController,game,ELPanelWindow,source,session,viewport)) {
                [self restoreOriginalMVViewport];
                [self reply:identifier inWebView:source document:document result:nil error:@"The original Unity viewport is unavailable."];
                return;
            }
        }
        if (result) {
            NSMutableDictionary *extended=[result mutableCopy];
            extended[@"viewportComposited"]=@(mayCompose && [result[@"available"] boolValue]);
            // Prefer Unity only when this build can actually open the editor.
            // MV Studio preserves the user's explicit Web preview choice.
            if (mayCompose && canOpen && [result[@"available"] boolValue] &&
                [result[@"actions"] containsObject:@"open"]) extended[@"preferredRenderer"]=@"original";
            extended[@"viewportAttached"]=@(_originalMVViewport.attached());
            if (ready) extended[@"actions"]=[result[@"actions"] arrayByAddingObject:@"viewport"];
            if (!mayCompose && !session) extended[@"available"]=@NO;
            if (!canOpen) {
                NSMutableArray *actions=[extended[@"actions"] mutableCopy];
                [actions removeObject:@"open"];
                extended[@"actions"]=actions;
            }
            result=extended;
        }
        [self reply:identifier inWebView:source document:document result:result error:controlError];
        return;
    }
    if ([action isEqual:@"setEditorSection"] && source==_sectionWebViews[@3]) {
        id section=request[@"section"];
        const auto destination=[section isKindOfClass:NSString.class]
            ? elichika::editorDestination([section UTF8String]) : elichika::Destination::count;
        if (destination==elichika::Destination::count) {
            [self reply:identifier inWebView:source document:document result:nil error:@"Invalid editor section."];
            return;
        }
        if (source==_web && _selectedDestination!=(NSInteger)destination) [self selectDestination:(NSInteger)destination];
        [self reply:identifier inWebView:source document:document result:@YES error:nil]; return;
    }
    BOOL managementPage=source==_sectionWebViews[@0] &&
        [[NSURLComponents componentsWithURL:message.frameInfo.request.URL resolvingAgainstBaseURL:NO].path isEqual:@"/ios/"];
    if ([action isEqual:@"setUILanguage"] && (managementPage || source==_sectionWebViews[@3])) {
        id language=request[@"language"];
        if (!ELAppUILanguageAllowed(language)) {
            [self reply:identifier inWebView:source document:document result:nil error:@"Invalid UI language."];
            return;
        }
        BOOL changed=![ELAppUILanguage() isEqual:language];
        NSString *previousAccounts=ELAccountsURL().absoluteString;
        [NSUserDefaults.standardUserDefaults setObject:language forKey:ELAppUILanguageKey];
        if (changed) {
            [self refresh];
            [self applyLanguageToWebView:_sectionWebViews[@0]];
            // A language-only change must not reopen the root on the next visit.
            // Server changes still invalidate the retained document as usual.
            if ([_sectionTargets[@1] isEqual:previousAccounts] && ELAccountsURL().absoluteString) {
                _sectionTargets[@1]=ELAccountsURL().absoluteString;
                _pendingAccountLanguage=language;
                [self applyLanguageToWebView:_sectionWebViews[@1]];
            }
            [self applyLanguageToWebView:_sectionWebViews[@2]];
            [self applyLanguageToWebView:_sectionWebViews[@3]];
            ELRefreshMenu();
        }
        [self reply:identifier inWebView:source document:document result:@{@"language":language} error:nil]; return;
    }
    if ([action isEqual:@"appUISize"] && managementPage) {
        const auto *size=&ELStoredAppUISize();
        id value=request[@"size"];
        if (value) {
            size=[value isKindOfClass:NSString.class] ? elichika::appUISize([value UTF8String]) : nullptr;
            if (!size) {
                [self reply:identifier inWebView:source document:document result:nil error:@"Invalid UI size."];
                return;
            }
            [NSUserDefaults.standardUserDefaults setObject:[NSString stringWithUTF8String:size->name] forKey:ELAppUISizeKey];
            _panelViewport.scale=size->scale;
            [self.view setNeedsLayout];
        }
        [self reply:identifier inWebView:source document:document
            result:@{@"size":[NSString stringWithUTF8String:size->name]} error:nil]; return;
    }
    if ([action isEqual:@"chooseAssetDirectory"]) {
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            NSError *error=nil; NSDictionary *result=ELChooseAssetDirectory(&error);
            dispatch_async(dispatch_get_main_queue(),^{
                if (error.code==2 && [error.domain isEqual:@"ElichikaDocument"]) [self reply:identifier inWebView:source document:document result:@{@"cancelled":@YES} error:nil];
                else [self reply:identifier inWebView:source document:document result:result error:error.localizedDescription];
            });
        }); return;
    }
    if ([action isEqual:@"restoreDefaultAssetDirectory"]) {
        NSError *error=nil; NSDictionary *result=ELRestoreAssetDirectory(&error);
        [self reply:identifier inWebView:source document:document result:result error:error.localizedDescription]; return;
    }
    if ([action isEqual:@"import"]) {
        NSArray *types=[request[@"types"] isKindOfClass:NSArray.class] ? request[@"types"] : @[@"public.data"];
        BOOL multiple=[request[@"multiple"] boolValue];
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            NSError *error=nil; NSArray *paths=ElichikaHostImportDocuments(types,multiple,&error);
            id result=multiple ? paths : paths.firstObject;
            dispatch_async(dispatch_get_main_queue(),^{
                if (error.code==2 && [error.domain isEqual:@"ElichikaDocument"]) [self reply:identifier inWebView:source document:document result:@{@"cancelled":@YES} error:nil];
                else [self reply:identifier inWebView:source document:document result:result error:error.localizedDescription];
            });
        }); return;
    }
    if ([action isEqual:@"export"] && [request[@"path"] isKindOfClass:NSString.class]) {
        NSString *path=request[@"path"];
        dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
            NSError *error=nil; BOOL done=ElichikaHostExportDocument(path,&error);
            dispatch_async(dispatch_get_main_queue(),^{
                if (error.code==2 && [error.domain isEqual:@"ElichikaDocument"]) [self reply:identifier inWebView:source document:document result:@{@"cancelled":@YES} error:nil];
                else [self reply:identifier inWebView:source document:document result:@(done) error:error.localizedDescription];
            });
        }); return;
    }
    [self reply:identifier inWebView:source document:document result:nil error:@"Unknown native action."];
}
@end

void ElichikaHostShowManagement(void) {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(),^{ ElichikaHostShowManagement(); }); return; }
    if ([SIFASMVExportStatus()[@"busy"] boolValue]) {
        ElichikaHostShowGame();
        ElichikaPresentMVExportMenu(ElichikaHostPresenter());
        return;
    }
    ELGameWindow=ELFindGameWindow();
    UIWindowScene *scene=ELGameWindow.windowScene;
    if (!ELPanelWindow) {
        ELPanelWindow=scene ? [[UIWindow alloc] initWithWindowScene:scene] :
            [[UIWindow alloc] initWithFrame:ELGameWindow ? ELGameWindow.frame : UIScreen.mainScreen.bounds];
        ELPanelWindow.windowLevel=UIWindowLevelAlert+1;
        ELPanel=[ELPanelController new];
        ELPanelWindow.rootViewController=[[UINavigationController alloc] initWithRootViewController:ELPanel];
    }
    // Management may have opened before Unity's primary window was ready.
    // Attach the retained editor to the same real display on subsequent visits.
    if (scene && ELPanelWindow.windowScene!=scene) {
        [ELPanel restoreOriginalMVViewport];
        ELPanelWindow.windowScene=scene;
    }
    if (ELGameWindow && !ELPanelWindow.windowScene &&
        (ELPanelWindow.screen!=ELGameWindow.screen || !CGRectEqualToRect(ELPanelWindow.frame,ELGameWindow.frame))) {
        [ELPanel restoreOriginalMVViewport];
        ELPanelWindow.screen=ELGameWindow.screen;
        ELPanelWindow.frame=ELGameWindow.frame;
    }
    [ELPanel refresh]; [ELPanelWindow makeKeyAndVisible];
    [SIFASMVDeviceCheckMenuProvider() updateFormation:0 missing:0];
}
static void ELRefreshMenu(void) {
    ELInstallClientMenuBridge();
    UIWindow *window=ELFindGameWindow(); if (!window) return;
    ELGameWindow=window;
    static NSMapTable<UIWindow *,UILongPressGestureRecognizer *> *windowGestures;
    if (!windowGestures) windowGestures=[NSMapTable weakToWeakObjectsMapTable];
    ELMenuRestoreHold=[windowGestures objectForKey:window];
    if (!ELMenuRestoreHold) {
        UILongPressGestureRecognizer *restore=[[UILongPressGestureRecognizer alloc] initWithTarget:ELMenuTarget() action:@selector(restore:)];
        restore.minimumPressDuration=ELConfiguredCornerHold().durationSeconds();
        restore.numberOfTouchesRequired=1; restore.allowableMovement=12;
        restore.cancelsTouchesInView=NO; restore.delaysTouchesBegan=NO; restore.delaysTouchesEnded=NO;
        restore.delegate=ELMenuTarget(); [window addGestureRecognizer:restore];
        [windowGestures setObject:restore forKey:window]; ELMenuRestoreHold=restore;
    }
    if (!ELMenuButton) {
        ELMenuButton=[UIButton buttonWithType:UIButtonTypeSystem];
        [ELMenuButton setTitle:@"Elichika" forState:UIControlStateNormal];
        ELMenuButton.accessibilityLabel=ELButtonText(@"Server and game settings",@"서버·게임 설정",@"サーバー・ゲーム設定");
        ELMenuButton.backgroundColor=[UIColor.systemBackgroundColor colorWithAlphaComponent:0.88];
        ELMenuButton.layer.cornerRadius=9;
        [ELMenuButton addTarget:ELMenuTarget() action:@selector(show) forControlEvents:UIControlEventTouchUpInside];
    }
    if (ELMenuButton.superview!=window) [window addSubview:ELMenuButton];
    ELMenuButton.hidden=!ELButtonPolicy().visible();
    ELMenuButton.frame=CGRectMake(MAX(8,window.bounds.size.width-window.safeAreaInsets.right-90),window.safeAreaInsets.top+8,82,34);
    [window bringSubviewToFront:ELMenuButton];
}

@interface ELMenuAction : NSObject <UIGestureRecognizerDelegate>
- (void)show;
- (void)restore:(UILongPressGestureRecognizer *)gesture;
@end
@implementation ELMenuAction
- (void)show { ElichikaHostShowManagement(); }
- (void)restore:(UILongPressGestureRecognizer *)gesture { if (gesture.state==UIGestureRecognizerStateBegan) ElichikaHostShowManagement(); }
- (BOOL)gestureRecognizer:(UIGestureRecognizer *)gesture shouldReceiveTouch:(UITouch *)touch {
    UIView *view=gesture.view;
    if (!view || view.window.rootViewController.presentedViewController) return NO;
    CGPoint point=[touch locationInView:view]; CGRect bounds=view.bounds; UIEdgeInsets safe=view.safeAreaInsets;
    const auto hold=ELConfiguredCornerHold();
    if (!hold.admits({bounds.origin.x,bounds.origin.y,bounds.size.width,bounds.size.height},
                     {safe.top,safe.right},{point.x,point.y})) return NO;
    // Bind the duration when the first accepted touch begins.
    ((UILongPressGestureRecognizer *)gesture).minimumPressDuration=hold.durationSeconds();
    return YES;
}
- (BOOL)gestureRecognizer:(UIGestureRecognizer *)gesture shouldRecognizeSimultaneouslyWithGestureRecognizer:(UIGestureRecognizer *)other {
    (void)gesture; (void)other; return YES;
}
@end
static id ELMenuTarget(void) { static ELMenuAction *value; static dispatch_once_t once; dispatch_once(&once,^{ value=[ELMenuAction new]; }); return value; }

static BOOL ELReadCandidateMode(NSString *resources,NSString **error) {
    NSDictionary *info=NSBundle.mainBundle.infoDictionary;
    NSString *channel=@"EXPERIMENTAL_ARCHIVE_PENDING";
    NSString *pin=@"594a87c306f0d6ccb12b9cbcd2c505045cb17f6bb8cdcc063f956580aae289a9";
    NSString *path=[resources stringByAppendingPathComponent:@"experimental-capability.json"];
    id declaredChannel=info[@"ElichikaUnifiedCandidateChannel"];
    BOOL present=[NSFileManager.defaultManager fileExistsAtPath:path] ||
        ([declaredChannel isKindOfClass:NSString.class] && [declaredChannel hasPrefix:@"EXPERIMENTAL"]) ||
        [info[@"ElichikaArchivePublicationStatus"] isEqual:@"INCOMPLETE"] ||
        [info[@"ElichikaArchiveConfigSHA256"] isEqual:pin];
    if (!present) { ELExperimentalArchivePending=NO; return YES; }
    BOOL infoMatches=[info[@"ElichikaUnifiedCandidateChannel"] isEqual:channel] &&
        [info[@"ElichikaArchivePublicationStatus"] isEqual:@"INCOMPLETE"] &&
        [info[@"ElichikaArchiveConfigSHA256"] isEqual:pin] &&
        [info[@"ElichikaUnifiedCandidateStatus"] isEqual:@"ARCHIVE_PENDING_UNTESTED_DEVICE_REQUIRES_USER_SIGNING"];
    NSData *raw=[NSData dataWithContentsOfFile:path options:0 error:NULL];
    id capability=raw.length && raw.length<=32768 ? [NSJSONSerialization JSONObjectWithData:raw options:0 error:NULL] : nil;
    NSDictionary *pending=@{@"schema":@1,@"status":@"INCOMPLETE",@"requested_total":@42830,
        @"catalog_url":NSNull.null,@"catalog_sha256":NSNull.null,
        @"target_manifest_sha256":@"e53683769dc0a382783efe0403105905d3ef461ce89664f0906c728a6cc3982c"};
    NSDictionary *runtime=@{@"target":@"device",@"python_abi":@"3.13",@"experimental_device":@YES,
        @"simulator_probe_only":@NO,@"core_only":@NO,@"toolset_complete":@YES,@"archive_publication_guard_passed":@NO};
    BOOL capabilityMatches=[capability isKindOfClass:NSDictionary.class] && [capability[@"schema"] isEqual:@1] &&
        [capability[@"channel"] isEqual:channel] && [capability[@"archive_state"] isEqual:pending] &&
        [capability[@"archive_config"] isEqual:@{@"bytes":@217,@"sha256":pin}] &&
        [capability[@"new_archive_publication_ready"] isEqual:@NO] &&
        [capability[@"existing_user_packs_supported"] isEqual:@YES] && [capability[@"runtime"] isEqual:runtime];
    NSData *archive=[NSData dataWithContentsOfFile:[resources stringByAppendingPathComponent:@"python-app/archive-hosted-catalog.json"] options:0 error:NULL];
    BOOL sourceMatches=NO;
    if (archive.length==217) {
        unsigned char digest[CC_SHA256_DIGEST_LENGTH]; CC_SHA256(archive.bytes,(CC_LONG)archive.length,digest);
        NSMutableString *actual=[NSMutableString new]; for (unsigned char byte:digest) [actual appendFormat:@"%02x",byte];
        id state=[NSJSONSerialization JSONObjectWithData:archive options:0 error:NULL];
        sourceMatches=[actual isEqual:pin] && [state isEqual:pending];
    }
    const auto mode=elichika::candidateMode(present,infoMatches,capabilityMatches,sourceMatches);
    if (mode!=elichika::CandidateMode::ExperimentalArchivePending) {
        *error=@"The experimental Archive marker does not match this signed app's runtime and source configuration."; return NO;
    }
#if ELICHIKA_SIMULATOR_PROBE
    *error=@"An experimental device marker cannot enable the Simulator probe."; return NO;
#else
    ELExperimentalArchivePending=YES; return YES;
#endif
}

static BOOL ELPrepareConfiguration(NSString **error) {
    NSFileManager *manager=NSFileManager.defaultManager;
    NSURL *support=[manager URLsForDirectory:NSApplicationSupportDirectory inDomains:NSUserDomainMask].firstObject;
    NSURL *documents=[manager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    NSString *root=[[support.path stringByAppendingPathComponent:@"Elichika"] stringByAppendingPathComponent:@"data"];
    NSString *documentsRoot=documents.path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSString *library=[documentsRoot stringByAppendingPathComponent:@"Elichika"];
    ELStorageError=NO;
    NSData *savedBookmark=[NSUserDefaults.standardUserDefaults dataForKey:ELAssetBookmarkKey];
    NSData *bookmark=nil; NSString *bookmarkMode=@"app_storage";
    __attribute__((objc_precise_lifetime)) ELAssetScopeLease *lease=nil;
    NSData *renewedBookmark=nil;
    if (savedBookmark) {
        BOOL stale=NO; NSError *bookmarkError=nil;
        bookmark=ELReadAssetBookmark(savedBookmark,&bookmarkMode,&bookmarkError);
        NSURL *url=bookmark ? [NSURL URLByResolvingBookmarkData:bookmark options:ELAssetBookmarkResolutionOptions(bookmarkMode)
            relativeToURL:nil bookmarkDataIsStale:&stale error:&bookmarkError] : nil;
        if (!url.isFileURL) {
            ELStorageError=YES; *error=ELAssetFolderError(ELButtonText(@"The saved asset folder could not be reopened. Select it again or use the default folder.",
                @"저장된 에셋 폴더를 다시 열지 못했습니다. 같은 폴더를 다시 선택하거나 기본 폴더를 사용하세요.",
                @"保存したアセットフォルダーを再び開けませんでした。同じフォルダーを再選択するか、アプリの既定フォルダを使用してください。"),
                [NSUserDefaults.standardUserDefaults stringForKey:ELAssetPathKey],bookmarkError).localizedDescription; return NO;
        }
        // Access must precede even metadata reads on a picker/bookmark URL.
        lease=[[ELAssetScopeLease alloc] initWithURL:url];
        NSNumber *directory=nil;
        if (![url getResourceValue:&directory forKey:NSURLIsDirectoryKey error:&bookmarkError] || !directory.boolValue ||
            !([manager isReadableFileAtPath:url.path] && [manager isWritableFileAtPath:url.path])) {
            ELStorageError=YES; *error=ELAssetFolderError(ELButtonText(@"Access to the saved asset folder is unavailable. Select it again.",
                @"저장된 에셋 폴더에 접근할 수 없습니다. 같은 폴더를 다시 선택하세요.",
                @"保存したアセットフォルダーにアクセスできません。同じフォルダーを再選択してください。"),url.path,bookmarkError).localizedDescription; return NO;
        }
        library=url.path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
        if (stale) {
            NSData *raw=ELCreateAssetBookmark(url,&bookmarkMode,&bookmarkError);
            renewedBookmark=raw ? ELStoreAssetBookmark(raw,bookmarkMode,&bookmarkError) : nil;
            if (!renewedBookmark) {
                ELStorageError=YES; *error=ELAssetFolderError(ELButtonText(@"Could not renew saved access to the asset folder.",
                    @"에셋 폴더의 저장된 접근 권한을 갱신하지 못했습니다.",@"アセットフォルダーへの保存済みアクセスを更新できませんでした。"),url.path,bookmarkError).localizedDescription; return NO;
            }
        }
    }
    NSString *packs=[library stringByAppendingPathComponent:@"packs"];
    NSString *imports=[library stringByAppendingPathComponent:@"imports"];
    NSString *resources=[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"ElichikaResources"];
    if (!ELReadCandidateMode(resources,error)) return NO;
    NSError *storageFailure=nil;
    if (![manager createDirectoryAtPath:root withIntermediateDirectories:YES attributes:@{NSFileProtectionKey:NSFileProtectionCompleteUntilFirstUserAuthentication} error:&storageFailure]) {
        *error=ELAssetFolderError(@"Could not prepare app-private server storage.",root,storageFailure).localizedDescription; return NO;
    }
    if (!ELPrepareAssetFolders(library,&storageFailure)) {
        ELStorageError=YES; *error=storageFailure.localizedDescription; return NO;
    }
    uint8_t random[32]; if (SecRandomCopyBytes(kSecRandomDefault,sizeof random,random)!=errSecSuccess) {
        *error=@"Could not create the local server session."; return NO;
    }
    NSMutableString *token=[NSMutableString new],*readyToken=[NSMutableString new];
    for (NSUInteger i=0;i<16;++i) [token appendFormat:@"%02x",random[i]];
    for (NSUInteger i=16;i<32;++i) [readyToken appendFormat:@"%02x",random[i]];
    NSString *language=SIFASMVDeviceLanguage();
#if defined(SIFAS_MV_JP)
    language=[language hasPrefix:@"ko"] ? @"ko" : ([language hasPrefix:@"en"] ? @"en" : @"ja");
#else
    language=[language hasPrefix:@"ja"] ? @"ja" : ([language hasPrefix:@"ko"] ? @"ko" : @"en");
#endif
    NSString *listen=@"127.0.0.1:8080",*languagePreference=@"auto";
    NSString *settingsPath=[root stringByAppendingPathComponent:@"ios-app-settings.json"];
    if ([manager fileExistsAtPath:settingsPath]) {
        NSData *data=[NSData dataWithContentsOfFile:settingsPath options:0 error:NULL];
        NSDictionary *settings=data.length && data.length<=65536 ? [NSJSONSerialization JSONObjectWithData:data options:0 error:NULL] : nil;
        if (![settings isKindOfClass:NSDictionary.class] || settings.count!=3 || ![settings[@"schema"] isEqual:@1] ||
            ![settings[@"language"] isKindOfClass:NSString.class] || ![settings[@"listen_address"] isKindOfClass:NSString.class] ||
            !elichika::nativeLanguageAllowed(std::string_view([settings[@"language"] UTF8String],[settings[@"language"] lengthOfBytesUsingEncoding:NSUTF8StringEncoding])) ||
            !elichika::nativeListenAllowed(std::string_view([settings[@"listen_address"] UTF8String],[settings[@"listen_address"] lengthOfBytesUsingEncoding:NSUTF8StringEncoding]))) {
            *error=@"The saved app language/listen settings are invalid."; return NO;
        }
        languagePreference=settings[@"language"]; listen=settings[@"listen_address"];
        if (![languagePreference isEqual:@"auto"]) language=languagePreference;
    }
    NSMutableDictionary *configuration=[@{
        @"python_home":[resources stringByAppendingPathComponent:@"python"],
        @"python_app_root":[resources stringByAppendingPathComponent:@"python-app"],
        @"payload_root":[resources stringByAppendingPathComponent:@"python-app"],
        @"seed_root":[resources stringByAppendingPathComponent:@"payload"],
        @"tool_data_root":[resources stringByAppendingPathComponent:@"tool-data"],
        @"data_root":root,@"documents_root":documentsRoot,
        @"library_root":library,@"external_asset_directory":@(bookmark!=nil),
        @"bookmark_mode":bookmarkMode,@"access_lifetime":bookmark ? ELAssetBookmarkLifetime(bookmarkMode) : @"app_storage",
        @"persistence_warning":ELAssetBookmarkWarning(bookmarkMode),
        @"packs_root":packs,@"imports_root":imports,
        @"listen_address":listen,@"token":token,@"ready_token":readyToken,@"language":language,@"language_preference":languagePreference,
        @"region":ELClientRegion ?: @"gl",
        @"app_version":NSBundle.mainBundle.infoDictionary[@"ElichikaUnifiedBuildVersion"]
            ?: NSBundle.mainBundle.infoDictionary[@"CFBundleShortVersionString"] ?: @"",
        @"core_only":@NO
    } mutableCopy];
    if (ELExperimentalArchivePending) configuration[@"experimental_device"]=@YES;
#if ELICHIKA_SIMULATOR_PROBE
    configuration[@"simulator_probe_only"]=@YES;
    if ([NSProcessInfo.processInfo.arguments containsObject:@"--elichika-core-probe"]) configuration[@"core_only"]=@YES;
#endif
    if (bookmark) {
        if (renewedBookmark) [NSUserDefaults.standardUserDefaults setObject:renewedBookmark forKey:ELAssetBookmarkKey];
        [NSUserDefaults.standardUserDefaults setObject:library forKey:ELAssetPathKey];
        [lease keepUntilExit]; ELActiveLibraryURL=lease.url;
    }
    ELConfiguration=[configuration copy]; return YES;
}
static void ELReceiveStatus(NSDictionary *status, uint64_t generation) {
    if (generation!=ELCore().generation()) return;
    ELRuntimeStatus=status;
    NSString *error=ELMessage(status[@"error"]);
    BOOL ready=[status[@"ready"] boolValue];
    NSDictionary *server=[status[@"server"] isKindOfClass:NSDictionary.class] ? status[@"server"] : nil;
    ready=ready && server && [server[@"ready"] boolValue];
    if (ready && ![ELConfiguration[@"core_only"] boolValue])
        ready=![status[@"core_only"] boolValue] && ELIsPanelURL([NSURL URLWithString:status[@"admin_url"] ?: @""])
            && ELIsPanelURL([NSURL URLWithString:status[@"tools_url"] ?: @""]);
    if (error.length && !ELCore().started()) { ELCore().fail(error.UTF8String); ELProgress=error; ElichikaHostShowManagement(); }
    else if (error.length) { ELProgress=error; ELCore().report(generation,ready,""); }
    else ELCore().report(generation,ready,"");
    [ELPanel refresh]; ELMaybeStartGame();
}
static void ELPoll(void) {
    ELRefreshMenu();
    if (!ELBootstrapStarted || ELPollPending || !ELCore().foreground()) return;
    ELPollPending=YES; uint64_t generation=ELCore().generation();
    ElichikaPythonCall(@"status",^(NSDictionary *status) { ELPollPending=NO; ELReceiveStatus(status,generation); });
}
static void ELBeginBackend(void) {
    if (!ELProfileSupported || !ELRoutingPrepared || !ELGateInstalled) return;
    if (!ELConfiguration) {
        NSString *error=nil;
        if (!ELPrepareConfiguration(&error)) { ELCore().fail(error.UTF8String); ELHookError=error; [ELPanel refresh]; return; }
    }
    ELBootstrapStarted=YES; uint64_t generation=ELCore().begin(); ELHookError=nil;
    ELProgress=ELButtonText(@"Preparing your local server and tools…",@"로컬 서버와 도구 준비 중…",@"ローカルサーバーとツールを準備中…",@"正在準備本機伺服器與工具…");
    ElichikaPythonStart(ELConfiguration,^(NSDictionary *status) { ELReceiveStatus(status,generation); });
    if (!ELPollTimer) ELPollTimer=[NSTimer scheduledTimerWithTimeInterval:0.5 repeats:YES block:^(NSTimer *timer) { (void)timer; ELPoll(); }];
    [ELPanel refresh];
}
static void ELMaybeStartGame(void) {
    if (!ELProfileSupported || !ELRoutingPrepared || !ELOriginalStart || !ELCore().takeStart()) return;
    ELHidePanel();
    ((void (*)(id,SEL,id))ELOriginalStart)(ELCapturedController,ELStartSelector,ELCapturedApplication);
    ELRefreshMenu();
}
void ElichikaHostReportEvent(NSString *json) {
    NSData *data=[json dataUsingEncoding:NSUTF8StringEncoding]; if (!data || data.length>65536) return;
    id event=[NSJSONSerialization JSONObjectWithData:data options:0 error:NULL];
    if (![event isKindOfClass:NSDictionary.class]) return;
    dispatch_async(dispatch_get_main_queue(),^{
        NSString *phase=[event[@"phase"] isKindOfClass:NSString.class] ? event[@"phase"] : @"Preparing";
        if ([event[@"completed"] isKindOfClass:NSNumber.class] && [event[@"total"] isKindOfClass:NSNumber.class])
            ELProgress=[NSString stringWithFormat:ELButtonText(@"Preparing local data: %@ of %@",@"로컬 데이터 준비 중 · %@ / %@",@"ローカルデータを準備中 · %@ / %@",@"正在準備本機資料 · %@ / %@"),event[@"completed"],event[@"total"]];
        else ELProgress=[ELAppUILanguage() isEqual:@"en"] && ELMVLanguageIndex()!=3
            ? [phase stringByReplacingOccurrencesOfString:@"_" withString:@" "]
            : ELButtonText(@"Preparing…",@"로컬 서버와 도구 준비 중…",@"ローカルサーバーとツールを準備中…",@"正在準備本機伺服器與工具…");
        [ELPanel refresh];
    });
}

static void ELHoldUnityStart(id controller, SEL selector, id application) {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(),^{ ELHoldUnityStart(controller,selector,application); }); return; }
    if (!ELCore().capture((uintptr_t)(__bridge void *)controller)) { ElichikaHostShowManagement(); return; }
    if (ELCapturedController && (ELCapturedApplication!=application || ELStartSelector!=selector)) {
        ELCore().fail("The captured game startup arguments changed."); ElichikaHostShowManagement(); return;
    }
    if (!ELCapturedController) { ELCapturedController=controller; ELCapturedApplication=application; ELStartSelector=selector; }
    if (!ELProfileSupported || !ELRoutingPrepared) { ELCore().fail((ELHookError ?: @"This SIFAS executable is unsupported.").UTF8String); ElichikaHostShowManagement(); return; }
    if (!ELBootstrapStarted) ELBeginBackend();
    if (!ELCore().started()) ElichikaHostShowManagement();
    ELMaybeStartGame();
}
static BOOL ELMethodSignature(Method method) {
    if (!method || method_getNumberOfArguments(method)!=3) return NO;
    const char *expected[]={"v","@",":","@"};
    for (unsigned i=0;i<4;++i) {
        char *actual=i ? method_copyArgumentType(method,i-1) : method_copyReturnType(method);
        BOOL equal=actual && !strcmp(actual,expected[i]); free(actual); if (!equal) return NO;
    }
    return YES;
}
static BOOL ELAuditProfile(Method method) {
#if ELICHIKA_SIMULATOR_PROBE
    ELClientRegion=@"gl";
    Dl_info owner; return dladdr((const void *)method_getImplementation(method),&owner) && owner.dli_fbase==_dyld_get_image_header(0);
#else
    const struct mach_header_64 *header=(const struct mach_header_64 *)_dyld_get_image_header(0);
    if (!header || header->magic!=MH_MAGIC_64 || header->cputype!=CPU_TYPE_ARM64 || header->filetype!=MH_EXECUTE || header->ncmds>256 || header->sizeofcmds>65536) return NO;
    const uint8_t *cursor=(const uint8_t *)(header+1),*end=cursor+header->sizeofcmds;
    const ElichikaSIFASProfile *profile=NULL; uint64_t base=0, textSize=0;
    for (uint32_t i=0;i<header->ncmds;++i) {
        if ((size_t)(end-cursor)<sizeof(struct load_command)) return NO;
        const struct load_command *command=(const struct load_command *)cursor;
        if (command->cmdsize<sizeof *command || command->cmdsize>(size_t)(end-cursor)) return NO;
        if (command->cmd==LC_UUID && command->cmdsize==sizeof(struct uuid_command)) {
            for (const auto &candidate:ElichikaSIFASProfiles)
                if (!memcmp(((const struct uuid_command *)command)->uuid,candidate.uuid,16)) profile=&candidate;
        }
        if (command->cmd==LC_SEGMENT_64 && command->cmdsize>=sizeof(struct segment_command_64)) {
            const auto *segment=(const struct segment_command_64 *)command;
            if (!memcmp(segment->segname,"__TEXT\0",7) && segment->fileoff==0 && (segment->initprot&VM_PROT_EXECUTE)) { base=segment->vmaddr; textSize=segment->filesize; }
        }
        cursor+=command->cmdsize;
    }
    if (!profile || !base || cursor!=end || profile->startUnityRVA>textSize || sizeof profile->startUnityCode>textSize-profile->startUnityRVA) return NO;
    const void *expected=(const uint8_t *)header+profile->startUnityRVA;
    Dl_info owner;
    BOOL valid=method_getImplementation(method)==(IMP)expected && dladdr(expected,&owner) && owner.dli_fbase==header &&
        !memcmp(expected,profile->startUnityCode,sizeof profile->startUnityCode);
    if (valid) ELClientRegion=strcmp(profile->region,"jp")==0 ? @"jp" : @"gl";
    return valid;
#endif
}
static NSUInteger ELGameKeyCapacity(void) {
#if ELICHIKA_SIMULATOR_PROBE
    return 419; // no game metadata is substituted into the independent probe
#else
    NSString *path=[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"Data/Managed/Metadata/global-metadata.dat"];
    NSData *metadata=[NSData dataWithContentsOfFile:path options:NSDataReadingMappedIfSafe error:NULL];
    if (metadata.length<24) return 0;
    const uint8_t *bytes=(const uint8_t *)metadata.bytes; uint32_t header[6]; memcpy(header,bytes,sizeof header);
    uint64_t index=[ELClientRegion isEqual:@"jp"] ? 3615 : 3621;
    if (header[0]!=0xfab11baf || header[1]!=24 || index*8+8>header[3] ||
        (uint64_t)header[2]+index*8+8>metadata.length) return 0;
    uint32_t entry[2]; memcpy(entry,bytes+header[2]+index*8,sizeof entry);
    if (!entry[0] || entry[0]>4096 || (uint64_t)entry[1]+entry[0]>header[5] ||
        (uint64_t)header[4]+entry[1]+entry[0]>metadata.length) return 0;
    NSString *literal=[[NSString alloc] initWithBytes:bytes+header[4]+entry[1] length:entry[0] encoding:NSUTF8StringEncoding];
    NSString *trimmed=[literal stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    return [trimmed hasPrefix:@"<RSAKeyValue>"] && [trimmed hasSuffix:@"</RSAKeyValue>"] ? literal.length : 0;
#endif
}
static BOOL ELPrepareRouting(NSString **error) {
    NSString *path=[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"ElichikaResources/payload/publickey.pem"];
    NSData *pem=[NSData dataWithContentsOfFile:path options:0 error:NULL];
    if (!pem.length || pem.length>8192) { *error=@"The bundled server public key is missing or too large."; return NO; }
    NSString *text=[[NSString alloc] initWithData:pem encoding:NSASCIIStringEncoding];
    text=[text stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    NSString *begin=@"-----BEGIN PUBLIC KEY-----",*end=@"-----END PUBLIC KEY-----";
    if (![text hasPrefix:begin] || ![text hasSuffix:end]) { *error=@"The bundled server public key is not RSA public-key PEM."; return NO; }
    NSString *base64=[text substringWithRange:NSMakeRange(begin.length,text.length-begin.length-end.length)];
    base64=[[base64 componentsSeparatedByCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] componentsJoinedByString:@""];
    NSData *der=[[NSData alloc] initWithBase64EncodedString:base64 options:0];
    std::vector<uint8_t> modulus,exponent;
    if (!der || !elichika::parseRSAPublicKey((const uint8_t *)der.bytes,der.length,modulus,exponent)) {
        *error=@"The bundled server public key is malformed or unsupported."; return NO;
    }
    NSString *n=[[NSData dataWithBytes:modulus.data() length:modulus.size()] base64EncodedStringWithOptions:0];
    NSString *e=[[NSData dataWithBytes:exponent.data() length:exponent.size()] base64EncodedStringWithOptions:0];
    NSString *xml=[NSString stringWithFormat:@"<RSAKeyValue><Modulus>%@</Modulus><Exponent>%@</Exponent></RSAKeyValue>",n,e];
    NSUInteger capacity=ELGameKeyCapacity();
    if (!capacity || xml.length>capacity) { *error=@"The server public key exceeds this game's verified RSA string capacity."; return NO; }
    NSUserDefaults *preferences=NSUserDefaults.standardUserDefaults;
    NSString *endpoint=[preferences stringForKey:@"ServerEndpoint"];
    if (endpoint.length && ![endpoint isEqual:@"http://127.0.0.1:8080"] && ![preferences objectForKey:@"ElichikaPreviousServerEndpoint"])
        [preferences setObject:endpoint forKey:@"ElichikaPreviousServerEndpoint"];
    NSString *previousKey=[preferences stringForKey:@"RSAKey"];
    if (previousKey.length && ![[previousKey stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet] isEqual:xml] &&
        ![preferences objectForKey:@"ElichikaPreviousRSAKey"])
        [preferences setObject:previousKey forKey:@"ElichikaPreviousRSAKey"];
    [preferences setObject:@"http://127.0.0.1:8080" forKey:@"ServerEndpoint"];
    if (![previousKey isEqual:xml]) [preferences setObject:xml forKey:@"RSAKey"];
    ELRoutingPrepared=YES; return YES;
}
static BOOL ELInstall(Class controller) {
    if (ELGateInstalled) return ELProfileSupported;
    SEL selector=sel_registerName("startUnity:"); Method method=class_getInstanceMethod(controller,selector);
    if (!ELMethodSignature(method)) { ELHookError=@"The SIFAS startup method could not be verified. Reinstall the supported combined package."; return NO; }
    ELOriginalStart=method_getImplementation(method); ELProfileSupported=ELAuditProfile(method);
    if (!ELProfileSupported) ELHookError=@"This SIFAS executable does not match the supported startup profile. The game was held before startup.";
    else {
        NSString *error=nil;
        NSString *resources=[NSBundle.mainBundle.bundlePath stringByAppendingPathComponent:@"ElichikaResources"];
        if (!ELReadCandidateMode(resources,&error) || !ELPrepareRouting(&error)) ELHookError=error;
    }
    IMP previous=class_replaceMethod(controller,selector,(IMP)ELHoldUnityStart,method_getTypeEncoding(method));
    ELGateInstalled=previous==ELOriginalStart;
    if (!ELGateInstalled) { ELProfileSupported=NO; ELHookError=@"Another startup hook changed while the host was installing."; }
    return ELGateInstalled && ELProfileSupported && ELRoutingPrepared;
}
static void ELObserve(void) {
    NSNotificationCenter *center=NSNotificationCenter.defaultCenter;
    [center addObserverForName:UIApplicationDidBecomeActiveNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
        (void)note; ELCore().foreground(true); ElichikaPythonLifecycle(@"foreground"); ELPoll(); ELMaybeStartGame();
    }];
    [center addObserverForName:UIApplicationWillResignActiveNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
        (void)note; [ELPanel suspendOriginalMVPreview];
    }];
    [center addObserverForName:UIApplicationDidEnterBackgroundNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
        (void)note; ELCore().foreground(false); [ELPanel disconnectCostume]; ElichikaPythonLifecycle(@"background");
    }];
    [center addObserverForName:UIApplicationDidReceiveMemoryWarningNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
        (void)note; ElichikaPythonLifecycle(@"memory_warning");
    }];
    [center addObserverForName:UIApplicationWillTerminateNotification object:nil queue:NSOperationQueue.mainQueue usingBlock:^(NSNotification *note) {
        (void)note; [ELPanel disconnectCostume]; ElichikaPythonLifecycle(@"terminate");
    }];
}
#if ELICHIKA_SIMULATOR_PROBE
BOOL ElichikaHostInstallForProbe(Class controller) { BOOL good=ELInstall(controller); ELObserve(); return good; }
void ElichikaHostSetProbeStageHandler(void (^handler)(NSString *stage,NSTimeInterval entered)) { ELProbeStageHandler=[handler copy]; }
void ElichikaHostProbeStage(NSString *stage) {
    const NSTimeInterval entered=NSProcessInfo.processInfo.systemUptime;
    if (!NSThread.isMainThread) {
        dispatch_async(dispatch_get_main_queue(),^{ if (ELProbeStageHandler) ELProbeStageHandler(stage,entered); }); return;
    }
    if (ELProbeStageHandler) ELProbeStageHandler(stage,entered);
}
void ElichikaHostProbeWebStorage(NSUInteger launchNumber,void (^completion)(NSDictionary *)) {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(),^{ ElichikaHostProbeWebStorage(launchNumber,completion); }); return; }
    if (launchNumber!=1 && launchNumber!=2) {
        completion(@{@"ready":@NO,@"actual_management_webview":@NO,@"launch_number":@(launchNumber),@"error":@"The cold-launch index must be 1 or 2."}); return;
    }
    ElichikaHostShowManagement(); [ELPanel loadViewIfNeeded];
    BOOL actual=ELPanel.web && [ELPanel.web isDescendantOfView:ELPanel.view] && ELPanel.web.navigationDelegate==ELPanel;
    BOOL persistent=ELPanel.web.configuration.websiteDataStore.persistent;
    if (!actual || !persistent) {
        completion(@{@"ready":@NO,@"actual_management_webview":@(actual),@"launch_number":@(launchNumber),@"error":@"The actual management WebView is not persistent."}); return;
    }
    ElichikaHostProbeStage(@"web_admin");
    [ELPanel probeStorageService:@"admin" port:8772 launch:launchNumber completion:^(NSDictionary *admin) {
        ElichikaHostProbeStage(@"web_tools");
        [ELPanel probeStorageService:@"tools" port:8770 launch:launchNumber completion:^(NSDictionary *tools) {
            completion(@{@"ready":@([admin[@"ready"] boolValue] && [tools[@"ready"] boolValue]),
                @"actual_management_webview":@(actual),@"persistent_store":@(persistent),@"launch_number":@(launchNumber),
                @"admin":admin,@"tools":tools});
        }];
    }];
}
void ElichikaHostProbeManagement(void (^completion)(NSDictionary *)) {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(),^{ ElichikaHostProbeManagement(completion); }); return; }
    ElichikaHostProbeStage(@"management_ui");
    ElichikaHostShowManagement(); [ELPanel loadViewIfNeeded];
    if (!ELPanel.web || !ELPanelReady() || !ELCore().started()) {
        completion(@{@"ready":@NO,@"actual_management_webview":@NO,@"error":@"Management was unavailable after backend startup."}); return;
    }
    [ELPanel probeManagement:completion];
}
static NSDictionary *ELProbeClientCounters(id fixture) {
    SEL selector=NSSelectorFromString(@"probeCounters");
    if (![fixture respondsToSelector:selector]) return @{};
    id result=((id (*)(id,SEL))[fixture methodForSelector:selector])(fixture,selector);
    return [result isKindOfClass:NSDictionary.class] ? result : @{};
}
void ElichikaHostProbeUnifiedMenu(id fixture,void (^completion)(NSDictionary *)) {
    if (!NSThread.isMainThread) { dispatch_async(dispatch_get_main_queue(),^{ ElichikaHostProbeUnifiedMenu(fixture,completion); }); return; }
    NSMutableDictionary *proof=[@{@"ready":@NO,@"fake_client_controls":@YES,@"real_game_fov":@NO,
        @"source_tag":@"SIMULATOR_FAKE_CLIENT_UI_ONLY",@"original_poll_preserved":@NO,@"old_button_hidden":@NO,
        @"old_gesture_disabled":@NO,@"decoys_unchanged":@NO,@"show_settings_redirected":@NO,@"fov_route":@NO,
        @"orientation_route":@NO,@"right_corner_gesture":@NO,@"wide_sidebar":@NO,@"compact_navigation":@NO,
        @"retained_navigation":@NO} mutableCopy];
    if (![fixture isKindOfClass:NSClassFromString(@"SIFASFeatures")] || !ELCore().started() || !ELPanel.managementAvailable) {
        proof[@"error"]=@"The initialized Simulator-only client fixture or retained panel is unavailable."; completion(proof); return;
    }
    ELInstallClientMenuBridge(); ELHidePanel(); ELRefreshMenu();
    NSUInteger before=[ELProbeClientCounters(fixture)[@"poll"] unsignedIntegerValue];
    SEL poll=@selector(poll:),settings=@selector(showSettings);
    ((void (*)(id,SEL,id))[fixture methodForSelector:poll])(fixture,poll,nil);
    ((void (*)(id,SEL))[fixture methodForSelector:settings])(fixture,settings);
    proof[@"show_settings_redirected"]=@(!ELPanelWindow.hidden && ELPanelWindow.isKeyWindow &&
        [ELProbeClientCounters(fixture)[@"settings"] unsignedIntegerValue]==0);
    ((void (*)(id,SEL,id))[fixture methodForSelector:poll])(fixture,poll,nil);
    NSDictionary *counters=ELProbeClientCounters(fixture);
    proof[@"original_poll_preserved"]=@([counters[@"poll"] unsignedIntegerValue]>=before+2 && ELClientControls==fixture);
    proof[@"old_button_hidden"]=counters[@"button_hidden"] ?: @NO;
    proof[@"old_gesture_disabled"]=@(![counters[@"shortcut_enabled"] boolValue]);
    proof[@"decoys_unchanged"]=@(![counters[@"decoy_button_hidden"] boolValue] && [counters[@"decoy_shortcut_enabled"] boolValue]);
    BOOL shortcut=NO;
    for (UIGestureRecognizer *recognizer in ELGameWindow.gestureRecognizers)
        if ([recognizer isKindOfClass:UILongPressGestureRecognizer.class] && recognizer.delegate==ELMenuTarget()) {
            UILongPressGestureRecognizer *hold=(UILongPressGestureRecognizer *)recognizer;
            shortcut=hold.enabled && hold.minimumPressDuration==ELConfiguredCornerHold().durationSeconds() && !hold.cancelsTouchesInView &&
                !hold.delaysTouchesBegan && !hold.delaysTouchesEnded;
        }
    CGRect game=ELGameWindow.bounds; UIEdgeInsets inset=ELGameWindow.safeAreaInsets;
    proof[@"right_corner_gesture"]=@(shortcut &&
        elichika::ServerButtonPolicy::restoreCorner(game.size.width-1,1,game.size.width,game.size.height,inset.right,inset.top) &&
        !elichika::ServerButtonPolicy::restoreCorner(1,1,game.size.width,game.size.height,inset.right,inset.top));
    CGRect prior=ELPanel.view.bounds;
    ELPanel.view.bounds=CGRectMake(0,0,1024,768); [ELPanel.view setNeedsLayout]; [ELPanel.view layoutIfNeeded];
    proof[@"wide_sidebar"]=@(!ELPanel.sidebar.hidden && ELPanel.destinationPicker.hidden &&
        ELPanel.sidebar.bounds.size.width>=180 && ELPanel.webContainer.bounds.size.width>500 &&
        !ELPanel.webContainer.hasAmbiguousLayout);
    ELPanel.view.bounds=CGRectMake(0,0,390,844); [ELPanel.view setNeedsLayout]; [ELPanel.view layoutIfNeeded];
    proof[@"compact_navigation"]=@(ELPanel.sidebar.hidden && !ELPanel.destinationPicker.hidden &&
        ELPanel.sidebar.bounds.size.width<1 && ELPanel.webContainer.bounds.size.width>300 &&
        !ELPanel.webContainer.hasAmbiguousLayout);
    ELPanel.view.bounds=prior; [ELPanel.view setNeedsLayout]; [ELPanel.view layoutIfNeeded];
    NSDictionary *documents=[ELPanel.sectionWebViews copy];
    if (documents.count!=4 || !documents[@0] || !documents[@3]) {
        proof[@"error"]=@"The four retained WebKit documents were not available."; completion(proof); return;
    }
    NSString *token=NSUUID.UUID.UUIDString;
    NSString *seed=[NSString stringWithFormat:@"window.__elichikaUnifiedMenuToken=%@;window.__elichikaNativeDocument",ELJSON(token)];
    WKWebView *management=documents[@0],*editor=documents[@3];
    [management evaluateJavaScript:seed completionHandler:^(id managementNonce,NSError *managementError) {
        [editor evaluateJavaScript:seed completionHandler:^(id editorNonce,NSError *editorError) {
            if (managementError || editorError || ![managementNonce isKindOfClass:NSString.class] || ![editorNonce isKindOfClass:NSString.class]) {
                proof[@"error"]=@"The real retained documents could not be seeded."; completion(proof); return;
            }
            NSArray *routes=@[@[@0,@0,@"home"],@[@2,@0,@"server"],@[@6,@0,@"app"],@[@8,@0,@"downloads"],
                @[@9,@0,@"help"],@[@4,@3,@"tools"],@[@5,@3,@"viewer"],
                @[@((NSInteger)elichika::Destination::mv),@3,@"mv"],@[@4,@3,@"tools"]];
            __block void (^next)(NSUInteger);
            void (^finish)(NSString *)=^(NSString *error) {
                next=nil; [ELPanel selectDestination:0];
                BOOL ready=!error.length;
                for (NSString *key in @[@"original_poll_preserved",@"old_button_hidden",@"old_gesture_disabled",@"decoys_unchanged",
                    @"show_settings_redirected",@"fov_route",@"orientation_route",@"right_corner_gesture",@"wide_sidebar",
                    @"compact_navigation",@"retained_navigation"]) ready=ready && [proof[key] boolValue];
                proof[@"ready"]=@(ready);
                if (error.length) proof[@"error"]=error;
                else if (!ready) proof[@"error"]=@"A native menu or fake-client dispatch assertion failed.";
                completion([proof copy]);
            };
            next=^(NSUInteger index) {
                if (index<routes.count) {
                    NSArray *route=routes[index]; [ELPanel selectDestination:[route[0] integerValue]];
                    WKWebView *web=documents[route[1]];
                    NSString *page=[route[1] isEqual:@0] ? @"window.ElichikaManagementProof.page" : @"window.ElichikaNavigation.currentSection()";
                    NSString *script=[NSString stringWithFormat:@"({page:%@,nonce:window.__elichikaNativeDocument,token:window.__elichikaUnifiedMenuToken,unified:window.ElichikaUnifiedNavigation===true})",page];
                    [web evaluateJavaScript:script completionHandler:^(id value,NSError *error) {
                        NSString *nonce=[route[1] isEqual:@0] ? managementNonce : editorNonce;
                        BOOL same=ELPanel.web==web && !web.loading && [value isKindOfClass:NSDictionary.class] &&
                            [value[@"page"] isEqual:route[2]] && [value[@"nonce"] isEqual:nonce] &&
                            [value[@"token"] isEqual:token] && [value[@"unified"] isEqual:@YES];
                        for (NSNumber *key in documents) same=same && ELPanel.sectionWebViews[key]==documents[key];
                        if (error || !same) { finish(@"Native navigation changed a document or failed to select its requested page."); return; }
                        next(index+1);
                    }]; return;
                }
                proof[@"retained_navigation"]=@YES;
                UIViewController *presenter=ElichikaHostPresenter();
                UIAlertController *camera=[UIAlertController alertControllerWithTitle:@"Fake client route probe" message:nil preferredStyle:UIAlertControllerStyleAlert];
                [camera addAction:[UIAlertAction actionWithTitle:@"Close" style:UIAlertActionStyleCancel handler:nil]];
                NSUInteger cameraBefore=[ELProbeClientCounters(fixture)[@"camera"] unsignedIntegerValue];
                [presenter presentViewController:camera animated:NO completion:^{
                    ELClientControlRoute(camera,@"showCamera",^(BOOL delivered) {
                        proof[@"fov_route"]=@(delivered && [ELProbeClientCounters(fixture)[@"camera"] unsignedIntegerValue]==cameraBefore+1 && !presenter.presentedViewController);
                        UIAlertController *orientation=[UIAlertController alertControllerWithTitle:@"Fake client route probe" message:nil preferredStyle:UIAlertControllerStyleAlert];
                        [orientation addAction:[UIAlertAction actionWithTitle:@"Close" style:UIAlertActionStyleCancel handler:nil]];
                        NSUInteger orientationBefore=[ELProbeClientCounters(fixture)[@"orientation"] unsignedIntegerValue];
                        [presenter presentViewController:orientation animated:NO completion:^{
                            ELClientControlRoute(orientation,@"showOrientation",^(BOOL changed) {
                                proof[@"orientation_route"]=@(changed && [ELProbeClientCounters(fixture)[@"orientation"] unsignedIntegerValue]==orientationBefore+1 && !presenter.presentedViewController);
                                finish(nil);
                            });
                        }];
                    });
                }];
            };
            next(0);
        }];
    }];
}
#else
__attribute__((constructor)) static void ElichikaInstallHost(void) {
    @autoreleasepool {
        if (![NSBundle.mainBundle.infoDictionary[@"ElichikaUnifiedHostEnabled"] boolValue]) return;
        // Before the first alert of the setup screen is made.
        ELInstallInlineAlerts(); ELInstallClientActionTexts();
        ELInstall(objc_getClass("UnityAppController")); ELObserve();
    }
}
#endif

@interface ELDocumentTransaction : NSObject <UIDocumentPickerDelegate,UIAdaptivePresentationControllerDelegate>
@property(nonatomic,strong) dispatch_semaphore_t finished;
@property(nonatomic,strong) NSError *error;
@property(nonatomic,copy) NSString *path;
@property(nonatomic,copy) NSArray<NSString *> *paths;
@property(nonatomic,assign) BOOL exporting;
@property(nonatomic,assign) BOOL multiple;
@property(nonatomic,assign) BOOL copying;
@property(nonatomic,assign) BOOL completed;
@property(nonatomic,assign) NSInteger selectionKind;
@property(nonatomic,strong) NSURL *selectedURL;
@property(nonatomic,strong) NSData *bookmark;
@property(nonatomic,copy) NSString *bookmarkMode;
@property(nonatomic,assign) BOOL securityScope;
@property(nonatomic,weak) UIDocumentPickerViewController *picker;
- (void)finish;
@end
static ELDocumentTransaction *ELPendingDocument;
@implementation ELDocumentTransaction
- (void)dealloc { if (_securityScope) [_selectedURL stopAccessingSecurityScopedResource]; }
- (void)finish {
    if (_completed) return; _completed=YES;
    void (^settled)(void)=^{ if (ELPendingDocument==self) ELPendingDocument=nil; dispatch_semaphore_signal(self.finished); };
    if (_picker.presentingViewController) [_picker dismissViewControllerAnimated:YES completion:settled];
    else settled();
}
// Picker and presentation callbacks may both arrive for one dismissal.
- (void)cancelSelection {
    if (_completed || _copying) return;
    _error=[NSError errorWithDomain:@"ElichikaDocument" code:2 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Document selection cancelled.",@"파일 선택을 취소했습니다.",@"ファイルの選択をキャンセルしました。",@"已取消選取檔案。")}];
    [self finish];
}
- (void)documentPickerWasCancelled:(UIDocumentPickerViewController *)controller { (void)controller; [self cancelSelection]; }
- (void)presentationControllerDidDismiss:(UIPresentationController *)controller { (void)controller; [self cancelSelection]; }
- (void)documentPicker:(UIDocumentPickerViewController *)controller didPickDocumentsAtURLs:(NSArray<NSURL *> *)urls {
    (void)controller;
    if (_completed || _copying) return;
    if (!urls.count) { [self cancelSelection]; return; }
    if (_exporting) { [self finish]; return; }
    if (urls.count>128 || (!_multiple && urls.count!=1)) {
        _error=[NSError errorWithDomain:@"ElichikaDocument" code:6 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Choose at most 128 files per import.",@"한 번에 파일을 최대 128개까지 선택하세요.",@"一度に選択できるファイルは128個までです。",@"一次最多可以選取 128 個檔案。")}]; [self finish]; return;
    }
    if (_selectionKind) {
        NSURL *source=urls.firstObject; NSNumber *directory=nil; NSError *error=nil;
        if (!source.isFileURL) {
            _error=ELAssetFolderError(ELButtonText(@"Choose a local file or folder.",@"로컬 파일 또는 폴더를 선택하세요.",@"ローカルファイルまたはフォルダーを選択してください。",@"請選取本機檔案或資料夾。"),source.absoluteString,nil); [self finish]; return;
        }
        // UIDocumentPicker grants access on this URL, not on a reconstructed
        // file URL. Opening the scope after getResourceValue already fails.
        BOOL scoped=[source startAccessingSecurityScopedResource];
        _securityScope=scoped; _selectedURL=source;
        if (![source getResourceValue:&directory forKey:NSURLIsDirectoryKey error:&error] ||
            (_selectionKind==1 && !directory.boolValue) || (_selectionKind==2 && directory.boolValue)) {
            _error=ELAssetFolderError(ELButtonText(@"Could not inspect the selected file or folder after requesting access.",
                @"접근 권한을 요청한 뒤에도 선택한 파일 또는 폴더를 확인하지 못했습니다.",
                @"アクセスを要求した後も、選択したファイルまたはフォルダーを確認できませんでした。",@"要求存取權後仍無法檢查所選的檔案或資料夾。"),source.path,error); [self finish]; return;
        }
        if (!([NSFileManager.defaultManager isReadableFileAtPath:source.path] && [NSFileManager.defaultManager isWritableFileAtPath:source.path])) {
            _error=ELAssetFolderError(ELButtonText(@"The selected location does not allow reading and saving.",
                @"선택한 위치에서 파일을 읽고 저장할 수 없습니다.",@"選択した場所では読み取りと保存が許可されていません。",@"無法在所選位置讀取或儲存檔案。"),source.path,nil); [self finish]; return;
        }
        if (_selectionKind==1 && [source.lastPathComponent.lowercaseString isEqual:@"packs"]) {
            NSString *message=[NSString stringWithFormat:ELButtonText(@"Select the asset library that contains packs, extracted and modded, rather than packs itself. Choose: %@",
                @"packs 폴더 자체가 아닌, packs·extracted·modded가 들어 있는 에셋 보관 폴더를 선택하세요. 선택할 폴더: %@",
                @"packs 自体ではなく、packs・extracted・modded を含むアセット保存フォルダーを選択してください。選択するフォルダー: %@",@"請選取包含 packs、extracted 和 modded 的資源庫資料夾。請選取 %@"),source.URLByDeletingLastPathComponent.path];
            _error=ELAssetFolderError(message,source.path,nil); [self finish]; return;
        }
        NSString *bookmarkMode=nil;
        NSData *bookmark=_selectionKind==1 ? ELCreateAssetBookmark(source,&bookmarkMode,&error) : nil;
        if (_selectionKind==1 && (!bookmark || bookmark.length>262144)) {
            _error=ELAssetFolderError(ELButtonText(@"Could not save access to the selected asset folder.",
                @"선택한 에셋 폴더의 접근 권한을 저장하지 못했습니다.",@"選択したアセットフォルダーへのアクセスを保存できませんでした。",@"無法儲存所選資源資料夾的存取權。"),source.path,error); [self finish]; return;
        }
        _bookmark=bookmark; _bookmarkMode=bookmarkMode; _path=source.path; [self finish]; return;
    }
    _copying=YES;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_USER_INITIATED,0),^{
        NSString *root=[ELConfiguration[@"imports_root"] stringByAppendingPathComponent:NSUUID.UUID.UUIDString];
        __block NSError *error=nil; NSMutableArray *paths=[NSMutableArray new];
        for (NSUInteger i=0;i<urls.count && !error;++i) {
            NSURL *source=urls[i]; BOOL access=[source startAccessingSecurityScopedResource];
            NSString *folder=[root stringByAppendingPathComponent:[NSString stringWithFormat:@"%lu",(unsigned long)i]];
            NSFileCoordinator *coordinator=[[NSFileCoordinator alloc] initWithFilePresenter:nil];
            NSError *coordinationError=nil;
            [coordinator coordinateReadingItemAtURL:source options:0 error:&coordinationError byAccessor:^(NSURL *readURL) {
                NSString *destination=[folder stringByAppendingPathComponent:readURL.lastPathComponent];
                if ([NSFileManager.defaultManager createDirectoryAtPath:folder withIntermediateDirectories:YES attributes:nil error:&error] &&
                    [NSFileManager.defaultManager copyItemAtURL:readURL toURL:[NSURL fileURLWithPath:destination] error:&error]) [paths addObject:destination];
            }];
            if (access) [source stopAccessingSecurityScopedResource];
            if (!error) error=coordinationError;
            if (!error && paths.count!=i+1)
                error=[NSError errorWithDomain:@"ElichikaDocument" code:7 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Could not copy all selected files. Select them again.",@"선택한 파일을 모두 복사하지 못했습니다. 다시 선택하세요.",@"選択したファイルをすべてコピーできませんでした。もう一度選択してください。",@"無法複製所有選取的檔案。請重新選取。")}];
        }
        if (error) [NSFileManager.defaultManager removeItemAtPath:root error:NULL];
        dispatch_async(dispatch_get_main_queue(),^{
            if (error) self.error=error; else { self.paths=paths; self.path=paths.firstObject; }
            [self finish];
        });
    });
}
@end
static ELDocumentTransaction *ELPickOptions(NSArray *types, NSString *exportPath, BOOL multiple, NSInteger selectionKind) {
    ELDocumentTransaction *transaction=[ELDocumentTransaction new]; transaction.finished=dispatch_semaphore_create(0); transaction.exporting=exportPath!=nil; transaction.multiple=multiple;
    transaction.selectionKind=selectionKind;
    dispatch_async(dispatch_get_main_queue(),^{
        UIViewController *presenter=ElichikaHostPresenter();
        if (ELPendingDocument || !presenter || presenter.presentedViewController ||
            [presenter isKindOfClass:UIAlertController.class] || [presenter isKindOfClass:UIDocumentPickerViewController.class]) {
            transaction.error=[NSError errorWithDomain:@"ElichikaDocument" code:1 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Another dialog is open. Close it and try again.",@"다른 창을 닫고 다시 시도하세요.",@"別の画面を閉じてから、もう一度お試しください。",@"請關閉其他對話框後再試一次。")}]; [transaction finish]; return;
        }
        ELPendingDocument=transaction;
        UIDocumentPickerViewController *picker;
        if (exportPath) picker=[[UIDocumentPickerViewController alloc] initWithURLs:@[[NSURL fileURLWithPath:exportPath]] inMode:UIDocumentPickerModeExportToService];
        else {
            BOOL folder=[types containsObject:@"public.folder"];
            picker=[[UIDocumentPickerViewController alloc] initWithDocumentTypes:types.count ? types : @[@"public.data"]
                inMode:folder || selectionKind ? UIDocumentPickerModeOpen : UIDocumentPickerModeImport];
        }
        transaction.picker=picker; picker.delegate=transaction; picker.allowsMultipleSelection=multiple && !exportPath; picker.presentationController.delegate=transaction;
        [presenter presentViewController:picker animated:YES completion:nil];
    });
    dispatch_semaphore_wait(transaction.finished,DISPATCH_TIME_FOREVER); return transaction;
}
static ELDocumentTransaction *ELPick(NSArray *types, NSString *exportPath, BOOL multiple) { return ELPickOptions(types,exportPath,multiple,0); }
static NSDictionary *ELChooseAssetDirectory(NSError **error) {
    if (NSThread.isMainThread) { if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:3 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Folder selection must run off the UI thread.",@"지금은 폴더를 선택할 수 없습니다. 잠시 후 다시 시도하세요.",@"今はフォルダーを選択できません。しばらくしてからお試しください。",@"暫時無法選取資料夾。請稍後再試。")}]; return nil; }
    ELDocumentTransaction *transaction=ELPickOptions(@[@"public.folder"],nil,NO,1);
    if (error) *error=transaction.error;
    if (transaction.error || !transaction.path) return nil;
    NSString *message=ELButtonText(@"Use this folder directly as the asset library after reopening? Tools can read and save files here. Existing files are not moved. Ordinary file imports still make copies.",
        @"앱을 다시 연 뒤 이 폴더를 에셋 보관 폴더로 직접 사용할까요? 도구가 이곳의 파일을 읽고 저장할 수 있습니다. 기존 파일은 옮기지 않으며 일반 파일 가져오기는 계속 복사본을 만듭니다.",
        @"再起動後、このフォルダーをアセット保管フォルダとして直接使用しますか？ツールがここで読み書きします。既存ファイルは移動せず、通常の読み込みはコピーを作ります。",@"重新開啟 App 後，要直接使用這個資料夾作為資源庫嗎？工具可以在此讀取及儲存檔案。現有檔案會留在原處，一般匯入仍會建立副本。");
    if (ELDocumentChoice(ELButtonText(@"Use external asset folder?",@"외부 에셋 폴더를 사용할까요?",@"外部フォルダーを使用しますか？",@"使用外部資源資料夾？"),message,
        @[ELButtonText(@"Use folder directly",@"폴더 직접 사용",@"直接使用",@"直接使用資料夾"),ELButtonText(@"Cancel",@"취소",@"キャンセル",@"取消")])!=0) {
        if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:2 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Folder selection cancelled.",@"폴더 선택을 취소했습니다.",@"フォルダーの選択をキャンセルしました。",@"已取消選取資料夾。")}]; return nil;
    }
    NSString *selected=transaction.path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    NSError *validationError=nil;
    if (!ELPrepareAssetFolders(selected,&validationError)) { if (error) *error=validationError; return nil; }
    // No saved preference changes until selection, durable access and the
    // actual packs/imports layout have all succeeded.
    NSData *stored=ELStoreAssetBookmark(transaction.bookmark,transaction.bookmarkMode,&validationError);
    if (!stored) { if (error) *error=validationError; return nil; }
    [NSUserDefaults.standardUserDefaults setObject:stored forKey:ELAssetBookmarkKey];
    [NSUserDefaults.standardUserDefaults setObject:selected forKey:ELAssetPathKey];
    if (transaction.securityScope) {
        @synchronized(NSUserDefaults.standardUserDefaults) {
            if (!ELHeldScopes) ELHeldScopes=[NSMutableArray new]; [ELHeldScopes addObject:transaction.selectedURL];
        }
        transaction.securityScope=NO;
    }
    NSString *active=ELConfiguration[@"library_root"] ?: @"";
    BOOL same=[selected isEqual:active];
    return @{@"path":selected,@"active_path":active,@"external":@YES,@"requires_restart":@(!same),@"applied":@(same),
        @"bookmark_mode":transaction.bookmarkMode,@"access_lifetime":ELAssetBookmarkLifetime(transaction.bookmarkMode),
        @"persistence_warning":ELAssetBookmarkWarning(transaction.bookmarkMode)};
}
static NSDictionary *ELRestoreAssetDirectory(NSError **error) {
    NSString *path=[NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject stringByAppendingPathComponent:@"Elichika"];
    path=path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    if (!ELPrepareAssetFolders(path,error)) return nil;
    [NSUserDefaults.standardUserDefaults removeObjectForKey:ELAssetBookmarkKey];
    [NSUserDefaults.standardUserDefaults removeObjectForKey:ELAssetPathKey];
    // Existing security scopes stay alive until process exit. Active jobs and
    // current ELConfiguration continue using the old library until reopening.
    NSString *active=ELConfiguration[@"library_root"] ?: @"";
    BOOL same=[path isEqual:active];
    return @{@"path":path,@"active_path":active,@"external":@NO,@"requires_restart":@(!same),@"applied":@(same),
        @"bookmark_mode":@"app_storage",@"access_lifetime":@"app_storage",@"persistence_warning":@""};
}
BOOL ElichikaHostWritablePath(NSString *path) {
    if (![path isKindOfClass:NSString.class] || !path.isAbsolutePath ||
        [path rangeOfCharacterFromSet:[NSCharacterSet characterSetWithRange:NSMakeRange(0,1)]].location!=NSNotFound) return NO;
    NSString *resolved=path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    for (NSString *root in @[ELConfiguration[@"data_root"] ?: @"",ELConfiguration[@"documents_root"] ?: @"",ELConfiguration[@"library_root"] ?: @""]) {
        NSString *canonical=root.stringByStandardizingPath.stringByResolvingSymlinksInPath;
        if (canonical.length && ([resolved isEqual:canonical] || [resolved hasPrefix:[canonical stringByAppendingString:@"/"]])) return YES;
    }
    return NO;
}
static NSInteger ELDocumentChoice(NSString *title,NSString *message,NSArray<NSString *> *choices) {
    dispatch_semaphore_t finished=dispatch_semaphore_create(0); __block NSInteger result=-1;
    dispatch_async(dispatch_get_main_queue(),^{
        UIViewController *presenter=ElichikaHostPresenter();
        if (!presenter || ELPendingDocument || [presenter isKindOfClass:UIAlertController.class] ||
            [presenter isKindOfClass:UIDocumentPickerViewController.class]) { dispatch_semaphore_signal(finished); return; }
        UIAlertController *alert=[UIAlertController alertControllerWithTitle:title message:message preferredStyle:UIAlertControllerStyleAlert];
        for (NSUInteger index=0;index<choices.count;++index) {
            [alert addAction:[UIAlertAction actionWithTitle:choices[index] style:index==choices.count-1 ? UIAlertActionStyleCancel : UIAlertActionStyleDefault
                handler:^(UIAlertAction *action){
                    (void)action; result=(NSInteger)index;
                    // The caller waits without a limit. An alert drawn in the game window has nothing for UIKit to dismiss.
                    void (^done)(void)=^{ dispatch_semaphore_signal(finished); };
                    if (ELClientRunsOnMac()) ELClientAfterAlert(alert,done,0);
                    else [alert dismissViewControllerAnimated:YES completion:done];
                }]];
        }
        [presenter presentViewController:alert animated:YES completion:nil];
    });
    dispatch_semaphore_wait(finished,DISPATCH_TIME_FOREVER); return result;
}
NSString *ElichikaHostImportDocument(NSArray<NSString *> *types,NSError **error) {
    return ElichikaHostImportDocuments(types,NO,error).firstObject;
}
NSArray<NSString *> *ElichikaHostImportDocuments(NSArray<NSString *> *types,BOOL multiple,NSError **error) {
    if (NSThread.isMainThread) { if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:3 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Document selection must run off the UI thread.",@"지금은 파일을 선택할 수 없습니다. 잠시 후 다시 시도하세요.",@"今はファイルを選択できません。しばらくしてからお試しください。",@"暫時無法選取檔案。請稍後再試。")}]; return nil; }
    if (types.count>32) { if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:4 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Too many document types.",@"파일 형식이 너무 많습니다.",@"ファイル形式が多すぎます。",@"檔案類型過多。")}]; return nil; }
    for (id type in types) if (![type isKindOfClass:NSString.class] || [type length]>128 ||
        [type rangeOfCharacterFromSet:NSCharacterSet.controlCharacterSet].location!=NSNotFound) {
        if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:4 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Invalid document type.",@"지원하지 않는 파일 형식입니다.",@"対応していないファイル形式です。",@"不支援此檔案類型。")}]; return nil;
    }
    ELDocumentTransaction *transaction=ELPick(types,nil,multiple); if (error) *error=transaction.error; return transaction.paths;
}
BOOL ElichikaHostExportDocument(NSString *path,NSError **error) {
    if ([path rangeOfCharacterFromSet:[NSCharacterSet characterSetWithRange:NSMakeRange(0,1)]].location!=NSNotFound) {
        if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:5 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Invalid export path.",@"내보낼 경로가 올바르지 않습니다.",@"書き出し先のパスが正しくありません。",@"匯出路徑無效。")}]; return NO;
    }
    NSString *resolved=path.stringByStandardizingPath.stringByResolvingSymlinksInPath;
    if (NSThread.isMainThread || !ElichikaHostWritablePath(resolved) || ![NSFileManager.defaultManager fileExistsAtPath:resolved]) {
        if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:5 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Choose an existing file in app storage.",@"앱 저장 공간에 있는 파일을 선택하세요.",@"アプリ内に保存したファイルを選択してください。",@"請選取已儲存在 App 內的檔案。")}]; return NO;
    }
    BOOL directory=NO; [NSFileManager.defaultManager fileExistsAtPath:resolved isDirectory:&directory];
    if (!directory) {
        NSInteger choice=ELDocumentChoice(ELButtonText(@"Save file",@"파일 저장",@"ファイルを保存",@"儲存檔案"),resolved.lastPathComponent,
            @[ELButtonText(@"Export a copy",@"복사본 내보내기",@"コピーを書き出す",@"匯出副本"),
              ELButtonText(@"Replace an existing file…",@"기존 파일에 저장…",@"既存ファイルに保存…",@"取代現有檔案…"),
              ELButtonText(@"Cancel",@"취소",@"キャンセル",@"取消")]);
        if (choice<0 || choice==2) { if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:2 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Saving cancelled.",@"저장을 취소했습니다.",@"保存をキャンセルしました。",@"已取消儲存。")}]; return NO; }
        if (choice==1) {
            __attribute__((objc_precise_lifetime)) ELDocumentTransaction *selection=ELPickOptions(@[@"public.item"],nil,NO,2);
            if (selection.error || !selection.selectedURL) { if (error) *error=selection.error; return NO; }
            NSString *message=[NSString stringWithFormat:ELButtonText(@"Replace %@ with %@? The existing file's contents will change.",@"%@ 파일을 %@ 내용으로 바꿀까요? 기존 파일의 내용이 변경됩니다.",@"%@を%@の内容で置き換えますか？既存の内容が変更されます。",@"要將 %@ 替換為 %@ 嗎？現有檔案的內容將會變更。"),selection.selectedURL.lastPathComponent,resolved.lastPathComponent];
            if (ELDocumentChoice(ELButtonText(@"Replace file?",@"파일을 바꿀까요?",@"ファイルを置き換えますか？",@"取代檔案？"),message,
                @[ELButtonText(@"Replace",@"바꾸기",@"置き換える",@"取代"),ELButtonText(@"Cancel",@"취소",@"キャンセル",@"取消")])!=0) {
                if (error) *error=[NSError errorWithDomain:@"ElichikaDocument" code:2 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Saving cancelled.",@"저장을 취소했습니다.",@"保存をキャンセルしました。",@"已取消儲存。")}]; return NO;
            }
            NSURL *source=[NSURL fileURLWithPath:resolved];
            if ([source.path.stringByResolvingSymlinksInPath isEqual:selection.selectedURL.path.stringByResolvingSymlinksInPath]) return YES;
            NSFileCoordinator *coordinator=[[NSFileCoordinator alloc] initWithFilePresenter:nil]; __block NSError *writeError=nil;
            NSError *coordinationError=nil;
            __block BOOL replaced=NO;
            [coordinator coordinateReadingItemAtURL:source options:0 writingItemAtURL:selection.selectedURL options:NSFileCoordinatorWritingForReplacing error:&coordinationError
                byAccessor:^(NSURL *readURL,NSURL *writeURL){
                    NSURL *replacement=[NSFileManager.defaultManager URLForDirectory:NSItemReplacementDirectory inDomain:NSUserDomainMask
                        appropriateForURL:writeURL create:YES error:&writeError];
                    NSURL *temporary=[replacement URLByAppendingPathComponent:writeURL.lastPathComponent];
                    if (temporary && [NSFileManager.defaultManager copyItemAtURL:readURL toURL:temporary error:&writeError])
                        replaced=[NSFileManager.defaultManager replaceItemAtURL:writeURL withItemAtURL:temporary backupItemName:nil options:0 resultingItemURL:nil error:&writeError];
                    if (replacement) [NSFileManager.defaultManager removeItemAtURL:replacement error:NULL];
                }];
            NSError *failure=writeError ?: coordinationError;
            if (!replaced && !failure)
                failure=[NSError errorWithDomain:@"ElichikaDocument" code:8 userInfo:@{NSLocalizedDescriptionKey:ELButtonText(@"Could not replace the file. Try exporting a copy.",@"파일을 교체하지 못했습니다. 복사본 내보내기를 사용해 보세요.",@"ファイルを置き換えられませんでした。コピーを書き出してください。",@"無法取代檔案。請嘗試匯出副本。")}];
            if (error) *error=failure;
            return replaced && !failure;
        }
    }
    ELDocumentTransaction *transaction=ELPick(nil,resolved,NO); if (error) *error=transaction.error; return !transaction.error;
}
