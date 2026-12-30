#pragma once
#import <UIKit/UIKit.h>
#import <objc/runtime.h>
#include <cstring>
#include <dlfcn.h>
#include "SIFASMVClientTexts.hpp"
#include "SIFASMVExportLanguage.hpp"
#include "SIFASMVInlineAlert.hpp"

// Shows the alerts of SIFASFeatures.dylib in the language of the app. Only
// alerts and actions that library creates itself are changed, and only their
// visible texts; every handler stays its own.
static inline BOOL ELClientCaller(const void *address) {
    Dl_info info={};
    const char *name=dladdr(address,&info) && info.dli_fname ? std::strrchr(info.dli_fname,'/') : nullptr;
    return name && !std::strcmp(name,"/SIFASFeatures.dylib");
}
static inline NSString *ELClientText(NSString *text) {
    const NSUInteger language=ELMVLanguageIndex();
    if (!text.length || !language) return text;
    NSString *result=@(elichika::clienttexts::translate(text.UTF8String,language).c_str()) ?: text;
    return language==3 && ![result isEqual:text] ? ELMVChineseScript(result) : result;
}
static inline void ELClientPlaceholders(UIAlertController *alert) {
    // The library adds its fields right after it has created the alert.
    dispatch_async(dispatch_get_main_queue(),^{
        for (UITextField *field in alert.textFields) field.placeholder=ELClientText(field.placeholder);
    });
}

using ELClientActionFactory=UIAlertAction *(*)(id,SEL,NSString *,UIAlertActionStyle,void (^)(UIAlertAction *));
static ELClientActionFactory ELClientOriginalAction;
static inline UIAlertAction *ELClientAction(id type,SEL selector,NSString *title,UIAlertActionStyle style,void (^handler)(UIAlertAction *)) {
    if (ELClientCaller(__builtin_return_address(0))) title=ELClientText(title);
    UIAlertAction *action=ELClientOriginalAction(type,selector,title,style,handler);
    if (ELInlineOriginalPresent && action) ELInlineRemember(action,handler);
    return action;
}
static inline void ELInstallClientActionTexts(void) {
    Method action=class_getClassMethod(UIAlertAction.class,@selector(actionWithTitle:style:handler:));
    if (action && !ELClientOriginalAction)
        ELClientOriginalAction=reinterpret_cast<ELClientActionFactory>(method_setImplementation(action,reinterpret_cast<IMP>(&ELClientAction)));
}

// The standalone menu has its own alert factory (SIFASMVStandaloneMenu.mm).
using ELClientAlertFactory=UIAlertController *(*)(id,SEL,NSString *,NSString *,UIAlertControllerStyle);
static ELClientAlertFactory ELClientOriginalAlert;
static inline UIAlertController *ELClientAlert(id type,SEL selector,NSString *title,NSString *message,UIAlertControllerStyle style) {
    if (!ELClientCaller(__builtin_return_address(0))) return ELClientOriginalAlert(type,selector,title,message,style);
    UIAlertController *alert=ELClientOriginalAlert(type,selector,ELClientText(title),ELClientText(message),style);
    ELClientPlaceholders(alert); return alert;
}
static inline void ELInstallClientAlertTexts(void) {
    Method alert=class_getClassMethod(UIAlertController.class,@selector(alertControllerWithTitle:message:preferredStyle:));
    if (alert && !ELClientOriginalAlert)
        ELClientOriginalAlert=reinterpret_cast<ELClientAlertFactory>(method_setImplementation(alert,reinterpret_cast<IMP>(&ELClientAlert)));
}

// SIFASFeatures runs every choice as [alert dismissViewControllerAnimated:YES
// completion:choice], although the alert closes by itself. That is no use for an
// alert that UIKit never presented (SIFASMVInlineAlert.hpp) and too early for
// one that macOS is still closing. On a Mac the choice therefore runs as soon as
// the alert is off the screen.
static inline void ELClientAfterAlert(UIViewController *alert,void (^choice)(void),NSUInteger attempt) {
    dispatch_after(dispatch_time(DISPATCH_TIME_NOW,50*NSEC_PER_MSEC),dispatch_get_main_queue(),^{
        if (!alert.presentingViewController && !alert.viewIfLoaded.window) { choice(); return; }
        // A sheet that has not closed by itself after a second is closed here.
        if (attempt==20) [alert.presentingViewController dismissViewControllerAnimated:NO completion:nil];
        // A choice is never dropped, even if the alert stays.
        if (attempt==80) { NSLog(@"SIFASMVClientMenu: the previous alert stayed open."); choice(); return; }
        ELClientAfterAlert(alert,choice,attempt+1);
    });
}
using ELClientDismissal=void (*)(id,SEL,BOOL,void (^)(void));
static ELClientDismissal ELClientOriginalDismissal;
static inline void ELClientDismiss(UIViewController *alert,SEL selector,BOOL animated,void (^completion)(void)) {
    if (completion && ELClientCaller(__builtin_return_address(0))) ELClientAfterAlert(alert,completion,0);
    else ELClientOriginalDismissal(alert,selector,animated,completion);
}
static inline void ELInstallClientAlertSequence(void) {
    if (ELClientOriginalDismissal || !ELClientRunsOnMac()) return;
    const SEL selector=@selector(dismissViewControllerAnimated:completion:);
    Method dismissal=class_getInstanceMethod(UIAlertController.class,selector);
    if (!dismissal) return;
    ELClientOriginalDismissal=reinterpret_cast<ELClientDismissal>(method_getImplementation(dismissal));
    // UIAlertController may only inherit it; other controllers keep the original.
    if (!class_addMethod(UIAlertController.class,selector,reinterpret_cast<IMP>(&ELClientDismiss),method_getTypeEncoding(dismissal)))
        method_setImplementation(dismissal,reinterpret_cast<IMP>(&ELClientDismiss));
}
