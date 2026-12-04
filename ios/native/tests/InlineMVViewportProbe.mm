#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#import <WebKit/WebKit.h>
#include "../SIFASMVInlineViewport.hpp"

// A disposable fixture for real UIKit/WebKit composition. This surface has
// no Unity engine, game binary, game data, rendering hook or game behavior.
@interface UnityView : UIView
@end
@implementation UnityView
@end

static NSDictionary *ELProbeRect(CGRect rect) {
    return @{@"x":@(rect.origin.x), @"y":@(rect.origin.y), @"width":@(rect.size.width), @"height":@(rect.size.height)};
}

@interface ELInlineMVProbeDelegate : UIResponder <UIApplicationDelegate, WKNavigationDelegate> {
    elichika::InlineMVViewport _viewport;
    CGPoint _originalCenter;
    BOOL _originalOpaque;
    UIColor *_originalBackground;
    NSURL *_directory;
    BOOL _didAttach;
}
@property(nonatomic,strong) UIWindow *window;
@property(nonatomic,strong) UIWindow *editor;
@property(nonatomic,strong) UnityView *unityView;
@property(nonatomic,strong) WKWebView *web;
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
    self.web=[[WKWebView alloc] initWithFrame:upper.bounds];
    self.web.autoresizingMask=UIViewAutoresizingFlexibleWidth|UIViewAutoresizingFlexibleHeight;
    self.web.scrollView.contentInsetAdjustmentBehavior=UIScrollViewContentInsetAdjustmentNever;
    self.web.navigationDelegate=self;
    [upper addSubview:self.web];
    [self.editor makeKeyAndVisible];

    NSString *html=@"<!doctype html><meta name='viewport' content='width=device-width, initial-scale=1'>"
        "<style>html,body{margin:0;background:#f0f;height:100%;overflow:hidden}"
        "#preview{position:absolute;left:12vw;top:18vh;width:76vw;height:44vh;background:#000}"
        "#timeline{position:absolute;left:12vw;top:73vh;width:76vw;height:10vh;background:#0000ff;color:#000;border:0}"
        "#timeline[data-hit]{background:#ffff00}</style>"
        "<div id='preview'></div><button id='timeline' onclick='this.dataset.hit=1'>Timeline</button>";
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
    _originalOpaque=self.editor.opaque;
    _originalBackground=self.editor.backgroundColor;

    NSString *measure=@"(()=>{const preset=id=>{const r=document.getElementById(id).getBoundingClientRect();"
        "return {x:r.left,y:r.top,width:r.width,height:r.height}};"
        "return {preview:preset('preview'),timeline:preset('timeline'),"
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
    BOOL supported=_viewport.supported(self,self.window,self.editor);
    BOOL updated=_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",viewport);
    CGRect renderBox=[self screenRectForCSS:metrics[@"preview"] metrics:metrics];
    CGRect timeline=[self screenRectForCSS:metrics[@"timeline"] metrics:metrics];
    CGRect surfaceWindowRect=[self.unityView convertRect:self.unityView.bounds toView:self.window];
    CGRect surface=[self.window convertRect:surfaceWindowRect toCoordinateSpace:self.window.screen.coordinateSpace];
    CGPoint timelineCenter=[self.editor convertPoint:CGPointMake(CGRectGetMidX(timeline),CGRectGetMidY(timeline))
        fromCoordinateSpace:self.window.screen.coordinateSpace];
    UIView *hit=[self.editor hitTest:timelineCenter withEvent:nil];
    BOOL webHit=hit==self.web || [hit isDescendantOfView:self.web];
    BOOL ownsWindows=self.unityView.window==self.window && self.web.window==self.editor && self.editor.isKeyWindow &&
        self.editor.windowLevel>self.window.windowLevel;
    CGRect screen=self.window.screen.coordinateSpace.bounds;

    NSDictionary *button=metrics[@"timeline"];
    double x=[button[@"x"] doubleValue]+[button[@"width"] doubleValue]/2.;
    double y=[button[@"y"] doubleValue]+[button[@"height"] doubleValue]/2.;
    NSString *click=[NSString stringWithFormat:@"(()=>{const e=document.elementFromPoint(%f,%f);"
        "if(!e||e.id!=='timeline')return false;e.click();return e.dataset.hit==='1'})()",x,y];
    [self.web evaluateJavaScript:click completionHandler:^(id value,NSError *error) {
        BOOL domHit=[value isEqual:@YES] && !error;
        BOOL attached=self->_viewport.attached();
        [self write:@{@"ok":@(supported&&updated&&attached&&webHit&&domHit&&ownsWindows),
            @"checks":@{@"provider_supported":@(supported),@"viewport_update":@(updated),@"attached":@(attached),
                @"native_hit_reaches_webkit":@(webHit),@"dom_hit_reaches_timeline":@(domHit),
                @"original_window_order_and_ownership":@(ownsWindows)},
            @"screen":ELProbeRect(screen),@"renderer_box":ELProbeRect(renderBox),
            @"fitted_surface":ELProbeRect(surface),@"timeline":ELProbeRect(timeline)} file:@"attached.json"];
        [NSTimer scheduledTimerWithTimeInterval:0.12 target:self
            selector:@selector(pollRelease:) userInfo:nil repeats:YES];
    }];
}

- (void)pollRelease:(NSTimer *)timer {
    NSURL *request=[_directory URLByAppendingPathComponent:@"release.request"];
    if (![NSFileManager.defaultManager fileExistsAtPath:request.path]) return;
    [timer invalidate];
    BOOL wrongSessionIgnored=_viewport.update(self,self.window,self.editor,self.web,@"stale-session",@{@"visible":@NO}) &&
        _viewport.attached();
    BOOL released=_viewport.update(self,self.window,self.editor,self.web,@"simulator-probe",@{@"visible":@NO});
    BOOL restored=!_viewport.attached() && !_viewport.session() &&
        self.editor.rootViewController.view.layer.mask==nil &&
        self.editor.opaque==_originalOpaque && [self.editor.backgroundColor isEqual:_originalBackground] &&
        CGPointEqualToPoint(self.unityView.center,_originalCenter) && CGAffineTransformIsIdentity(self.unityView.transform);
    BOOL sameWindow=self.unityView.window==self.window && self.web.window==self.editor && self.editor.isKeyWindow;
    [self write:@{@"ok":@(wrongSessionIgnored&&released&&restored&&sameWindow),
        @"checks":@{@"stale_session_did_not_release":@(wrongSessionIgnored),@"release_acknowledged":@(released),
            @"mask_surface_and_window_restored":@(restored),@"original_windows_retained":@(sameWindow)}} file:@"released.json"];
}
@end

int main(int argc,char **argv) {
    @autoreleasepool { return UIApplicationMain(argc,argv,nil,NSStringFromClass(ELInlineMVProbeDelegate.class)); }
}
