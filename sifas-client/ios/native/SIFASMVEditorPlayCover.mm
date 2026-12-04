#import "SIFASMVEditorPlayCover.h"
#import "SIFASMVEditorWebPolicy.hpp"
#import "SIFASMVExportBindings.h"
#import "SIFASMVExportSession.h"
#import "SIFASMVInlineViewport.hpp"
#import "SIFASMVStandaloneAdapter.h"
#import <WebKit/WebKit.h>
#include <cmath>

namespace {
NSString *const channel = @"elichikaOriginalMv";
constexpr NSUInteger maxRequestBytes = 4096;

std::string_view utf8(NSString *value) {
    const char *bytes = value.UTF8String;
    return bytes ? std::string_view(bytes, [value lengthOfBytesUsingEncoding:NSUTF8StringEncoding])
                 : std::string_view{};
}

BOOL validID(id value) {
    if ([value isKindOfClass:NSString.class])
        return [(NSString *)value length] > 0 && [(NSString *)value length] <= 64;
    if (![value isKindOfClass:NSNumber.class] ||
        CFGetTypeID((__bridge CFTypeRef)value) == CFBooleanGetTypeID()) return NO;
    double number = [value doubleValue];
    return number >= 0 && number <= 9007199254740991.0 && number == std::floor(number);
}

BOOL validVersion(id value) {
    return [value isKindOfClass:NSNumber.class] &&
           CFGetTypeID((__bridge CFTypeRef)value) != CFBooleanGetTypeID() && [value isEqual:@1];
}

BOOL attachedToOriginal(NSDictionary *status) {
    return [status[@"available"] boolValue] && [status[@"phase"] isEqual:@"ready"] &&
           [status[@"session"] isKindOfClass:NSString.class] && [status[@"session"] length] != 0;
}

NSString *title(NSString *en, NSString *ko, NSString *ja) {
    NSString *language = NSLocale.preferredLanguages.firstObject;
    return [language hasPrefix:@"ko"] ? ko : [language hasPrefix:@"ja"] ? ja : en;
}

UIButton *textButton(NSString *label, id target, SEL action) {
    UIButton *button = [UIButton buttonWithType:UIButtonTypeSystem];
    [button setTitle:label forState:UIControlStateNormal];
    [button addTarget:target action:action forControlEvents:UIControlEventTouchUpInside];
    [button.heightAnchor constraintGreaterThanOrEqualToConstant:32].active = YES;
    return button;
}

NSString *const bridgeScript =
    @"(() => {"
     "const documentID = globalThis.crypto?.randomUUID?.() || String(Date.now()) + '-' + Math.random();"
     "Object.defineProperty(window,'__sifasMVEditorDocument',{value:documentID});"
     "const bridge = Object.seal({"
       "onmessage: null,"
       "postMessage(data) {"
         "if (typeof data === 'string' && data.length <= 4096) "
           "window.webkit.messageHandlers.elichikaOriginalMv.postMessage({document:documentID,payload:data});"
       "}"
     "});"
     "Object.defineProperty(window, 'ElichikaOriginalMvNative', {value:bridge});"
    "})();";
}

@interface SIFASMVEditorMessageForwarder : NSObject <WKScriptMessageHandler>
@property(nonatomic, weak) id<WKScriptMessageHandler> receiver;
@end

@implementation SIFASMVEditorMessageForwarder
- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    [self.receiver userContentController:controller didReceiveScriptMessage:message];
}
@end

@interface SIFASMVPlayCoverEditorPanel : UIView <WKNavigationDelegate, WKScriptMessageHandler> {
    elichika::InlineMVViewport _viewport;
}
@property(nonatomic, weak) UIWindow *gameWindow;
@property(nonatomic, strong) UIStackView *body;
@property(nonatomic, strong) UIStackView *connection;
@property(nonatomic, strong) UITextView *pairDetails;
@property(nonatomic, strong) UILabel *feedback;
@property(nonatomic, strong) UIButton *connect;
@property(nonatomic, strong) UIButton *change;
@property(nonatomic, strong) WKWebView *web;
@property(nonatomic, assign) uint16_t pairedPort;
@property(nonatomic, assign) BOOL trustedDocument;
@property(nonatomic, copy) NSString *documentIdentifier;
@property(nonatomic, assign) NSUInteger documentGeneration;
@property(nonatomic, assign) CGRect lastWebFrame;
- (void)restoreViewport;
- (void)exitEditor;
@end

