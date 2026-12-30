#import "SIFASMVExportSession.h"
#import "SIFASMVStandaloneAdapter.h"
#import "SIFASMVCornerHold.h"
#import "SIFASMVDeviceCheck.h"
#import "SIFACRuntimeSync.h"
#include "SIFASMVClientMenu.hpp"
#import <objc/runtime.h>
#if defined(SIFAS_STANDALONE)
#include "SIFASMVEditorRelay.hpp"
#endif

// Extend the original settings menu without replacing its FOV/connection
// actions or its long-press recognizer. SIFASMVCornerHold.mm adjusts that
// recognizer's area and duration; it is looked up at run time, so builds
// without it (the UIKit menu probe) keep the menu unchanged.
namespace {
using Factory = UIAlertController *(*)(id,SEL,NSString *,NSString *,UIAlertControllerStyle);
Factory originalFactory;
UIAlertController *exportMenu(id type, SEL selector, NSString *title, NSString *message, UIAlertControllerStyle style) {
    const BOOL client=ELClientCaller(__builtin_return_address(0));
    // SIFASFeatures' _message() status and error alerts share the menu's title
    // and style. Only the real menu says how to reopen it with the corner hold,
    // so only that one gets the MP4 export, device check and corner-hold actions.
    const BOOL settings=[title isEqualToString:@"Client settings"] && style==UIAlertControllerStyleAlert &&
        [message containsString:@"hold the upper-right corner"];
    // Resolve the game controller before UIKit starts dismissing its alert.
    // An action handler can run after alert.presentingViewController is nil.
    __weak UIViewController *gamePresenter=settings ? SIFASMVStandalonePresenter() : nil;
    id<SIFASMVCornerHoldMenu> cornerHold=settings ? SIFASMVCornerHoldMenuProvider() : nil;
    if (![cornerHold isCornerHoldSettingsMenu:message]) cornerHold=nil;
    if (settings) {
        if (cornerHold && message) message=[cornerHold cornerHoldSettingsMessage:message];
    }
    if (client) { title=ELClientText(title); message=ELClientText(message); }
    if (settings) {
        NSString *version=[NSBundle.mainBundle objectForInfoDictionaryKey:@"SIFASBuildVersion"] ?: @"";
        message=[message stringByAppendingFormat:[@"\n\n" stringByAppendingString:ELMVText(@"Build %@ · MP4 export supports paused MVs.",
            @"빌드 %@ · 일시정지한 MV도 MP4로 내보낼 수 있습니다.",@"ビルド %@ · 一時停止中のMVもMP4に書き出せます。")],version];
    }
    id<ELSIFACSyncMenu> sync=settings ? (id<ELSIFACSyncMenu>)(id)NSClassFromString(@"ELSIFACSyncActions") : nil;
    ELSyncStatus status=[sync sifacSyncStatus];
    if (sync) {
        NSString *note=nil;
        switch (status) {
            case ELNoServer: note=ELMVText(@"Set the server URL before refreshing SIFAC data.",@"SIFAC 자료를 받으려면 서버 주소를 먼저 설정하세요.",@"SIFACデータの取得にはサーバーURLを設定してください。"); break;
            case ELCurrent: note=ELMVText(@"SIFAC data is up to date.",@"SIFAC 자료가 최신 상태입니다.",@"SIFACデータは最新です。"); break;
            case ELNoData: note=ELMVText(@"The server has no SIFAC data.",@"서버에 SIFAC 자료가 없습니다.",@"サーバーにSIFACデータがありません。"); break;
            case ELFailed: note=ELMVText(@"Could not refresh SIFAC data. Check the server and try again.",@"SIFAC 자료를 받지 못했습니다. 서버를 확인하고 다시 시도하세요.",@"SIFACデータを取得できません。サーバーを確認して再試行してください。"); break;
            case ELChecking: note=ELMVText(@"Checking SIFAC data…",@"SIFAC 자료 확인 중…",@"SIFACデータを確認中…"); break;
            case ELUnknown: break;
        }
        if (note) message=[message stringByAppendingFormat:@"\n%@",note];
    }
    UIAlertController *menu=originalFactory(type,selector,title,message,style);
    if (client) ELClientPlaceholders(menu);
    if (settings) {
#if defined(SIFAS_STANDALONE)
        __weak UIAlertController *weakEditorMenu=menu;
        [menu addAction:[UIAlertAction actionWithTitle:editorRelay ?
            ELMVText(@"Disconnect 3D MV editor",@"3D MV 편집기 연결 해제",@"3D MVエディターを切断") :
            ELMVText(@"Connect 3D MV editor",@"3D MV 편집기 연결",@"3D MVエディターに接続")
            style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action){
                ELClientAfterAlert(weakEditorMenu,^{ ELMVPair(gamePresenter ?: SIFASMVStandalonePresenter()); },0);
            }]];
#endif
        [menu addAction:[UIAlertAction actionWithTitle:ELMVText(@"MP4 export",@"MP4 내보내기",@"MP4書き出し") style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
            UIViewController *presenter=gamePresenter ?: SIFASMVStandalonePresenter();
            // The export form is a UIView in the game window. UIAlertController
            // dismisses itself; a second dismiss call can omit its completion.
            ElichikaPresentMVExportMenu(presenter);
        }]];
        if (id<SIFASMVDeviceCheckMenu> picker=SIFASMVDeviceCheckMenuProvider()) {
            __weak UIAlertController *weakMenu=menu;
            [menu addAction:[UIAlertAction actionWithTitle:[picker homePreviewTitle] style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) { ELClientAfterAlert(weakMenu,^{ [picker presentHomePreview]; },0); }]];
            if (UIAlertAction *lines=[picker playbackOutlineAction]) [menu addAction:lines];
            if (UIAlertAction *fabric=[picker playbackFabricAction]) [menu addAction:fabric];
            [menu addAction:[UIAlertAction actionWithTitle:[picker stageSlotsTitle] style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) { ELClientAfterAlert(weakMenu,^{ [picker presentStageSlots]; },0); }]];
        }
        if (id<SIFASMVDeviceCheckMenu> check=SIFASMVDeviceCheckMenuProvider())
            [menu addAction:[UIAlertAction actionWithTitle:[check deviceCheckTitle] style:UIAlertActionStyleDefault
                handler:^(__unused UIAlertAction *action) { [check presentDeviceCheck]; }]];
        if (sync) {
            UIAlertAction *refresh=[UIAlertAction actionWithTitle:ELMVText(@"Refresh SIFAC data",@"SIFAC 자료 다시 받기",@"SIFACデータを再取得")
                style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) { [sync refreshSifacData]; }];
            refresh.enabled=status!=ELChecking;
            [menu addAction:refresh];
        }
        if (cornerHold) [menu addAction:[cornerHold cornerHoldActionWithPresenter:^UIViewController *{
            return gamePresenter ?: SIFASMVStandalonePresenter();
        }]];
    }
    return menu;
}
}
__attribute__((constructor)) static void installStandaloneExportMenu() {
    @autoreleasepool {
        Method factory=class_getClassMethod(UIAlertController.class,@selector(alertControllerWithTitle:message:preferredStyle:));
        if (factory) originalFactory=reinterpret_cast<Factory>(method_setImplementation(factory,reinterpret_cast<IMP>(&exportMenu)));
        ELInstallInlineAlerts();
        ELInstallClientActionTexts();
        ELInstallClientAlertSequence();
    }
}

