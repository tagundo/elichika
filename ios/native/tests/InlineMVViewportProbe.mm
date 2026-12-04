#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#include "SIFASMVInlineViewport.hpp"

// A disposable fixture for real UIKit/WebKit composition. This surface has
// no Unity engine, game binary, game data, rendering hook or game behavior.
@interface UnityView : UIView
@end
@implementation UnityView
@end

@interface ELProbeWebView : WKWebView
@property(nonatomic, assign) SEL unavailableSelector;
@end
@implementation ELProbeWebView
- (BOOL)respondsToSelector:(SEL)selector {
    return (!_unavailableSelector || !sel_isEqual(selector, _unavailableSelector)) && [super respondsToSelector:selector];
}
@end

static NSDictionary *ELProbeRect(CGRect rect) {
    return @{@"x":@(rect.origin.x), @"y":@(rect.origin.y), @"width":@(rect.size.width), @"height":@(rect.size.height)};
}

static id ELProbeColor(UIColor *color) { return color ?: (id)NSNull.null; }

@interface ELInlineMVProbeDelegate : UIResponder <UIApplicationDelegate, WKNavigationDelegate> {
    elichika::InlineMVViewport _viewport;
    CGPoint _originalCenter;
    NSArray<NSNumber *> *_originalOpaque;
    NSArray *_originalBackground;
    UIColor *_originalUnderPageBackground;
    NSURL *_directory;
    BOOL _didAttach;
}
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,strong) UIWindow *editor;
@property(nonatomic,strong) UnityView *unityView;
@property(nonatomic,strong) ELProbeWebView *web;
- (BOOL)hitWebAtCenter:(CGRect)rect;
- (BOOL)originalBackgrounds;
- (BOOL)editorUnmasked;
@end

@implementation ELInlineMVProbeDelegate

- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    (void)application; (void)options;
    _directory=[NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    [NSFileManager.defaultManager createDirectoryAtURL:_directory withIntermediateDirectories:YES attributes:nil error:nil];

    self.window=[[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.window.rootViewController=[UIViewController new];
    UIView *lower=self.window.rootViewController.view;
    lower.backgroundColor=UIColor.redColor;
    self.unityView=[[UnityView alloc] initWithFrame:lower.bounds];
    self.unityView.backgroundColor=UIColor.cyanColor;
    self.unityView.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    [lower addSubview:self.unityView];
    [self.window makeKeyAndVisible];

    self.editor=[[UIWindow alloc] initWithFrame:self.window.frame];
    self.editor.windowLevel=UIWindowLevelAlert+1;
    self.editor.backgroundColor=UIColor.magentaColor;
    self.editor.opaque=YES;
    self.editor.rootViewController=[UIViewController new];
    UIView *upper=self.editor.rootViewController.view;
    upper.backgroundColor=UIColor.magentaColor;
    upper.opaque=YES;
    self.web=[[ELProbeWebView alloc] initWithFrame:upper.bounds];
    self.web.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    self.web.backgroundColor=UIColor.magentaColor;
    self.web.opaque=YES;
    self.web.scrollView.backgroundColor=UIColor.magentaColor;
    self.web.scrollView.opaque=YES;
    if (@available(iOS 15.0,*)) self.web.underPageBackgroundColor=UIColor.magentaColor;
    self.web.scrollView.contentInsetAdjustmentBehavior=UIScrollViewContentInsetAdjustmentNever;
    self.web.navigationDelegate=self;
    [upper addSubview:self.web];
    [self.editor makeKeyAndVisible];

    NSString *html=@"<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<style>html,body{margin:0;background:transparent;height:100%;overflow:hidden}"
        "#preview{position:absolute;left:12vw;top:18vh;width:76vw;height:44vh;background:#000;box-shadow:0 0 0 100vmax #f0f}"
        "body[data-composited] #preview{background:transparent}"
        "#overlay{position:absolute;left:42vw;top:34vh;width:16vw;height:7vh;background:#f00;color:#000;border:0}"
        "#overlay[data-hit]{background:#ff8000}"
        "#panel{position:absolute;left:12vw;top:65vh;width:76vw;height:4vh;background:#f0f}"
        "#timeline{position:absolute;left:12vw;top:73vh;width:76vw;height:10vh;background:#0000ff;color:#000;border:0}"
        "#timeline[data-hit]{background:#ffff00}</style>"
        "<div id='preview'></div><button id='overlay' onclick='this.dataset.hit=1'>Overlay</button>"
        "<div id='panel'></div><button id='timeline' onclick='this.dataset.hit=1'>Timeline</button>";
    [self.web loadHTMLString:html baseURL:nil];
    return YES;
}

- (void)write:(NSDictionary *)receipt file:(NSString *)name {
    NSData *data=[NSJSONSerialization dataWithJSONObject:receipt options:NSJSONWritingSortedKeys error:nil];
    [data writeToURL:[_directory URLByAppendingPathComponent:name] atomically:YES];
}

- (void)webView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (_didAttach) return;
    _didAttach=YES;
    [self.editor layoutIfNeeded];
    _originalCenter=self.unityView.center;
    UIView *root=self.editor.rootViewController.view;
    _originalOpaque=@[@(self.editor.opaque),@(root.opaque),@(self.web.opaque),@(self.web.scrollView.opaque)];
    _originalBackground=@[ELProbeColor(self.editor.backgroundColor),ELProbeColor(root.backgroundColor),
                          ELProbeColor(self.web.backgroundColor),ELProbeColor(self.web.scrollView.backgroundColor)];
    if (@available(iOS 15.0,*)) _originalUnderPageBackground=self.web.underPageBackgroundColor;

    NSString *measure=@"(()=>{const preset=id=>{const r=document.getElementById(id).getBoundingClientRect();"
        "return {x:r.left,y:r.top,width:r.width,height:r.height}};"
        "return {preview:preset('preview'),timeline:preset('timeline'),overlay:preset('overlay'),panel:preset('panel'),"
        "viewportWidth:window.visualViewport.width,viewportHeight:window.visualViewport.height}})()";
    [web evaluateJavaScript:measure completionHandler:^(id value,NSError *error) {
        NSDictionary *result=[value isKindOfClass:NSDictionary.class] ? value : nil;
        if (!result || error) {
            [self write:@{@"ok":@NO,@"error":error.localizedDescription ?: @"No WebKit geometry"} file:@"attached.json"];
            return;
        }
        [self attach:result];
    }];
}

- (CGRect)screenRectForCSS:(NSDictionary *)css metrics:(NSDictionary *)metrics {
    const CGRect bounds=self.web.bounds;
    double sx=bounds.size.width/[metrics[@"viewportWidth"] doubleValue];
    double sy=bounds.size.height/[metrics[@"viewportHeight"] doubleValue];
    CGRect webRect=CGRectMake(bounds.origin.x+[css[@"x"] doubleValue]*sx,
        bounds.origin.y+[css[@"y"] doubleValue]*sy,[css[@"width"] doubleValue]*sx,[css[@"height"] doubleValue]*sy);
    CGRect editorRect=[self.web convertRect:webRect toView:self.editor];
    return [self.editor convertRect:editorRect toCoordinateSpace:self.window.screen.coordinateSpace];
}

- (void)attach:(NSDictionary *)metrics {
    NSMutableDictionary *viewport=[metrics[@"preview"] mutableCopy];
    viewport[@"viewportWidth"]=metrics[@"viewportWidth"];
    viewport[@"viewportHeight"]=metrics[@"viewportHeight"];
    viewport[@"visible"]=@YES;
    BOOL supported=_viewport.supported(self,self.window,self.editor,self.web);
    BOOL unnegotiatedRejected=!_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport);
    viewport[@"composited"]=@1;
    BOOL integerRejected=!_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport);
    viewport[@"composited"]=@YES;
    self.web.unavailableSelector=NSSelectorFromString(@"underPageBackgroundColor");
    BOOL missingGetterRejected=!_viewport.supported(self,self.window,self.editor,self.web) &&
        !_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport);
    self.web.unavailableSelector=NSSelectorFromString(@"setUnderPageBackgroundColor:");
    BOOL missingSetterRejected=!_viewport.supported(self,self.window,self.editor,self.web) &&
        !_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport);
    self.web.unavailableSelector=nullptr;
    BOOL unchangedBeforeNegotiation=!_viewport.attached() && !_viewport.session() &&
        [self originalBackgrounds] && [self editorUnmasked] &&
        CGPointEqualToPoint(self.unityView.center,_originalCenter) && CGAffineTransformIsIdentity(self.unityView.transform);
    NSString *updateFailure=nil;
    BOOL updated=_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport,&updateFailure);
    BOOL acceptsClearColor=NO, rejectsOpaqueColor=NO;
    if (@available(iOS 15.0,*)) {
        if (updated) {
            self.web.underPageBackgroundColor=UIColor.magentaColor;
            rejectsOpaqueColor=!_viewport.attached();
            UIColor *transparentRGB=[UIColor colorWithRed:0.2 green:0.7 blue:0.4 alpha:0];
            self.web.underPageBackgroundColor=transparentRGB;
            self.web.scrollView.backgroundColor=transparentRGB;
            acceptsClearColor=_viewport.attached();
        }
    }
    CGRect renderBox=[self screenRectForCSS:metrics[@"preview"] metrics:metrics];
    CGRect timeline=[self screenRectForCSS:metrics[@"timeline"] metrics:metrics];
    CGRect overlay=[self screenRectForCSS:metrics[@"overlay"] metrics:metrics];
    CGRect panel=[self screenRectForCSS:metrics[@"panel"] metrics:metrics];
    CGRect surfaceWindowRect=[self.unityView convertRect:self.unityView.bounds toView:self.window];
    CGRect surface=[self.window convertRect:surfaceWindowRect toCoordinateSpace:self.window.screen.coordinateSpace];
    BOOL timelineWebHit=[self hitWebAtCenter:timeline];
    BOOL overlayWebHit=[self hitWebAtCenter:overlay];
    BOOL overlayInSurface=CGRectContainsRect(surface,overlay);
    BOOL unmasked=[self editorUnmasked];
    BOOL ownsWindows=self.unityView.window==self.window && self.web.window==self.editor && self.editor.isKeyWindow &&
        self.editor.windowLevel>self.window.windowLevel;
    CGRect screen=self.window.screen.coordinateSpace.bounds;

    NSString *click=@"(()=>{document.body.dataset.composited='1';const hit=id=>{"
        "const r=document.getElementById(id).getBoundingClientRect();"
        "const e=document.elementFromPoint(r.left+r.width/2,r.top+r.height/2);"
        "if(!e||e.id!==id)return false;e.click();return e.dataset.hit==='1'};"
        "return {timeline:hit('timeline'),overlay:hit('overlay')}})()";
    [self.web evaluateJavaScript:click completionHandler:^(id value,NSError *error) {
        NSDictionary *hits=[value isKindOfClass:NSDictionary.class] && !error ? value : nil;
        BOOL timelineDOMHit=[hits[@"timeline"] isEqual:@YES];
        BOOL overlayDOMHit=[hits[@"overlay"] isEqual:@YES];
        BOOL attached=self->_viewport.attached();
        [self write:@{@"ok":@(supported&&unnegotiatedRejected&&integerRejected&&missingGetterRejected&&
            missingSetterRejected&&unchangedBeforeNegotiation&&
            updated&&attached&&acceptsClearColor&&rejectsOpaqueColor&&unmasked&&ownsWindows&&
            timelineWebHit&&overlayWebHit&&timelineDOMHit&&overlayDOMHit&&overlayInSurface),
            @"checks":@{@"provider_supported":@(supported),@"viewport_update":@(updated),@"attached":@(attached),
                @"composited_negotiation_required":@(unnegotiatedRejected&&integerRejected),
                @"requires_webkit_color_getter":@(missingGetterRejected),@"requires_webkit_color_setter":@(missingSetterRejected),
                @"accepts_transparent_rgb_color":@(acceptsClearColor),@"rejects_opaque_webkit_color":@(rejectsOpaqueColor),
                @"unchanged_before_negotiation":@(unchangedBeforeNegotiation),@"editor_view_chain_unmasked":@(unmasked),
                @"native_hit_reaches_webkit":@(timelineWebHit),@"dom_hit_reaches_timeline":@(timelineDOMHit),
                @"overlapping_overlay_reaches_webkit":@(overlayWebHit),@"dom_hit_reaches_overlay":@(overlayDOMHit),
                @"overlay_inside_fitted_surface":@(overlayInSurface),
                @"original_window_order_and_ownership":@(ownsWindows)},
            @"viewport_update_failure":updateFailure ?: @"",@"screen":ELProbeRect(screen),@"renderer_box":ELProbeRect(renderBox),
            @"fitted_surface":ELProbeRect(surface),@"timeline":ELProbeRect(timeline),
            @"overlay":ELProbeRect(overlay),@"panel":ELProbeRect(panel)} file:@"attached.json"];
        [NSTimer scheduledTimerWithTimeInterval:0.12 target:self
            selector:@selector(pollRelease:) userInfo:nil repeats:YES];
    }];
}

