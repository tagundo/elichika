// Adjustable upper-right corner hold for the unchanged SIFASFeatures.dylib.
//
// SIFASFeatures.dylib has no source in this repository. Its "Client settings"
// shortcut, read from the pinned binary of the GL game (LC_UUID 4C4C4462-5555-3144-A110-
// CB94F1BA04B0, __TEXT,__text at 0x4000, 0xb360 bytes):
//  - -[SIFASFeatures poll:] (0x4024, an NSTimer every 0.5 s) creates one
//    UILongPressGestureRecognizer (target self, action showSettingsShortcut:,
//    delegate self) and calls setMinimumPressDuration: with the immediate 2.0
//    (fmov d0,#2.0 at 0x4140). Only that first poll sets the duration; later
//    polls just move the recognizer to the current root view.
//  - gestureRecognizer:shouldReceiveTouch: (0x51ec) and
//    gestureRecognizerShouldBegin: (0x5590) test the same conditions: that
//    recognizer, the settings button hidden (SIFASShowSettingsButton), the
//    recognizer on the active window's root view, nothing presented there, and
//    the location inside the static C function _settingsShortcutContains
//    (0x533c; the rectangle is described in SIFASMVCornerHold.hpp).
//    -showSettingsShortcut: re-checks gestureRecognizerShouldBegin: on Began.
//  - The menu hint passes the same 2.0 to "%.0f seconds".
// Nothing here writes SIFASFeatures memory. The two delegate methods are
// replaced through the Objective-C runtime, and only when the loaded image's
// __text is byte-identical to the pinned file and both methods still point at
// its code. -[SIFASFeatures poll:] stays untouched; the FOV adapter pins it.
// The library of the JP game (LC_UUID 4C4C4479-5555-3144-A1A4-3D05C619F78C) is
// another build of the same code: its menu lacks the build number, and nothing
// else in it differs (ios/build/region_pins.py compares every function).
#import "SIFASMVCornerHold.h"
#if defined(SIFAS_STANDALONE)
#import "SIFASMVStandaloneAdapter.h"
#import <CoreFoundation/CoreFoundation.h>
#import <objc/runtime.h>
#include "SIFASMVCornerHold.hpp"
#include "SIFASMVRegion.h"
#include "SIFASMVExportLanguage.hpp"
#include <cstddef>
#include <cstdint>
#include <cstring>
#include <iterator>
#include <mach-o/dyld.h>
#include <mach-o/getsect.h>
#include <mach-o/loader.h>

namespace {
namespace rules = elichika::corner;

constexpr uint8_t featureUUID[] = {SIFAS_FEATURE_UUID};

// A missing, non-numeric or unlisted value keeps the original behaviour.
NSString *const pointsKey = @"SIFASCornerHoldPoints";
NSString *const millisecondsKey = @"SIFASCornerHoldMilliseconds";

using ShouldReceive = BOOL (*)(id, SEL, UIGestureRecognizer *, UITouch *);
using ShouldBegin = BOOL (*)(id, SEL, UIGestureRecognizer *);
ShouldReceive originalShouldReceive;
ShouldBegin originalShouldBegin;
const char *installFailure = "corner.not-installed";

template <size_t count>
long savedChoice(NSString *key, const long (&choices)[count]) {
    id value = [NSUserDefaults.standardUserDefaults objectForKey:key];
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID()) return 0;
    return rules::validChoice([value doubleValue], choices);
}
// 0 means the original 90 x 44 pt area.
long savedPoints() { return savedChoice(pointsKey, rules::pointChoices); }
long savedMilliseconds() {
    const long value = savedChoice(millisecondsKey, rules::millisecondChoices);
    return value ? value : rules::originalMilliseconds;
}
void storeChoice(NSString *key, long value, long defaultValue) {
    NSUserDefaults *defaults = NSUserDefaults.standardUserDefaults;
    if (value == defaultValue) [defaults removeObjectForKey:key];
    else [defaults setInteger:value forKey:key];
}