@implementation SIFASMVPlayCoverEditorPanel
- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (!self) return nil;
    self.accessibilityIdentifier = @"elichika-original-mv-editor";
    self.backgroundColor = UIColor.systemBackgroundColor;

    UILabel *heading = [UILabel new];
    heading.text = title(@"3D MV editor", @"3D MV 편집기", @"3D MVエディター");
    heading.font = [UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    heading.adjustsFontSizeToFitWidth = YES;
    _change = textButton(title(@"Connection", @"연결", @"接続"), self, @selector(changeConnection));
    _change.hidden = YES;
    UIButton *exit = textButton(title(@"Close editor", @"편집기 닫기", @"エディターを閉じる"), self, @selector(exitEditor));
    UIStackView *toolbar = [[UIStackView alloc] initWithArrangedSubviews:@[heading, _change, exit]];
    toolbar.alignment = UIStackViewAlignmentCenter;
    toolbar.spacing = 12;
    [heading setContentHuggingPriority:UILayoutPriorityDefaultLow forAxis:UILayoutConstraintAxisHorizontal];

    UILabel *instructions = [UILabel new];
    instructions.text = title(@"In Elichika for Mac, open Server → Connect PlayCover and paste the copied connection details here.",
                              @"Mac용 Elichika의 서버 → PlayCover 연결에서 복사한 연결 정보를 여기에 붙여넣으세요.",
                              @"Mac版Elichikaのサーバー → PlayCover接続でコピーした接続情報を貼り付けてください。");
    instructions.numberOfLines = 0;
    instructions.font = [UIFont preferredFontForTextStyle:UIFontTextStyleSubheadline];
    _pairDetails = [UITextView new];
    _pairDetails.accessibilityLabel = title(@"PlayCover connection details", @"PlayCover 연결 정보", @"PlayCover接続情報");
    _pairDetails.keyboardType = UIKeyboardTypeASCIICapable;
    _pairDetails.autocorrectionType = UITextAutocorrectionTypeNo;
    _pairDetails.autocapitalizationType = UITextAutocapitalizationTypeNone;
    _pairDetails.spellCheckingType = UITextSpellCheckingTypeNo;
    _pairDetails.font = [UIFont monospacedSystemFontOfSize:13 weight:UIFontWeightRegular];
    _pairDetails.backgroundColor = UIColor.secondarySystemBackgroundColor;
    _pairDetails.layer.cornerRadius = 6;
    [_pairDetails.heightAnchor constraintEqualToConstant:92].active = YES;
    _connect = textButton(title(@"Connect", @"연결", @"接続"), self, @selector(connectEditor));
    _feedback = [UILabel new];
    _feedback.font = [UIFont preferredFontForTextStyle:UIFontTextStyleFootnote];
    _feedback.textColor = UIColor.secondaryLabelColor;
    _feedback.numberOfLines = 0;

    _connection = [[UIStackView alloc] initWithArrangedSubviews:@[instructions, _pairDetails, _connect, _feedback]];
    _connection.axis = UILayoutConstraintAxisVertical;
    _connection.spacing = 8;
    [_connection setContentHuggingPriority:UILayoutPriorityDefaultHigh forAxis:UILayoutConstraintAxisVertical];
    _body = [[UIStackView alloc] initWithArrangedSubviews:@[toolbar, _connection]];
    _body.axis = UILayoutConstraintAxisVertical;
    _body.spacing = 8;
    _body.translatesAutoresizingMaskIntoConstraints = NO;
    [self addSubview:_body];
    UILayoutGuide *safe = self.safeAreaLayoutGuide;
    [NSLayoutConstraint activateConstraints:@[
        [_body.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor],
        [_body.trailingAnchor constraintEqualToAnchor:safe.trailingAnchor],
        [_body.topAnchor constraintEqualToAnchor:safe.topAnchor],
        [_body.bottomAnchor constraintLessThanOrEqualToAnchor:safe.bottomAnchor],
    ]];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(applicationWillResignActive:)
                                              name:UIApplicationWillResignActiveNotification object:nil];
    [NSNotificationCenter.defaultCenter addObserver:self selector:@selector(windowDidBecomeHidden:)
                                              name:UIWindowDidBecomeHiddenNotification object:nil];
    return self;
}