- (BOOL)hitWebAtCenter:(CGRect)rect {
    CGPoint center=[self.editor convertPoint:CGPointMake(CGRectGetMidX(rect),CGRectGetMidY(rect))
        fromCoordinateSpace:self.window.screen.coordinateSpace];
    UIView *hit=[self.editor hitTest:center withEvent:nil];
    return hit==self.web || [hit isDescendantOfView:self.web];
}

- (BOOL)editorUnmasked {
    return self.editor.layer.mask==nil && self.editor.rootViewController.view.layer.mask==nil &&
        self.web.layer.mask==nil && self.web.scrollView.layer.mask==nil;
}

- (BOOL)originalBackgrounds {
    NSArray<UIView *> *views=@[self.editor,self.editor.rootViewController.view,self.web,self.web.scrollView];
    for (NSUInteger i=0;i<views.count;++i) {
        UIView *view=views[i];
        if (view.opaque!=[_originalOpaque[i] boolValue] ||
            ![ELProbeColor(view.backgroundColor) isEqual:_originalBackground[i]]) return NO;
    }
    if (@available(iOS 15.0,*)) {
        return [ELProbeColor(self.web.underPageBackgroundColor) isEqual:ELProbeColor(_originalUnderPageBackground)];
    }
    return YES;
}