rules::Rect bounds(UIView *view) {
    const CGRect value = view.bounds;
    return {value.origin.x, value.origin.y, value.size.width, value.size.height};
}
rules::Insets safeArea(UIView *view) {
    const UIEdgeInsets value = view.safeAreaInsets;
    return {value.top, value.right};
}
CGPoint originalAreaCentre(UIView *view) {
    if (!view) return CGPointMake(NAN, NAN);
    const rules::Point centre = rules::originalAreaCentre(bounds(view), safeArea(view));
    return CGPointMake(centre.x, centre.y);
}
bool insideCorner(UIView *view, CGPoint point, long edge) {
    return view && rules::insideCorner(bounds(view), safeArea(view), {point.x, point.y}, double(edge));
}
}

// Stands in for the touch when the pinned filter is asked about everything
// except geometry. -locationInView: is the only message that code sends to
// its touch (0x5318); anything else goes to the real touch.
@interface SIFASMVCornerProbeTouch : NSObject
- (instancetype)initWithTouch:(UITouch *)touch;
@end
@implementation SIFASMVCornerProbeTouch {
    UITouch *_touch;
}
- (instancetype)initWithTouch:(UITouch *)touch {
    if ((self = [super init])) _touch = touch;
    return self;
}
- (CGPoint)locationInView:(UIView *)view {
    return originalAreaCentre(view);
}
- (id)forwardingTargetForSelector:(SEL)selector {
    (void)selector;
    return _touch;
}
@end

