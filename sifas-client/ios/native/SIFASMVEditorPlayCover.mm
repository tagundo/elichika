#import "SIFASMVEditorPlayCover.h"
#import "SIFASMVEditorWebPolicy.hpp"
#import "SIFASMVExportBindings.h"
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

BOOL canShowOriginal(NSDictionary *status) {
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
     "const bridge = Object.seal({"
       "onmessage: null,"
       "postMessage(data) {"
         "if (typeof data === 'string' && data.length <= 4096) "
           "window.webkit.messageHandlers.elichikaOriginalMv.postMessage(data);"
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

@interface SIFASMVPlayCoverEditorPanel : UIView <WKNavigationDelegate, WKScriptMessageHandler>
@property(nonatomic, strong) UIStackView *body;
@property(nonatomic, strong) UIStackView *connection;
@property(nonatomic, strong) UITextView *pairDetails;
@property(nonatomic, strong) UILabel *feedback;
@property(nonatomic, strong) UIButton *connect;
@property(nonatomic, strong) UIButton *change;
@property(nonatomic, strong) WKWebView *web;
@property(nonatomic, assign) uint16_t pairedPort;
@property(nonatomic, assign) BOOL trustedDocument;
@end

@implementation SIFASMVPlayCoverEditorPanel
- (instancetype)initWithFrame:(CGRect)frame {
    self = [super initWithFrame:frame];
    if (!self) return nil;
    self.accessibilityIdentifier = @"elichika-original-mv-editor";
    self.backgroundColor = UIColor.systemBackgroundColor;
    self.clipsToBounds = YES;
    self.layer.cornerRadius = 10;
    self.layer.borderWidth = 1;
    self.layer.borderColor = UIColor.separatorColor.CGColor;

    UILabel *heading = [UILabel new];
    heading.text = title(@"3D MV editor", @"3D MV 편집기", @"3D MVエディター");
    heading.font = [UIFont preferredFontForTextStyle:UIFontTextStyleHeadline];
    heading.adjustsFontSizeToFitWidth = YES;
    _change = textButton(title(@"Connection", @"연결", @"接続"), self, @selector(changeConnection));
    _change.hidden = YES;
    UIButton *hide = textButton(title(@"Hide", @"숨기기", @"非表示"), self, @selector(hideEditor));
    UIStackView *toolbar = [[UIStackView alloc] initWithArrangedSubviews:@[heading, _change, hide]];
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
    [NSLayoutConstraint activateConstraints:@[
        [_body.leadingAnchor constraintEqualToAnchor:self.leadingAnchor constant:12],
        [_body.trailingAnchor constraintEqualToAnchor:self.trailingAnchor constant:-12],
        [_body.topAnchor constraintEqualToAnchor:self.topAnchor constant:8],
        [_body.bottomAnchor constraintLessThanOrEqualToAnchor:self.bottomAnchor constant:-8],
    ]];
    return self;
}

- (void)hideEditor {
    [self endEditing:YES];
    // Keep an in-progress editor and its local project available from the
    // corner menu. Unity stays visible and the hidden panel cannot command it.
    self.hidden = YES;
}

- (void)changeConnection {
    self.trustedDocument = NO;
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
    [self.web.bottomAnchor constraintEqualToAnchor:self.bottomAnchor constant:-8].active = YES;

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

- (void)userContentController:(WKUserContentController *)controller didReceiveScriptMessage:(WKScriptMessage *)message {
    WKSecurityOrigin *origin = message.frameInfo.securityOrigin;
    WKWebView *web = self.web;
    if (self.hidden || !self.trustedDocument || web == nil || message.webView != web ||
        controller != web.configuration.userContentController || ![message.name isEqualToString:channel] ||
        !message.frameInfo.isMainFrame || ![origin.protocol isEqualToString:@"http"] ||
        ![origin.host isEqualToString:@"127.0.0.1"] || origin.port != self.pairedPort ||
        ![self allowsURL:message.frameInfo.request.URL] || ![self allowsURL:web.URL]) return;

    NSString *text = [message.body isKindOfClass:NSString.class] ? message.body : nil;
    if (!text.length || text.length > maxRequestBytes) return;
    NSData *data = [text dataUsingEncoding:NSUTF8StringEncoding];
    if (!data.length || data.length > maxRequestBytes) return;
    id parsed = [NSJSONSerialization JSONObjectWithData:data options:0 error:nullptr];
    if (![parsed isKindOfClass:NSDictionary.class]) return;
    NSDictionary *request = parsed;
    if (!validID(request[@"id"])) return;
    NSString *command = request[@"command"];
    NSString *error = nil;
    NSDictionary *result = nil;
    BOOL showOriginal = NO;
    if (validVersion(request[@"version"]) && [command isKindOfClass:NSString.class]) {
        NSSet *commands = [NSSet setWithArray:@[@"status", @"open", @"play", @"pause", @"seek", @"close"]];
        if ([command isEqualToString:@"show"]) {
            NSDictionary *status = SIFASMVBindingsEditorRequest(@{@"version":@1, @"command":@"status"}, &error);
            if (canShowOriginal(status) && [status[@"session"] isEqual:request[@"session"]]) {
                result = status;
                showOriginal = YES;
            } else {
                error = @"The original MV session changed. Reconnect the preview.";
            }
        } else if ([commands containsObject:command]) {
            result = SIFASMVBindingsEditorRequest(request, &error);
        }
    }
    if (canShowOriginal(result)) {
        NSMutableDictionary *supported = [result mutableCopy];
        supported[@"actions"] = [result[@"actions"] arrayByAddingObject:@"show"];
        result = supported;
    }
    NSDictionary *response = result ? @{@"version":@1, @"id":request[@"id"], @"ok":@YES, @"result":result}
        : @{@"version":@1, @"id":request[@"id"], @"ok":@NO, @"error":error ?: @"Invalid original MV request."};
    NSData *encoded = [NSJSONSerialization dataWithJSONObject:response options:0 error:nullptr];
    if (!encoded.length) return;
    // The only substituted value is base64; no game strings or credentials
    // become JavaScript source. The document handles correlated replies.
    NSString *script = [NSString stringWithFormat:
        @"(() => {const b=window.ElichikaOriginalMvNative;"
         "if(b&&typeof b.onmessage==='function')b.onmessage({data:new TextDecoder()"
         ".decode(Uint8Array.from(atob('%@'),c=>c.charCodeAt(0)))});})();",
         [encoded base64EncodedStringWithOptions:0]];
    [web evaluateJavaScript:script completionHandler:^(__unused id output, NSError *javascriptError) {
        if (showOriginal && !javascriptError && web == self.web) [self hideEditor];
    }];
}
@end

void SIFASMVPresentPlayCoverEditor(UIViewController *presenter) {
    if (![NSThread isMainThread] || !SIFASMVStandaloneRunOnMac()) return;
    UIView *gameView = (presenter ?: SIFASMVStandalonePresenter()).viewIfLoaded;
    if (!gameView.window) return;
    static __weak SIFASMVPlayCoverEditorPanel *previousPanel;
    SIFASMVPlayCoverEditorPanel *panel = previousPanel;
    if (panel.superview == gameView) {
        panel.hidden = NO;
        [gameView bringSubviewToFront:panel];
        return;
    }
    [panel removeFromSuperview];
    panel = [[SIFASMVPlayCoverEditorPanel alloc] initWithFrame:CGRectZero];
    previousPanel = panel;
    panel.translatesAutoresizingMaskIntoConstraints = NO;
    [gameView addSubview:panel];
    UILayoutGuide *safe = gameView.safeAreaLayoutGuide;
    NSLayoutConstraint *width = [panel.widthAnchor constraintEqualToAnchor:safe.widthAnchor multiplier:0.49];
    width.priority = UILayoutPriorityDefaultHigh;
    [NSLayoutConstraint activateConstraints:@[
        [panel.leadingAnchor constraintEqualToAnchor:safe.leadingAnchor constant:8],
        [panel.topAnchor constraintEqualToAnchor:safe.topAnchor constant:8],
        [panel.bottomAnchor constraintEqualToAnchor:safe.bottomAnchor constant:-8],
        [panel.widthAnchor constraintLessThanOrEqualToConstant:620],
        width,
    ]];
}