- (void)pollRelease:(NSTimer *)timer {
    NSURL *request=[_directory URLByAppendingPathComponent:@"release.request"];
    if (![NSFileManager.defaultManager fileExistsAtPath:request.path]) return;
    [timer invalidate];
    BOOL wrongSessionIgnored=_viewport.update(self,self.window,self.editor,self.web,@"stale-session",@{@"visible":@NO}) &&
        _viewport.attached();
    BOOL released=_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",@{@"visible":@NO});
    BOOL backgroundsRestored=[self originalBackgrounds];
    BOOL restored=!_viewport.attached() && !_viewport.session() && [self editorUnmasked] &&
        CGPointEqualToPoint(self.unityView.center,_originalCenter) && CGAffineTransformIsIdentity(self.unityView.transform);
    BOOL sameWindow=self.unityView.window==self.window && self.web.window==self.editor && self.editor.isKeyWindow;
    [self.web evaluateJavaScript:@"delete document.body.dataset.composited" completionHandler:^(id value,NSError *error) {
        BOOL pageRestored=[value isEqual:@YES] && !error;
        [self write:@{@"ok":@(wrongSessionIgnored&&released&&restored&&backgroundsRestored&&sameWindow&&pageRestored),
            @"checks":@{@"stale_session_did_not_release":@(wrongSessionIgnored),@"release_acknowledged":@(released),
                @"surface_and_viewport_restored":@(restored),@"original_windows_retained":@(sameWindow),
                @"window_root_webview_and_scroll_backgrounds_restored":@(backgroundsRestored),
                @"opaque_page_preview_restored":@(pageRestored)}} file:@"released.json"];
    }];
}
@end

int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(ELInlineMVProbeDelegate.class)); }
}