#if defined(SIFAS_STANDALONE) && defined(SIFAS_MV_JP)
// Wait for a real presenter. Never interrupt another alert or choose a server.
static void ELMVExplainServer(unsigned attempts) {
    NSUserDefaults *prefs=NSUserDefaults.standardUserDefaults;
    if ([prefs boolForKey:@"SIFASJPServerHintShown"] ||
        [[prefs stringForKey:@"ServerEndpoint"] stringByTrimmingCharactersInSet:
         NSCharacterSet.whitespaceAndNewlineCharacterSet].length) return;
    if (UIApplication.sharedApplication.applicationState!=UIApplicationStateActive) return;
    UIViewController *presenter=SIFASMVStandalonePresenter();
    if (!presenter.viewIfLoaded.window || presenter.presentedViewController || presenter.isBeingDismissed) {
        if (attempts) dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{
            ELMVExplainServer(attempts-1);
        });
        return;
    }
    UIAlertController *alert=[UIAlertController alertControllerWithTitle:
        ELMVText(@"Connect to a JP server",@"JP 서버 연결",@"JPサーバーに接続")
        message:ELMVText(@"Open Client settings and set Server URL before signing in. Use the address shown by your JP server.",
                         @"로그인 전에 클라이언트 설정에서 ‘서버 주소’를 선택하고 JP 서버에 표시된 주소를 입력하세요.",
                         @"ログインする前にクライアント設定の「サーバーURL」にJPサーバーのアドレスを入力してください。")
        preferredStyle:UIAlertControllerStyleAlert];
    [alert addAction:[UIAlertAction actionWithTitle:ELMVText(@"OK",@"확인",@"OK")
        style:UIAlertActionStyleDefault handler:nil]];
    [presenter presentViewController:alert animated:YES completion:^{
        [prefs setBool:YES forKey:@"SIFASJPServerHintShown"];
    }];
}
__attribute__((constructor)) static void ELMVObserveJPLaunch() {
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidBecomeActiveNotification
        object:nil queue:NSOperationQueue.mainQueue usingBlock:^(__unused NSNotification *note) {
        dispatch_after(dispatch_time(DISPATCH_TIME_NOW,NSEC_PER_SEC),dispatch_get_main_queue(),^{
            ELMVExplainServer(8);
        });
    }];
}
#endif