- (void)dealloc {
    [NSNotificationCenter.defaultCenter removeObserver:self];
}

- (void)layoutSubviews {
    [super layoutSubviews];
    if (!CGRectEqualToRect(self.lastWebFrame, self.web.frame)) [self restoreViewport];
    self.lastWebFrame = self.web.frame;
}

- (void)restoreViewport {
    _viewport.restore();
}

- (void)applicationWillResignActive:(NSNotification *)notification {
    (void)notification;
    [self restoreViewport];
    if (self.window && !self.window.hidden)
        SIFASMVBindingsEditorSetVisibility(SIFASMVEditorHidden);
}

- (void)windowDidBecomeHidden:(NSNotification *)notification {
    if (notification.object != self.window && notification.object != self.gameWindow) return;
    [self restoreViewport];
    if (notification.object == self.gameWindow && self.window && !self.window.hidden)
        SIFASMVBindingsEditorSetVisibility(SIFASMVEditorHidden);
}

- (void)exitEditor {
    [self restoreViewport];
    SIFASMVBindingsEditorSetVisibility(SIFASMVEditorDetached);
    [self endEditing:YES];
    self.window.hidden = YES;
    [self.gameWindow makeKeyWindow];
}

- (void)changeConnection {
    [self restoreViewport];
    SIFASMVBindingsEditorSetVisibility(SIFASMVEditorDetached);
    self.trustedDocument = NO;
    self.documentIdentifier = nil;
    self.documentGeneration++;
    self.pairedPort = 0;
    if (self.web) {
        [self.web stopLoading];
        [self.body removeArrangedSubview:self.web];
        [self.web removeFromSuperview];
        self.web = nil;
    }
    self.change.hidden = YES;
    self.connection.hidden = NO;
    self.connect.enabled = YES;
    self.feedback.text = @"";
}

- (void)connectionError:(NSString *)message {
    [self changeConnection];
    self.feedback.text = message;
}

- (BOOL)allowsURL:(NSURL *)url {
    return sifas::mvEditorWeb::permitsDocument(utf8(url.absoluteString), self.pairedPort);
}

- (void)connectEditor {
    NSCharacterSet *whitespace = NSCharacterSet.whitespaceAndNewlineCharacterSet;
    NSString *block = [self.pairDetails.text stringByTrimmingCharactersInSet:whitespace];
    NSArray<NSString *> *lines = [block componentsSeparatedByString:@"\n"];
    NSString *address = [lines.firstObject stringByTrimmingCharactersInSet:whitespace];
    NSString *code = [lines.lastObject stringByTrimmingCharactersInSet:whitespace];
    const uint16_t port = sifas::mvEditorWeb::editorPort(utf8(address), true);
    if (lines.count != 2 || !port || !sifas::mvEditorWeb::permitsPairCode(utf8(code))) {
        self.feedback.text = title(@"Paste the two lines copied from Elichika for Mac.",
                                   @"Mac용 Elichika에서 복사한 두 줄을 붙여넣으세요.",
                                   @"Mac版Elichikaからコピーした2行を貼り付けてください。");
        return;
    }
    self.pairedPort = port;
    self.connect.enabled = NO;
    self.feedback.text = title(@"Connecting…", @"연결 중…", @"接続中…");
    [self endEditing:YES];

    WKWebViewConfiguration *configuration = [WKWebViewConfiguration new];
    configuration.websiteDataStore = WKWebsiteDataStore.nonPersistentDataStore;
    WKUserContentController *scripts = configuration.userContentController;
    SIFASMVEditorMessageForwarder *forwarder = [SIFASMVEditorMessageForwarder new];
    forwarder.receiver = self;
    [scripts addScriptMessageHandler:forwarder name:channel];
    [scripts addUserScript:[[WKUserScript alloc] initWithSource:bridgeScript
                                                injectionTime:WKUserScriptInjectionTimeAtDocumentStart
                                             forMainFrameOnly:YES]];
    self.web = [[WKWebView alloc] initWithFrame:CGRectZero configuration:configuration];
    self.web.navigationDelegate = self;
    self.web.hidden = YES;
    [self.body addArrangedSubview:self.web];
    [self.web.bottomAnchor constraintEqualToAnchor:self.safeAreaLayoutGuide.bottomAnchor].active = YES;

    NSMutableURLRequest *request = [NSMutableURLRequest requestWithURL:[NSURL URLWithString:address]
                                                        cachePolicy:NSURLRequestReloadIgnoringLocalCacheData
                                                    timeoutInterval:15];
    [request setValue:code forHTTPHeaderField:@"X-Elichika-PlayCover-Pair"];
    [self.web loadRequest:request];
    self.pairDetails.text = @"";
}

