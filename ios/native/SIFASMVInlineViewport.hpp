#pragma once

#import <QuartzCore/QuartzCore.h>
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#import <objc/runtime.h>
#include <dlfcn.h>
#include <mach-o/dyld.h>
#include "SIFASMVInlineViewportGeometry.hpp"

namespace elichika {
class InlineMVViewport final {
    __weak UIView *surface_ = nil;
    __weak UIView *editorRoot_ = nil;
    __weak UIWindow *editorWindow_ = nil;
    CAShapeLayer *mask_ = nil;
    UIColor *windowBackground_ = nil;
    NSString *session_ = nil;
    CGPoint originalCenter_{};
    CGPoint viewportCenter_{};
    CGAffineTransform viewportTransform_{};
    BOOL windowOpaque_ = YES;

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

    UIView *clippableEditorRoot(UIWindow *editor) const {
        UIView *view = editor.rootViewController.viewIfLoaded;
        return view.window == editor && (!view.layer.mask || view.layer.mask == mask_) ? view : nil;
    }

public:
    InlineMVViewport() = default;
    InlineMVViewport(const InlineMVViewport &) = delete;
    InlineMVViewport &operator=(const InlineMVViewport &) = delete;
    ~InlineMVViewport() { if ([NSThread isMainThread]) restore(); }

    NSString *session() const { return session_; }
    bool attached() const {
        UIView *surface = surface_;
        return mask_ && editorRoot_.layer.mask == mask_ && surface.window &&
            CGPointEqualToPoint(surface.center, viewportCenter_) &&
            CGAffineTransformEqualToTransform(surface.transform, viewportTransform_);
    }


    bool supported(id controller, UIWindow *game, UIWindow *editor) const {
        return [NSThread isMainThread] && clippableEditorRoot(editor) && originalSurface(controller, game, editor);
    }

    void restore() {
        if (!mask_) return;
        UIView *surface = surface_;
        UIView *root = editorRoot_;
        UIWindow *editor = editorWindow_;
        [UIView performWithoutAnimation:^{
            if (surface && CGAffineTransformEqualToTransform(surface.transform, viewportTransform_))
                surface.transform = CGAffineTransformIdentity;
            if (surface && CGPointEqualToPoint(surface.center, viewportCenter_))
                surface.center = originalCenter_;
        }];
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        if (root.layer.mask == mask_) root.layer.mask = nil;
        if (editor) {
            editor.backgroundColor = windowBackground_;
            editor.opaque = windowOpaque_;
        }
        [CATransaction commit];
        surface_ = nil;
        editorRoot_ = nil;
        editorWindow_ = nil;
        mask_ = nil;
        windowBackground_ = nil;
        session_ = nil;
    }

    bool update(id controller, UIWindow *game, UIWindow *editor, WKWebView *web, NSString *session, id viewport) {
        if (![NSThread isMainThread] || ![session isKindOfClass:NSString.class] || !session.length ||
            ![viewport isKindOfClass:NSDictionary.class]) return false;

        id visible = viewport[@"visible"];
        if (![visible isKindOfClass:NSNumber.class] || CFGetTypeID((__bridge CFTypeRef)visible) != CFBooleanGetTypeID())
            return false;
        if (![visible boolValue]) {
            if ([session isEqual:session_]) restore();
            return true;
        }
        if (session_ && ![session isEqual:session_]) restore();

        UIView *surface = originalSurface(controller, game, editor);
        UIView *root = clippableEditorRoot(editor);
        if (!surface || !root || web.window != editor || web.hidden || ![web isDescendantOfView:root]) return false;
        PreviewRect css;
        PreviewSize visual;
        if (!number(viewport[@"x"], css.x) || !number(viewport[@"y"], css.y) ||
            !number(viewport[@"width"], css.width) || !number(viewport[@"height"], css.height) ||
            !number(viewport[@"viewportWidth"], visual.width) || !number(viewport[@"viewportHeight"], visual.height))
            return false;
        CGRect webBounds = web.bounds;
        const PreviewRect mapped = mapPreviewSlot(css, visual, {webBounds.origin.x, webBounds.origin.y,
            webBounds.size.width, webBounds.size.height});
        if (!validPreviewRect(mapped)) return false;
        const CGRect nativeRect = CGRectIntersection(root.bounds,
            [web convertRect:CGRectMake(mapped.x, mapped.y, mapped.width, mapped.height) toView:root]);
        if (CGRectIsEmpty(nativeRect) || nativeRect.size.width < 8 || nativeRect.size.height < 8) return false;
        const CGRect originalBounds = surface.bounds;
        const PreviewRect fitted = fitPreview({nativeRect.origin.x, nativeRect.origin.y,
            nativeRect.size.width, nativeRect.size.height}, {originalBounds.size.width, originalBounds.size.height});
        if (!validPreviewRect(fitted)) return false;

        const CGRect hole = CGRectMake(fitted.x, fitted.y, fitted.width, fitted.height);
        const CGRect editorRect = [root convertRect:hole toView:editor];
        const CGRect gameRect = [game convertRect:editorRect fromWindow:editor];
        const CGRect surfaceRect = [game convertRect:gameRect toView:surface.superview];
        const CGFloat scale = surfaceRect.size.width / originalBounds.size.width;
        if (!std::isfinite(scale) || scale <= 0 ||
            std::abs(scale - surfaceRect.size.height / originalBounds.size.height) > 0.005) return false;

        if (surface != surface_ || root != editorRoot_ || editor != editorWindow_) {
            restore();
            surface_ = surface;
            editorRoot_ = root;
            editorWindow_ = editor;
            session_ = [session copy];
            originalCenter_ = surface.center;
            windowBackground_ = editor.backgroundColor;
            windowOpaque_ = editor.opaque;
            mask_ = [CAShapeLayer layer];
            mask_.fillColor = UIColor.blackColor.CGColor;
            mask_.fillRule = kCAFillRuleEvenOdd;
        }
        viewportCenter_ = CGPointMake(CGRectGetMidX(surfaceRect), CGRectGetMidY(surfaceRect));
        viewportTransform_ = CGAffineTransformMakeScale(scale, scale);

        // The two real windows keep their original order and ownership. This
        // changes the presentation transform without resizing Unity's drawable,
        // camera targets. The editor gets no new view that could capture touches.
        [UIView performWithoutAnimation:^{
            surface.transform = viewportTransform_;
            surface.center = viewportCenter_;
        }];
        const CGRect rootBounds = root.bounds;
        UIBezierPath *path = [UIBezierPath bezierPathWithRect:CGRectMake(0, 0, rootBounds.size.width, rootBounds.size.height)];
        [path appendPath:[UIBezierPath bezierPathWithRect:CGRectOffset(hole, -rootBounds.origin.x, -rootBounds.origin.y)]];
        [CATransaction begin];
        [CATransaction setDisableActions:YES];
        editor.opaque = NO;
        editor.backgroundColor = UIColor.clearColor;
        mask_.frame = rootBounds;
        mask_.path = path.CGPath;
        root.layer.mask = mask_;
        [CATransaction commit];
        return true;
    }
};
}