namespace {
// The recognizer starts its timer after the delegate accepts the touch, so a
// duration set here applies to that touch.
void applyDuration(id features, UIGestureRecognizer *recognizer) {
    if (![recognizer isKindOfClass:UILongPressGestureRecognizer.class] || recognizer.delegate != features) return;
    UILongPressGestureRecognizer *press = (UILongPressGestureRecognizer *)recognizer;
    const NSTimeInterval wanted = savedMilliseconds() / 1000.0;
    if (press.minimumPressDuration != wanted) press.minimumPressDuration = wanted;
}

// The pinned filter's answer at a point inside its own area: every condition
// except the location stays SIFASFeatures' own.
BOOL originalConditions(id features, UIGestureRecognizer *recognizer, UITouch *touch) {
    SIFASMVCornerProbeTouch *probe = [[SIFASMVCornerProbeTouch alloc] initWithTouch:touch];
    return originalShouldReceive(features, @selector(gestureRecognizer:shouldReceiveTouch:), recognizer,
                                 (UITouch *)probe);
}

BOOL cornerShouldReceive(id features, SEL selector, UIGestureRecognizer *recognizer, UITouch *touch) {
    applyDuration(features, recognizer);
    const long edge = savedPoints();
    if (!edge || !touch) return originalShouldReceive(features, selector, recognizer, touch);
    if (!originalConditions(features, recognizer, touch)) return NO;
    UIView *view = recognizer.view;
    return insideCorner(view, [touch locationInView:view], edge);
}

BOOL cornerShouldBegin(id features, SEL selector, UIGestureRecognizer *recognizer) {
    const long edge = savedPoints();
    if (!edge) return originalShouldBegin(features, selector, recognizer);
    if (!originalConditions(features, recognizer, nil)) return NO;
    UIView *view = recognizer.view;
    return insideCorner(view, [recognizer locationInView:view], edge);
}

bool hasFeatureUUID(const mach_header_64 *header) {
    if (!header || header->magic != MH_MAGIC_64 || header->cputype != CPU_TYPE_ARM64 ||
        header->filetype != MH_DYLIB || header->ncmds > 128 ||
        header->sizeofcmds > 8192 - sizeof(*header)) return false;
    const uint8_t *cursor = reinterpret_cast<const uint8_t *>(header + 1);
    const uint8_t *end = cursor + header->sizeofcmds;
    bool matched = false;
    for (uint32_t index = 0; index < header->ncmds; ++index) {
        if (size_t(end - cursor) < sizeof(load_command)) return false;
        const auto *command = reinterpret_cast<const load_command *>(cursor);
        if (command->cmdsize < sizeof(*command) || command->cmdsize % 8 ||
            command->cmdsize > size_t(end - cursor)) return false;
        if (command->cmd == LC_UUID) {
            if (matched || command->cmdsize != sizeof(uuid_command) ||
                std::memcmp(reinterpret_cast<const uuid_command *>(command)->uuid, featureUUID, 16)) return false;
            matched = true;
        }
        cursor += command->cmdsize;
    }
    return cursor == end && matched;
}

uint64_t fnv1a(const uint8_t *bytes, size_t size) {
    uint64_t hash = 0xcbf29ce484222325ULL;
    for (size_t index = 0; index < size; ++index) {
        hash ^= bytes[index];
        hash *= 0x100000001b3ULL;
    }
    return hash;
}

const char *checkFeatures(Method receive, Method begin) {
    if (!receive || !begin) return "corner.feature-methods";
    const uint32_t images = _dyld_image_count();
    for (uint32_t index = 1; index < images; ++index) {
        const auto *header = reinterpret_cast<const mach_header_64 *>(_dyld_get_image_header(index));
        if (!hasFeatureUUID(header)) continue;
        const auto *text = getsectbynamefromheader_64(header, "__TEXT", "__text");
        const uintptr_t slide = _dyld_get_image_vmaddr_slide(index);
        if (!text || text->addr != kFeatureTextAddress || text->size != kFeatureTextSize ||
            fnv1a(reinterpret_cast<const uint8_t *>(slide + text->addr), text->size) != kFeatureTextFNV1a)
            return "corner.feature-code";
        if (reinterpret_cast<uintptr_t>(method_getImplementation(receive)) != slide + kFeatureShouldReceiveTouch ||
            reinterpret_cast<uintptr_t>(method_getImplementation(begin)) != slide + kFeatureShouldBegin)
            return "corner.feature-hooked";
        return nullptr;
    }
    return "corner.feature-library";
}

void installCornerHold() {
    if (originalShouldReceive) return;
    Class features = objc_getClass("SIFASFeatures");
    if (!features) {
        installFailure = "corner.feature-class";
        return;
    }
    Method receive = class_getInstanceMethod(features, @selector(gestureRecognizer:shouldReceiveTouch:));
    Method begin = class_getInstanceMethod(features, @selector(gestureRecognizerShouldBegin:));
    if (const char *failure = checkFeatures(receive, begin)) {
        installFailure = failure;
        return;
    }
    // Both originals are known before either replacement can run.
    originalShouldBegin = reinterpret_cast<ShouldBegin>(method_getImplementation(begin));
    originalShouldReceive = reinterpret_cast<ShouldReceive>(method_getImplementation(receive));
    method_setImplementation(receive, reinterpret_cast<IMP>(&cornerShouldReceive));
    method_setImplementation(begin, reinterpret_cast<IMP>(&cornerShouldBegin));
    installFailure = nullptr;
}

// The recognizer already on screen, so a new duration applies without waiting
// for the next touch.
void applySavedDurationNow() {
    Class features = objc_getClass("SIFASFeatures");
    if (!features || !originalShouldReceive) return;
    const NSTimeInterval wanted = savedMilliseconds() / 1000.0;
    for (UIWindow *window in UIApplication.sharedApplication.windows)
        for (UIGestureRecognizer *recognizer in window.rootViewController.viewIfLoaded.gestureRecognizers)
            if ([recognizer isKindOfClass:UILongPressGestureRecognizer.class] &&
                [recognizer.delegate isKindOfClass:features])
                ((UILongPressGestureRecognizer *)recognizer).minimumPressDuration = wanted;
}

NSString *text(NSString *english, NSString *korean, NSString *japanese) {
    return ELMVText(english, korean, japanese);
}
}