- (void)webView:(WKWebView *)web decidePolicyForNavigationAction:(WKNavigationAction *)action
                                               decisionHandler:(void (^)(WKNavigationActionPolicy))decision {
    BOOL allowed = web == self.web && action.targetFrame.isMainFrame &&
                   [action.request.HTTPMethod isEqualToString:@"GET"] && [self allowsURL:action.request.URL];
    decision(allowed ? WKNavigationActionPolicyAllow : WKNavigationActionPolicyCancel);
    if (!allowed && web == self.web && action.targetFrame.isMainFrame && !self.trustedDocument)
        [self connectionError:title(@"This address did not open the local Elichika editor.",
                                    @"이 주소에서 로컬 Elichika 편집기를 열 수 없습니다.",
                                    @"このアドレスでローカルのElichikaエディターを開けませんでした。")];
}

- (void)webView:(WKWebView *)web decidePolicyForNavigationResponse:(WKNavigationResponse *)navigation
                                               decisionHandler:(void (^)(WKNavigationResponsePolicy))decision {
    if (web != self.web || !navigation.isForMainFrame) {
        decision(WKNavigationResponsePolicyCancel);
        return;
    }
    NSHTTPURLResponse *response = (NSHTTPURLResponse *)navigation.response;
    BOOL accepted = [response isKindOfClass:NSHTTPURLResponse.class] &&
                    [self allowsURL:response.URL] && response.statusCode == 200 &&
                    [response.MIMEType isEqualToString:@"text/html"];
    self.trustedDocument = accepted;
    decision(accepted ? WKNavigationResponsePolicyAllow : WKNavigationResponsePolicyCancel);
    if (accepted) return;
    [self connectionError:title(@"Pairing failed. Copy a new address and code from the running Elichika app.",
                                @"연결에 실패했습니다. 실행 중인 Elichika에서 주소와 새 코드를 복사하세요.",
                                @"接続できませんでした。起動中のElichikaからアドレスと新しいコードをコピーしてください。")];
}

- (void)webView:(WKWebView *)web didCommitNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (web != self.web || !self.trustedDocument || ![self allowsURL:web.URL]) return;
    self.connection.hidden = YES;
    self.change.hidden = NO;
    web.hidden = NO;
}

- (void)webView:(WKWebView *)web didStartProvisionalNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (web == self.web) {
        self.trustedDocument = NO;
        self.documentIdentifier = nil;
        self.documentGeneration++;
        [self restoreViewport];
        SIFASMVBindingsEditorSetVisibility(SIFASMVEditorDetached);
    }
}

- (void)webView:(WKWebView *)web didFinishNavigation:(WKNavigation *)navigation {
    (void)navigation;
    if (web != self.web || !self.trustedDocument || ![self allowsURL:web.URL]) return;
    const NSUInteger generation = self.documentGeneration;
    [web evaluateJavaScript:@"window.__sifasMVEditorDocument" completionHandler:^(id value, NSError *error) {
        if (!error && generation == self.documentGeneration && web == self.web && self.trustedDocument &&
            [self allowsURL:web.URL] && [value isKindOfClass:NSString.class] && [value length] && [value length] <= 128)
            self.documentIdentifier = value;
    }];
}

- (void)webView:(WKWebView *)web didFailProvisionalNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    (void)navigation;
    if (web != self.web || ([error.domain isEqualToString:NSURLErrorDomain] &&
                            error.code == NSURLErrorCancelled)) return;
    [self connectionError:title(@"Could not reach the Elichika editor. Keep Elichika for Mac open and try again.",
                                @"Elichika 편집기에 연결할 수 없습니다. Mac용 Elichika를 열어 두고 다시 시도하세요.",
                                @"Elichikaエディターに接続できません。Mac版Elichikaを開いたまま、再試行してください。")];
}

