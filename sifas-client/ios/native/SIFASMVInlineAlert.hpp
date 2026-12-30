#pragma once
#import <UIKit/UIKit.h>
#import <objc/runtime.h>

// On a Mac, alerts are drawn inside the game window.
//
// macOS shows a UIAlertController with few buttons as its own alert sheet. In
// PlayCover the game window stayed blocked after any button of such a sheet,
// even one without a handler. Longer alerts, which UIKit draws in the window
// itself, were fine. So on a Mac every alert (not action sheets) presented in
// this process is shown by the view below instead: ours, those of
// SIFASFeatures.dylib and the game's. iPhone and iPad keep UIKit's alerts.
static inline BOOL ELClientRunsOnMac(void) {
    // Asked by name: the standalone library links without the run-time part of @available.
    NSProcessInfo *process=NSProcessInfo.processInfo;
    for (NSString *name in @[@"isiOSAppOnMac",@"isMacCatalystApp"]) {
        const SEL selector=NSSelectorFromString(name);
        if ([process respondsToSelector:selector] &&
            reinterpret_cast<BOOL (*)(id,SEL)>([process methodForSelector:selector])(process,selector)) return YES;
    }
    return NO;
}

// UIAlertAction does not give its handler back, so it is noted when the action
// is made. Without a note (an action made in another way) UIKit shows the alert.
static char ELInlineHandlerKey;
static inline void ELInlineRemember(UIAlertAction *action,void (^handler)(UIAlertAction *)) {
    objc_setAssociatedObject(action,&ELInlineHandlerKey,handler ? (id)[handler copy] : (id)NSNull.null,OBJC_ASSOCIATION_RETAIN);
}