// One view inside the game window, like the MP4 export panel. This used to be a
// chain of alerts. macOS shows a short UIAlertController as its own alert sheet,
// and choosing anything there left the PlayCover game window blocked.
@interface SIFASMVCornerHoldPanel : UIView
@end
static __weak SIFASMVCornerHoldPanel *cornerHoldPanel;
@implementation SIFASMVCornerHoldPanel {
    UISegmentedControl *_area, *_time;
    UIView *_marked;
}
- (UILabel *)label:(NSString *)value style:(UIFontTextStyle)style stack:(UIStackView *)stack {
    UILabel *label = [UILabel new];
    label.text = value;
    label.font = [UIFont preferredFontForTextStyle:style];
    label.textColor = UIColor.whiteColor;
    label.numberOfLines = 0;
    [stack addArrangedSubview:label];
    return label;
}
- (UISegmentedControl *)choices:(NSArray<NSString *> *)titles action:(SEL)action stack:(UIStackView *)stack {
    UISegmentedControl *control = [[UISegmentedControl alloc] initWithItems:titles];
    control.backgroundColor = UIColor.whiteColor;
    control.apportionsSegmentWidthsByContent = YES;
    [control addTarget:self action:action forControlEvents:UIControlEventValueChanged];
    [stack addArrangedSubview:control];
    return control;
}
- (void)button:(NSString *)title action:(SEL)action stack:(UIStackView *)stack {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeSystem];
    [button setTitle:title forState:UIControlStateNormal];
    button.backgroundColor = UIColor.whiteColor;
    button.layer.cornerRadius = 5;
    [button addTarget:self action:action forControlEvents:UIControlEventTouchUpInside];
    [button.heightAnchor constraintGreaterThanOrEqualToConstant:44].active = YES;
    [stack addArrangedSubview:button];
}
- (instancetype)initWithFrame:(CGRect)frame {
    if (!(self = [super initWithFrame:frame])) return nil;
    self.autoresizingMask = UIViewAutoresizingFlexibleWidth | UIViewAutoresizingFlexibleHeight;
    self.backgroundColor = [UIColor.blackColor colorWithAlphaComponent:.88];
    self.accessibilityViewIsModal = YES;
    self.overrideUserInterfaceStyle = UIUserInterfaceStyleLight; // The colours below are fixed.
    UIScrollView *scroll = [UIScrollView new];
    scroll.translatesAutoresizingMaskIntoConstraints = NO;
    [self addSubview:scroll];
    UIStackView *stack = [UIStackView new];
    stack.axis = UILayoutConstraintAxisVertical;
    stack.spacing = 12;
    stack.translatesAutoresizingMaskIntoConstraints = NO;
    [scroll addSubview:stack];
    NSLayoutConstraint *width = [scroll.widthAnchor constraintEqualToAnchor:self.widthAnchor constant:-32];
    width.priority = UILayoutPriorityDefaultHigh;
    // Below the marked corner while the window is tall enough.
    NSLayoutConstraint *top = [scroll.topAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.topAnchor constant:176];
    top.priority = UILayoutPriorityDefaultLow;
    NSLayoutConstraint *height = [scroll.heightAnchor constraintEqualToAnchor:stack.heightAnchor];
    height.priority = UILayoutPriorityDefaultHigh - 1; // Scroll rather than squeeze the texts.
    [NSLayoutConstraint activateConstraints:@[
        top, height, width,
        [scroll.topAnchor constraintGreaterThanOrEqualToAnchor:self.safeAreaLayoutGuide.topAnchor constant:16],
        [scroll.bottomAnchor constraintLessThanOrEqualToAnchor:self.safeAreaLayoutGuide.bottomAnchor constant:-16],
        [scroll.centerXAnchor constraintEqualToAnchor:self.centerXAnchor],
        [scroll.widthAnchor constraintLessThanOrEqualToConstant:480],
        [stack.topAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.topAnchor],
        [stack.bottomAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.bottomAnchor],
        [stack.leadingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.leadingAnchor],
        [stack.trailingAnchor constraintEqualToAnchor:scroll.contentLayoutGuide.trailingAnchor],
        [stack.widthAnchor constraintEqualToAnchor:scroll.frameLayoutGuide.widthAnchor]]];

    [self label:text(@"Corner hold", @"오른쪽 위 길게 누르기", @"右上の長押し") style:UIFontTextStyleHeadline stack:stack];
    if (originalShouldReceive) {
        [self label:text(@"While the settings button is hidden, hold the marked area for the chosen time to open Client settings.",
                         @"설정 버튼을 숨긴 동안 표시된 영역을 선택한 시간만큼 누르고 있으면 클라이언트 설정이 열립니다.",
                         @"設定ボタンを非表示にしている間、表示された範囲を選んだ時間だけ長押しすると、クライアント設定が開きます。")
              style:UIFontTextStyleBody stack:stack];
        NSMutableArray<NSString *> *areas = [NSMutableArray arrayWithObject:[NSString stringWithFormat:@"%ld × %ld",
            long(rules::originalWidth), long(rules::originalHeight)]];
        for (long points : rules::pointChoices) [areas addObject:[NSString stringWithFormat:@"%ld", points]];
        [self label:text(@"Area size (pt)", @"영역 크기 (pt)", @"範囲の大きさ (pt)") style:UIFontTextStyleBody stack:stack];
        _area = [self choices:areas action:@selector(chooseArea) stack:stack];
        NSMutableArray<NSString *> *times = [NSMutableArray array];
        for (long milliseconds : rules::millisecondChoices) [times addObject:@(rules::seconds(milliseconds).c_str())];
        [self label:text(@"Hold time (seconds)", @"누르는 시간 (초)", @"長押し時間 (秒)") style:UIFontTextStyleBody stack:stack];
        _time = [self choices:times action:@selector(chooseTime) stack:stack];
        [self label:text(@"Default: 90 × 44 pt, 2 seconds", @"기본값: 90 × 44 pt, 2초", @"標準: 90 × 44 pt、2秒")
              style:UIFontTextStyleFootnote stack:stack];
        [self button:text(@"Restore defaults", @"기본값으로 되돌리기", @"初期設定に戻す") action:@selector(restore) stack:stack];
        _marked = [UIView new];
        _marked.userInteractionEnabled = NO;
        _marked.backgroundColor = [UIColor.systemPinkColor colorWithAlphaComponent:.45];
        _marked.layer.borderColor = UIColor.whiteColor.CGColor;
        _marked.layer.borderWidth = 1;
        [self addSubview:_marked];
        [self refresh];
    } else {
        [self label:[NSString stringWithFormat:text(
            @"This build cannot change the corner hold because the loaded SIFASFeatures.dylib is not the verified version (%@). The hold stays 2 seconds on the original area.",
            @"불러온 SIFASFeatures.dylib가 확인된 버전이 아니어서 이 빌드에서는 길게 누르기를 바꿀 수 없습니다(%@). 원래 영역에서 2초 그대로 동작합니다.",
            @"読み込まれたSIFASFeatures.dylibが確認済みの版ではないため、このビルドでは長押しを変更できません（%@）。元の範囲で2秒のまま動作します。"),
            @(installFailure ?: "corner.not-installed")] style:UIFontTextStyleBody stack:stack];
    }
    [self button:text(@"Done", @"완료", @"完了") action:@selector(removeFromSuperview) stack:stack];
    return self;
}
- (void)layoutSubviews {
    [super layoutSubviews];
    const rules::Rect area = rules::holdArea(bounds(self), safeArea(self), savedPoints());
    _marked.frame = CGRectMake(area.x, area.y, area.width, area.height);
}
- (void)refresh {
    const long points = savedPoints(), milliseconds = savedMilliseconds();
    _area.selectedSegmentIndex = 0;
    NSInteger index = 1;
    for (long choice : rules::pointChoices) {
        if (choice == points) _area.selectedSegmentIndex = index;
        ++index;
    }
    index = 0;
    for (long choice : rules::millisecondChoices) {
        if (choice == milliseconds) _time.selectedSegmentIndex = index;
        ++index;
    }
    [self setNeedsLayout];
}
- (void)chooseArea {
    const NSInteger index = _area.selectedSegmentIndex;
    if (index < 0 || index > NSInteger(std::size(rules::pointChoices))) return;
    storeChoice(pointsKey, index ? rules::pointChoices[index - 1] : 0, 0);
    [self refresh];
}
- (void)chooseTime {
    const NSInteger index = _time.selectedSegmentIndex;
    if (index < 0 || index >= NSInteger(std::size(rules::millisecondChoices))) return;
    storeChoice(millisecondsKey, rules::millisecondChoices[index], rules::originalMilliseconds);
    applySavedDurationNow();
    [self refresh];
}
- (void)restore {
    storeChoice(pointsKey, 0, 0);
    storeChoice(millisecondsKey, rules::originalMilliseconds, rules::originalMilliseconds);
    applySavedDurationNow();
    [self refresh];
}
@end