- (void)webView:(WKWebView *)web didFailNavigation:(WKNavigation *)navigation withError:(NSError *)error {
    [self webView:web didFailProvisionalNavigation:navigation withError:error];
}

- (void)webViewWebContentProcessDidTerminate:(WKWebView *)web {
    if (web == self.web)
        [self connectionError:title(@"The editor closed. Get a new pairing code to reconnect.",
                                    @"편집기가 종료되었습니다. 새 연결 코드로 다시 연결하세요.",
                                    @"エディターが終了しました。新しい接続コードで再接続してください。")];
}

- (NSDictionary *)dispatchOriginalMV:(NSDictionary *)request error:(NSString **)error {
    NSString *command = request[@"command"];
    if (!validVersion(request[@"version"]) || ![command isKindOfClass:NSString.class]) {
        *error = @"Invalid original MV request.";
        return nil;
    }
    const BOOL viewportRequest = [command isEqualToString:@"viewport"];
    NSSet *commands = [NSSet setWithArray:@[@"status", @"open", @"play", @"pause", @"seek", @"close"]];
    if (!viewportRequest && ![commands containsObject:command]) {
        *error = @"Invalid original MV request.";
        return nil;
    }
    id unityController = UIApplication.sharedApplication.delegate;
    UIWindow *editor = self.window;
    const BOOL editorVisible = editor && !editor.hidden &&
        UIApplication.sharedApplication.applicationState == UIApplicationStateActive;
    const BOOL surfaceAvailable = editorVisible &&
        ![SIFASMVExportStatus()[@"busy"] boolValue] &&
        _viewport.supported(unityController, self.gameWindow, editor, self.web);
    if ([command isEqualToString:@"open"] && !surfaceAvailable) {
        *error = @"The original game viewport is unavailable.";
        return nil;
    }
    if (editorVisible) SIFASMVBindingsEditorSetVisibility(SIFASMVEditorVisible);
    NSDictionary *nativeRequest = viewportRequest ? @{@"version":@1, @"command":@"status"} : request;
    NSDictionary *result = SIFASMVBindingsEditorRequest(nativeRequest, error);
    if (!result) return nil;
    NSString *session = [result[@"session"] isKindOfClass:NSString.class] ? result[@"session"] : nil;
    const BOOL canCompose = surfaceAvailable && attachedToOriginal(result);
    if (_viewport.session() && (!canCompose || !_viewport.attached() || ![_viewport.session() isEqual:session]))
        [self restoreViewport];
    if (viewportRequest) {
        if (![session isEqual:request[@"session"]]) {
            *error = @"The original MV scene changed. Reconnect the preview.";
            return nil;
        }
        id viewport = request[@"viewport"];
        id visible = [viewport isKindOfClass:NSDictionary.class] ? viewport[@"visible"] : nil;
        const BOOL releasing = [visible isKindOfClass:NSNumber.class] && [visible isEqual:@NO];
        if ((!canCompose && !releasing) || !_viewport.update(unityController, self.gameWindow, editor, self.web, session, viewport)) {
            [self restoreViewport];
            *error = @"The original game viewport is unavailable.";
            return nil;
        }
    }
    NSMutableDictionary *extended = [result mutableCopy];
    extended[@"viewportComposited"] = @(surfaceAvailable && [result[@"available"] boolValue]);
    extended[@"viewportAttached"] = @(_viewport.attached());
    if (canCompose)
        extended[@"actions"] = [result[@"actions"] arrayByAddingObject:@"viewport"];
    if (!surfaceAvailable) {
        if (!session) extended[@"available"] = @NO;
        NSMutableArray *actions = [extended[@"actions"] mutableCopy];
        [actions removeObject:@"open"];
        extended[@"actions"] = actions;
    }
    return extended;
}

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    WKSecurityOrigin *origin = message.frameInfo.securityOrigin;
    WKWebView *web = self.web;
    if (!self.window || self.window.hidden || !self.trustedDocument || web == nil || message.webView != web ||
        controller != web.configuration.userContentController || ![message.name isEqualToString:channel] ||
        !message.frameInfo.isMainFrame || ![origin.protocol isEqualToString:@"http"] ||
        ![origin.host isEqualToString:@"127.0.0.1"] || origin.port != self.pairedPort ||
        ![self allowsURL:message.frameInfo.request.URL] || ![self allowsURL:web.URL]) return;

    NSDictionary *envelope = [message.body isKindOfClass:NSDictionary.class] ? message.body : nil;
    NSString *document = [envelope[@"document"] isKindOfClass:NSString.class] ? envelope[@"document"] : nil;
    if (![self.documentIdentifier isEqual:document]) return;
    NSString *text = [envelope[@"payload"] isKindOfClass:NSString.class] ? envelope[@"payload"] : nil;
    if (!text.length || text.length > maxRequestBytes) return;
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    if (!data.length || data.length > maxRequestBytes) return;
    id parsed = [NSJSONSerialization JSONObjectWithData:data options:0 error:nullptr];
    if (![parsed isKindOfClass:NSDictionary.class]) return;
    NSDictionary *request = parsed;
    if (!validID(request[@"id"])) return;
    NSString *error = nil;
    NSDictionary *result = [self dispatchOriginalMV:request error:&error];
    NSDictionary *response = result ? @{@"version":@1, @"id":request[@"id"], @"document":document, @"ok":@YES, @"result":result}
        : @{@"version":@1, @"id":request[@"id"], @"document":document, @"ok":@NO, @"error":error ?: @"Invalid original MV request."};
    NSData *encoded = [NSJSONSerialization dataWithJSONObject:response options:0 error:nullptr];
    if (!encoded.length) return;
    // The only substituted value is base64; no game strings or credentials
    // become JavaScript source. The document handles correlated replies.
    NSString *script = [NSString stringWithFormat:
        @"(() => {const b=window.ElichikaOriginalMvNative;"
         "const data=new TextDecoder().decode(Uint8Array.from(atob('%@'),c=>c.charCodeAt(0)));"
         "if(b&&typeof b.onmessage==='function'&&window.__sifasMVEditorDocument===JSON.parse(data).document)b.onmessage({data});})();",
         [encoded base64EncodedStringWithOptions:0]];
    [web evaluateJavaScript:script completionHandler:nil];
}
@end