@interface ELInlineAlertView : UIView
@property(nonatomic,strong) UIAlertController *alert;
@property(nonatomic,copy) NSArray<UITextField *> *fields;
@end
@implementation ELInlineAlertView
- (UILabel *)label:(NSString *)text style:(UIFontTextStyle)style stack:(UIStackView *)stack {
    UILabel *label=[UILabel new]; label.text=text; label.font=[UIFont preferredFontForTextStyle:style];
    label.textColor=UIColor.blackColor; label.textAlignment=NSTextAlignmentCenter; label.numberOfLines=0;
    [stack addArrangedSubview:label]; return label;
}
- (instancetype)initWithAlert:(UIAlertController *)alert frame:(CGRect)frame {
    if (!(self=[super initWithFrame:frame])) return nil;
    self.alert=alert; self.accessibilityViewIsModal=YES;
    self.overrideUserInterfaceStyle=UIUserInterfaceStyleLight; // The colours below are fixed.
    self.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    self.backgroundColor=[UIColor.blackColor colorWithAlphaComponent:.45];
    UIScrollView *card=[UIScrollView new]; card.translatesAutoresizingMaskIntoConstraints=NO;
    card.backgroundColor=[UIColor colorWithWhite:.95 alpha:1]; card.layer.cornerRadius=12; card.clipsToBounds=YES;
    [self addSubview:card];
    UIStackView *stack=[UIStackView new]; stack.axis=UILayoutConstraintAxisVertical; stack.spacing=8;
    stack.translatesAutoresizingMaskIntoConstraints=NO; [card addSubview:stack];
    NSLayoutConstraint *width=[card.widthAnchor constraintEqualToAnchor:self.widthAnchor constant:-32]; width.priority=UILayoutPriorityDefaultHigh;
    NSLayoutConstraint *height=[card.heightAnchor constraintEqualToAnchor:stack.heightAnchor constant:32];
    height.priority=UILayoutPriorityDefaultHigh-1; // A long alert scrolls instead of squeezing its texts.
    [NSLayoutConstraint activateConstraints:@[width,height,
        [card.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
        [card.centerYAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.centerYAnchor],
        [card.widthAnchor constraintLessThanOrEqualToConstant:380],
        [card.heightAnchor constraintLessThanOrEqualToAnchor:self.safeAreaLayoutGuide.heightAnchor constant:-32],
        [stack.topAnchor constraintEqualToAnchor:card.contentLayoutGuide.topAnchor constant:16],
        [stack.bottomAnchor constraintEqualToAnchor:card.contentLayoutGuide.bottomAnchor constant:-16],
        [stack.leadingAnchor constraintEqualToAnchor:card.contentLayoutGuide.leadingAnchor constant:16],
        [stack.trailingAnchor constraintEqualToAnchor:card.contentLayoutGuide.trailingAnchor constant:-16],
        [stack.widthAnchor constraintEqualToAnchor:card.frameLayoutGuide.widthAnchor constant:-32]]];
    if (alert.title.length) [self label:alert.title style:UIFontTextStyleHeadline stack:stack];
    if (alert.message.length) [self label:alert.message style:UIFontTextStyleFootnote stack:stack];
    NSMutableArray<UITextField *> *fields=[NSMutableArray array];
    for (UITextField *source in alert.textFields) {
        UITextField *field=[UITextField new]; field.borderStyle=UITextBorderStyleRoundedRect;
        field.backgroundColor=UIColor.whiteColor; field.textColor=UIColor.blackColor;
        field.text=source.text; field.placeholder=source.placeholder; field.secureTextEntry=source.secureTextEntry;
        field.keyboardType=source.keyboardType; field.autocapitalizationType=source.autocapitalizationType;
        field.autocorrectionType=source.autocorrectionType; field.accessibilityLabel=source.placeholder;
        [stack addArrangedSubview:field]; [fields addObject:field];
    }
    self.fields=fields;
    // The library's placeholders are translated right after this turn (ELClientPlaceholders).
    dispatch_async(dispatch_get_main_queue(),^{
        for (NSUInteger index=0;index<fields.count;index++) {
            fields[index].placeholder=alert.textFields[index].placeholder; fields[index].accessibilityLabel=fields[index].placeholder;
        }
    });
    NSInteger index=0;
    for (UIAlertAction *action in alert.actions) {
        UIButton *button=[UIButton buttonWithType:UIButtonTypeSystem]; button.tag=index++;
        [button setTitle:action.title forState:UIControlStateNormal]; button.enabled=action.enabled;
        button.titleLabel.numberOfLines=0; button.titleLabel.textAlignment=NSTextAlignmentCenter;
        button.titleLabel.font=[UIFont preferredFontForTextStyle:action.style==UIAlertActionStyleCancel ? UIFontTextStyleHeadline : UIFontTextStyleBody];
        [button setTitleColor:action.style==UIAlertActionStyleDestructive ? UIColor.systemRedColor : UIColor.systemBlueColor forState:UIControlStateNormal];
        [button setTitleColor:UIColor.grayColor forState:UIControlStateDisabled];
        button.backgroundColor=UIColor.whiteColor; button.layer.cornerRadius=8;
        [button.heightAnchor constraintGreaterThanOrEqualToConstant:40].active=YES;
        [button addTarget:self action:@selector(choose:) forControlEvents:UIControlEventTouchUpInside];
        [stack addArrangedSubview:button];
    }
    return self;
}
- (void)choose:(UIButton *)sender {
    // SIFASFeatures' handlers hold their alert weakly: it has to outlive them.
    __attribute__((objc_precise_lifetime)) UIAlertController *alert=self.alert;
    if (!alert || sender.tag<0 || sender.tag>=(NSInteger)alert.actions.count) return;
    UIAlertAction *action=alert.actions[(NSUInteger)sender.tag];
    // Handlers read what was typed from the alert's own fields.
    NSArray<UITextField *> *targets=alert.textFields;
    for (NSUInteger index=0;index<self.fields.count && index<targets.count;index++) targets[index].text=self.fields[index].text;
    id handler=objc_getAssociatedObject(action,&ELInlineHandlerKey);
    self.alert=nil; [self endEditing:YES]; [self removeFromSuperview];
    if (handler && handler!=NSNull.null) ((void (^)(UIAlertAction *))handler)(action);
}
@end

static inline BOOL ELInlineShow(UIAlertController *alert,UIViewController *presenter) {
    UIWindow *window=presenter.viewIfLoaded.window;
    if (!window || !alert.actions.count) return NO;
    for (UIAlertAction *action in alert.actions) if (!objc_getAssociatedObject(action,&ELInlineHandlerKey)) return NO;
    for (UIView *view in window.subviews)
        if ([view isKindOfClass:ELInlineAlertView.class] && ((ELInlineAlertView *)view).alert==alert) return YES;
    ELInlineAlertView *view=[[ELInlineAlertView alloc] initWithAlert:alert frame:window.bounds];
    [window addSubview:view];
    [view.fields.firstObject becomeFirstResponder];
    return YES;
}

using ELInlinePresent=void (*)(id,SEL,UIViewController *,BOOL,void (^)(void));
static ELInlinePresent ELInlineOriginalPresent;
static inline void ELInlinePresentController(UIViewController *presenter,SEL selector,UIViewController *shown,BOOL animated,void (^completion)(void)) {
    if ([shown isKindOfClass:UIAlertController.class] && NSThread.isMainThread &&
        ((UIAlertController *)shown).preferredStyle==UIAlertControllerStyleAlert &&
        ELInlineShow((UIAlertController *)shown,presenter)) {
        if (completion) dispatch_async(dispatch_get_main_queue(),completion);
        return;
    }
    ELInlineOriginalPresent(presenter,selector,shown,animated,completion);
}
static inline void ELInstallInlineAlerts(void) {
    if (ELInlineOriginalPresent || !ELClientRunsOnMac()) return;
    Method present=class_getInstanceMethod(UIViewController.class,@selector(presentViewController:animated:completion:));
    if (present) ELInlineOriginalPresent=reinterpret_cast<ELInlinePresent>(
        method_setImplementation(present,reinterpret_cast<IMP>(&ELInlinePresentController)));
}