namespace {
using Presenter = UIViewController * _Nullable (^)(void);
void showCornerHold(Presenter presenter) {
    UIViewController *game = presenter ? presenter() : nil;
    UIWindow *window = game.viewIfLoaded.window ?: SIFASMVStandalonePresenter().viewIfLoaded.window;
    if (!window) return;
    [cornerHoldPanel removeFromSuperview];
    SIFASMVCornerHoldPanel *panel = [[SIFASMVCornerHoldPanel alloc] initWithFrame:window.bounds];
    [window addSubview:panel];
    cornerHoldPanel = panel;
}
}

@interface SIFASMVCornerHold : NSObject
@end
@implementation SIFASMVCornerHold
+ (BOOL)isCornerHoldSettingsMenu:(NSString *)message {
    return rules::isSettingsMenu(message.UTF8String);
}
// SIFASFeatures' hint is English; the menu translates the whole message after this.
+ (NSString *)cornerHoldSettingsMessage:(NSString *)message {
    NSString *fixed = @(rules::hintPhrase(0, rules::originalMilliseconds).c_str());
    const NSRange range = message && originalShouldReceive ? [message rangeOfString:fixed] : NSMakeRange(NSNotFound, 0);
    if (range.location == NSNotFound) return message;
    NSString *phrase = @(rules::hintPhrase(savedPoints(), savedMilliseconds()).c_str());
    return [message stringByReplacingCharactersInRange:range withString:phrase];
}
+ (UIAlertAction *)cornerHoldActionWithPresenter:(UIViewController * _Nullable (^)(void))presenter {
    Presenter owner = [presenter copy];
    return [UIAlertAction actionWithTitle:text(@"Corner hold…", @"오른쪽 위 길게 누르기…", @"右上の長押し…")
                                    style:UIAlertActionStyleDefault handler:^(__unused UIAlertAction *action) {
        showCornerHold(owner);
    }];
}
@end

__attribute__((constructor)) static void installStandaloneCornerHold() {
    @autoreleasepool {
        installCornerHold();
        // SIFASFeatures loads first; one later attempt covers an unexpected order.
        if (!originalShouldReceive) dispatch_async(dispatch_get_main_queue(), ^{
            installCornerHold();
            if (!originalShouldReceive) NSLog(@"SIFASMVCornerHold: corner hold settings unavailable (%s)", installFailure);
        });
    }
}
#endif
