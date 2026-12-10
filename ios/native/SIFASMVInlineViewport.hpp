#pragma once

#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <objc/message.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include "SIFASMVInlineViewportGeometry.hpp"

namespace elichika {
class InlineMVViewport final {
    __weak UIView *surface_ = nil;
    __weak UIWindow *editorWindow_ = nil;
    __weak WKWebView *web_ = nil;
    NSArray<UIView *> *transparentViews_ = nil;
    NSMutableArray *savedBackgrounds_ = nil;
    NSMutableArray<NSNumber *> *savedOpaque_ = nil;
    UIColor *savedUnderPageBackground_ = nil;
    CALayer *backdrop_ = nil;
    NSString *session_ = nil;
    CGPoint originalCenter_{};
    CGPoint viewportCenter_{};
    CGAffineTransform viewportTransform_{};

    UIView *originalSurface(id controller, UIWindow *game, UIWindow *editor) const {
        if (!controller || !game || !editor || game == editor || game.hidden || editor.hidden ||
            game.windowScene != editor.windowScene || !game.screen || game.screen != editor.screen ||
            (!game.windowScene && !CGRectEqualToRect(game.frame, editor.frame)) ||
            game.windowLevel >= editor.windowLevel || game.rootViewController.presentedViewController ||
            editor.rootViewController.presentedViewController) return nil;

        SEL getter = NSSelectorFromString(@"unityView");
        Method method = class_getInstanceMethod([controller class], getter);
        if (!method || method_getNumberOfArguments(method) != 2) return nil;

        char type[32]{};
        method_getReturnType(method, type, sizeof(type));
        IMP implementation = method_getImplementation(method);
        Dl_info owner{};
        if (type[0] != '@' || !implementation || !dladdr((const void *)implementation, &owner) ||
            owner.dli_fbase != _dyld_get_image_header(0)) return nil;

        id value = ((id (*)(id, SEL))implementation)(controller, getter);
        Class unityView = NSClassFromString(@"UnityView");
        if (!unityView || ![value isKindOfClass:unityView] || ![value isKindOfClass:UIView.class]) return nil;

        UIView *surface = value;
        if (surface.window != game || surface.hidden || !surface.superview ||
            (!CGAffineTransformIsIdentity(surface.transform) &&
                (surface != surface_ || !CGAffineTransformEqualToTransform(surface.transform, viewportTransform_))))
            return nil;
        return surface;
    }