@interface SIFASMVPlayCoverEditorWindowController : UIViewController
@property(nonatomic, weak) UIViewController *gameController;
@end

@implementation SIFASMVPlayCoverEditorWindowController
- (UIInterfaceOrientationMask)supportedInterfaceOrientations {
    return self.gameController ? self.gameController.supportedInterfaceOrientations
                               : [super supportedInterfaceOrientations];
}
- (BOOL)shouldAutorotate {
    return self.gameController ? self.gameController.shouldAutorotate : [super shouldAutorotate];
}
- (BOOL)prefersStatusBarHidden {
    return self.gameController ? self.gameController.prefersStatusBarHidden : [super prefersStatusBarHidden];
}
@end

void SIFASMVPresentPlayCoverEditor(UIViewController *presenter) {
    if (![NSThread isMainThread] || !SIFASMVStandaloneRunOnMac()) return;
    UIWindow *game = (presenter ?: SIFASMVStandalonePresenter()).viewIfLoaded.window;
    if (!game) return;
    static UIWindow *editor;
    if (game == editor) return;
    SIFASMVPlayCoverEditorPanel *panel = (SIFASMVPlayCoverEditorPanel *)editor.rootViewController.viewIfLoaded;
    if (panel.gameWindow != game || editor.windowScene != game.windowScene) {
        [panel exitEditor];
        UIWindowScene *scene = game.windowScene;
        editor = scene ? [[UIWindow alloc] initWithWindowScene:scene]
                       : [[UIWindow alloc] initWithFrame:game.frame];
        if (!scene && editor.screen != game.screen) editor.screen = game.screen;
        editor.windowLevel = game.windowLevel + 1;
        editor.backgroundColor = UIColor.clearColor;
        editor.opaque = NO;
        panel = [[SIFASMVPlayCoverEditorPanel alloc] initWithFrame:game.bounds];
        panel.gameWindow = game;
        SIFASMVPlayCoverEditorWindowController *root = [SIFASMVPlayCoverEditorWindowController new];
        root.gameController = game.rootViewController;
        root.view = panel;
        editor.rootViewController = root;
    }
    editor.frame = game.frame;
    [editor makeKeyAndVisible];
}