    static bool number(id value, double &result) {
        if (![value isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID())
            return false;
        result = [value doubleValue];
        return std::isfinite(result) && std::abs(result) <= 32768;
    }

    // Gate the public WebKit property by its selectors on both Apple SDK builds
    // and the iOS 13 standalone cross-link, which has no availability runtime.
    static bool supportsUnderPageBackground(WKWebView *web) {
        return [web respondsToSelector:sel_registerName("underPageBackgroundColor")] &&
            [web respondsToSelector:sel_registerName("setUnderPageBackgroundColor:")];
    }

    static UIColor *underPageBackground(WKWebView *web) {
        SEL getter = sel_registerName("underPageBackgroundColor");
        if (![web respondsToSelector:getter]) return nil;
        using GetColor = UIColor *(*)(WKWebView *, SEL);
        return reinterpret_cast<GetColor>(objc_msgSend)(web, getter);
    }

    static void setUnderPageBackground(WKWebView *web, UIColor *color) {
        SEL setter = sel_registerName("setUnderPageBackgroundColor:");
        if (![web respondsToSelector:setter]) return;
        using SetColor = void (*)(WKWebView *, SEL, UIColor *);
        reinterpret_cast<SetColor>(objc_msgSend)(web, setter, color);
    }

    static NSArray<UIView *> *transparencyChain(UIWindow *editor, WKWebView *web) {
        UIView *root = editor.rootViewController.viewIfLoaded;
        if (!root || web.window != editor || ![web isDescendantOfView:root] || !supportsUnderPageBackground(web)) return nil;
        UIScrollView *scroll = web.scrollView;
        if (!scroll || scroll.hidden || scroll.alpha != 1 || scroll.layer.mask) return nil;
        NSMutableArray<UIView *> *views = [NSMutableArray array];
        for (UIView *view = web; view; view = view.superview) {
            if (view.hidden || view.alpha != 1 || view.layer.mask) return nil;
            [views addObject:view];
            if (view == editor) {
                // WKWebView can change its scroll view's appearance when its own opacity changes.
                [views addObject:scroll];
                return views;
            }
        }
        return nil;
    }

    static CGFloat colorAlpha(CGColorRef color) { return color ? CGColorGetAlpha(color) : -1.; }
    static bool clearColor(UIColor *color) { return colorAlpha(color.CGColor) == 0; }

    static bool clearViewBackground(UIView *view) {
        UIColor *color = view.backgroundColor;
        CGColorRef layerColor = view.layer.backgroundColor;
        return (!color || clearColor(color)) && (!layerColor || CGColorGetAlpha(layerColor) == 0);
    }

    NSString *attachmentFailure() const {
        UIView *surface = surface_;
        UIWindow *editor = editorWindow_;
        WKWebView *web = web_;
        if (!backdrop_ || backdrop_.superlayer != editor.layer) return @"backdrop ownership";
        if (!surface.window) return @"Unity window";
        if (!CGPointEqualToPoint(surface.center, viewportCenter_)) return @"Unity center";
        if (!CGAffineTransformEqualToTransform(surface.transform, viewportTransform_)) return @"Unity transform";
        if (![transparentViews_ isEqualToArray:transparencyChain(editor, web)]) return @"WebKit view hierarchy";
        for (UIView *view in transparentViews_) {
            if (view.opaque || !clearViewBackground(view)) {
                return [NSString stringWithFormat:@"%@ opacity=%d background_alpha=%g layer_alpha=%g",
                    NSStringFromClass(view.class), view.opaque, colorAlpha(view.backgroundColor.CGColor),
                    colorAlpha(view.layer.backgroundColor)];
            }
        }
        UIColor *underPage = underPageBackground(web);
        if (!clearColor(underPage))
            return [NSString stringWithFormat:@"WebKit under-page background_alpha=%g", colorAlpha(underPage.CGColor)];
        return nil;
    }

    void setBackdrop(CGRect bounds, CGRect opening, NSUInteger start, UIColor *color) {
        CGRect bands[] = {
            CGRectMake(CGRectGetMinX(bounds), CGRectGetMinY(bounds), bounds.size.width,
                CGRectGetMinY(opening) - CGRectGetMinY(bounds)),
            CGRectMake(CGRectGetMinX(bounds), CGRectGetMaxY(opening), bounds.size.width,
                CGRectGetMaxY(bounds) - CGRectGetMaxY(opening)),
            CGRectMake(CGRectGetMinX(bounds), CGRectGetMinY(opening),
                CGRectGetMinX(opening) - CGRectGetMinX(bounds), opening.size.height),
            CGRectMake(CGRectGetMaxX(opening), CGRectGetMinY(opening),
                CGRectGetMaxX(bounds) - CGRectGetMaxX(opening), opening.size.height),
        };
        for (NSUInteger index = 0; index < 4; ++index) {
            CALayer *band = backdrop_.sublayers[start + index];
            band.frame = CGRectIsEmpty(bands[index]) ? CGRectZero : bands[index];
            band.backgroundColor = color.CGColor;
        }
    }

public:
    InlineMVViewport() = default;
    InlineMVViewport(const InlineMVViewport &) = delete;
    InlineMVViewport &operator=(const InlineMVViewport &) = delete;
    ~InlineMVViewport() { if ([NSThread isMainThread]) restore(); }

    NSString *session() const { return session_; }
    bool attached() const { return attachmentFailure() == nil; }

    bool supported(id controller, UIWindow *game, UIWindow *editor, WKWebView *web) const {
        return [NSThread isMainThread] && transparencyChain(editor, web) && originalSurface(controller, game, editor);
    }

    void restore() {
        if (!backdrop_) return;
        UIView *surface = surface_;
        WKWebView *web = web_;
        [UIView performWithoutAnimation:^{
            if (surface && CGAffineTransformEqualToTransform(surface.transform, viewportTransform_))
                surface.transform = CGAffineTransformIdentity;
            if (surface && CGPointEqualToPoint(surface.center, viewportCenter_))
                surface.center = originalCenter_;
        }];
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        // Capture ownership before restoring WKWebView opacity, which may
        // update the scroll view's color for the original page.
        NSMutableArray<NSNumber *> *ownedBackgrounds = [NSMutableArray arrayWithCapacity:transparentViews_.count];
        for (UIView *view in transparentViews_) [ownedBackgrounds addObject:@(clearViewBackground(view))];
        if (clearColor(underPageBackground(web))) setUnderPageBackground(web, savedUnderPageBackground_);
        for (NSUInteger index = 0; index < transparentViews_.count; ++index) {
            UIView *view = transparentViews_[index];
            id background = savedBackgrounds_[index];
            if (!view.opaque) view.opaque = savedOpaque_[index].boolValue;
            if (ownedBackgrounds[index].boolValue)
                view.backgroundColor = background == NSNull.null ? nil : background;
        }
        [backdrop_ removeFromSuperlayer];
        [CATransaction commit];
        surface_ = nil;
        editorWindow_ = nil;
        web_ = nil;
        transparentViews_ = nil;
        savedBackgrounds_ = nil;
        savedOpaque_ = nil;
        savedUnderPageBackground_ = nil;
        backdrop_ = nil;
        session_ = nil;
    }

    bool update(id controller, UIWindow *game, UIWindow *editor, WKWebView *web, NSString *session, id viewport,
                NSString **failure = nullptr) {
        if (failure) *failure = nil;
        const auto reject = [failure](NSString *reason) {
            if (failure) *failure = reason;
            return false;
        };
        if (![NSThread isMainThread] || ![session isKindOfClass:NSString.class] || !session.length ||
            ![viewport isKindOfClass:NSDictionary.class]) return reject(@"viewport request");

        id visible = viewport[@"visible"];
        if (![visible isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)visible) != CFBooleanGetTypeID())
            return reject(@"viewport visibility");
        if (![visible boolValue]) {
            if ([session isEqual:session_]) restore();
            return true;
        }
        id composited = viewport[@"composited"];
        if (![composited isKindOfClass:NSNumber.class] ||
            CFGetTypeID((__bridge CFTypeRef)composited) != CFBooleanGetTypeID() || ![composited boolValue])
            return reject(@"compositing handshake");
        if (session_ && ![session isEqual:session_]) restore();

        UIView *surface = originalSurface(controller, game, editor);
        NSArray<UIView *> *views = transparencyChain(editor, web);
        if (!surface) return reject(@"Unity surface");
        if (!views) return reject(@"WebKit view hierarchy or color selectors");
        PreviewRect css;
        PreviewSize visual;
        if (!number(viewport[@"x"], css.x) || !number(viewport[@"y"], css.y) ||
            !number(viewport[@"width"], css.width) || !number(viewport[@"height"], css.height) ||
            !number(viewport[@"viewportWidth"], visual.width) || !number(viewport[@"viewportHeight"], visual.height))
            return reject(@"viewport geometry");
        CGRect webBounds = web.bounds;
        const PreviewRect mapped = mapPreviewSlot(css, visual, {webBounds.origin.x, webBounds.origin.y,
            webBounds.size.width, webBounds.size.height});
        if (!validPreviewRect(mapped)) return reject(@"viewport mapping");
        CGRect nativeRect = CGRectIntersection(editor.bounds,
            [web convertRect:CGRectMake(mapped.x, mapped.y, mapped.width, mapped.height) toView:editor]);
        for (UIView *view in views) {
            if (view.clipsToBounds) nativeRect = CGRectIntersection(nativeRect, [view convertRect:view.bounds toView:editor]);
        }
        if (CGRectIsEmpty(nativeRect) || nativeRect.size.width < 8 || nativeRect.size.height < 8)
            return reject(@"clipped viewport bounds");
        const CGRect originalBounds = surface.bounds;
        const PreviewRect fitted = fitPreview({nativeRect.origin.x, nativeRect.origin.y,
            nativeRect.size.width, nativeRect.size.height}, {originalBounds.size.width, originalBounds.size.height});
        if (!validPreviewRect(fitted)) return reject(@"Unity fitted bounds");

        const CGRect editorRect = CGRectMake(fitted.x, fitted.y, fitted.width, fitted.height);
        const CGRect gameRect = [game convertRect:editorRect fromWindow:editor];
        const CGRect surfaceRect = [game convertRect:gameRect toView:surface.superview];
        const CGFloat scale = surfaceRect.size.width / originalBounds.size.width;
        if (!std::isfinite(scale) || scale <= 0 ||
            std::abs(scale - surfaceRect.size.height / originalBounds.size.height) > 0.005)
            return reject(@"Unity scale");

        if (surface != surface_ || web != web_ || editor != editorWindow_ || ![transparentViews_ isEqualToArray:views]) {
            restore();
            surface_ = surface;
            editorWindow_ = editor;
            web_ = web;
            session_ = [session copy];
            originalCenter_ = surface.center;
            transparentViews_ = views;
            savedBackgrounds_ = [NSMutableArray arrayWithCapacity:views.count];
            savedOpaque_ = [NSMutableArray arrayWithCapacity:views.count];
            for (UIView *view in views) {
                [savedBackgrounds_ addObject:view.backgroundColor ?: (id)NSNull.null];
                [savedOpaque_ addObject:@(view.opaque)];
            }
            savedUnderPageBackground_ = underPageBackground(web);
            backdrop_ = [CALayer layer];
            for (NSUInteger index = 0; index < 8; ++index) [backdrop_ addSublayer:[CALayer layer]];
        }
        viewportCenter_ = CGPointMake(CGRectGetMidX(surfaceRect), CGRectGetMidY(surfaceRect));
        viewportTransform_ = CGAffineTransformMakeScale(scale, scale);

        // Keep the Unity drawable and WebKit hit targets in their own windows.
        [UIView performWithoutAnimation:^{
            surface.transform = viewportTransform_;
            surface.center = viewportCenter_;
        }];
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        if (backdrop_.superlayer != editor.layer) [editor.layer insertSublayer:backdrop_ atIndex:0];
        backdrop_.frame = editor.bounds;
        backdrop_.bounds = editor.bounds;
        // These matte layers sit below WebKit. They cover the host chrome and
        // letterbox, while DOM controls and dialogs can paint over Unity.
        UIView *root = editor.rootViewController.viewIfLoaded;
        NSUInteger rootIndex = [views indexOfObjectIdenticalTo:root];
        id background = rootIndex != NSNotFound ? savedBackgrounds_[rootIndex] : NSNull.null;
        UIColor *chrome = background == NSNull.null ? UIColor.systemBackgroundColor : background;
        chrome = [chrome resolvedColorWithTraitCollection:editor.traitCollection];
        if (CGColorGetAlpha(chrome.CGColor) < 1) chrome = UIColor.systemBackgroundColor;
        setBackdrop(editor.bounds, nativeRect, 0, chrome);
        setBackdrop(nativeRect, editorRect, 4, UIColor.blackColor);
        setUnderPageBackground(web, UIColor.clearColor);
        for (UIView *view in views) {
            view.opaque = NO;
            view.backgroundColor = UIColor.clearColor;
        }
        [CATransaction commit];
        NSString *reason = attachmentFailure();
        if (!reason) return true;
        restore();
        return reject(reason);
    }
};
}
