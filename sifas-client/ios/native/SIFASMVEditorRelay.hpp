// The Mac app owns the timeline. The game receives only playback controls.
// No editor credentials, profile data or arbitrary URLs are accepted.
#import "SIFASMVExportBindings.h"
@interface ELMVRelay : NSObject <NSURLSessionTaskDelegate>
@property(nonatomic,strong) NSURLSession *client;
@property(nonatomic,strong) NSURL *endpoint;
@property(nonatomic,copy) NSString *token;
@property(nonatomic,weak) UIViewController *presenter;
@end
static ELMVRelay *editorRelay;
@implementation ELMVRelay
- (void)URLSession:(NSURLSession *)session task:(NSURLSessionTask *)task
 willPerformHTTPRedirection:(NSHTTPURLResponse *)r newRequest:(NSURLRequest *)req
 completionHandler:(void (^)(NSURLRequest *))completion { completion(nil); }
- (void)stop {
    if (editorRelay!=self) return;
    editorRelay=nil;
    [_client invalidateAndCancel];
    _token=nil;
    SIFASMVBindingsEditorSetVisibility(SIFASMVEditorDetached);
}
- (void)failed {
    [self stop];
    UIAlertController *message=[UIAlertController alertControllerWithTitle:@"3D MV"
        message:ELMVText(@"Reconnect using a new code from Elichika.",@"Elichika에서 새 연결 정보를 복사해 다시 연결하세요.",@"Elichikaで新しい接続情報をコピーしてください。")
        preferredStyle:UIAlertControllerStyleAlert];
    [message addAction:[UIAlertAction actionWithTitle:@"OK" style:UIAlertActionStyleDefault handler:nil]];
    [_presenter presentViewController:message animated:YES completion:nil];
}
- (void)exchange:(NSDictionary *)body {
    if (editorRelay!=self) return;
    NSMutableURLRequest *post=[NSMutableURLRequest requestWithURL:_endpoint];
    post.HTTPMethod=@"POST";
    post.timeoutInterval=5;
    post.HTTPBody=[NSJSONSerialization dataWithJSONObject:body options:0 error:nil];
    [post setValue:@"application/json" forHTTPHeaderField:@"Content-Type"];
    [post setValue:[NSString stringWithFormat:@"http://127.0.0.1:%@",_endpoint.port] forHTTPHeaderField:@"Origin"];
    if (_token) [post setValue:_token forHTTPHeaderField:@"X-Elichika-MV"];
    [[_client dataTaskWithRequest:post completionHandler:^(NSData *bytes, NSURLResponse *response, NSError *error){
        dispatch_async(dispatch_get_main_queue(), ^{
            if (editorRelay!=self) return;
            if (UIApplication.sharedApplication.applicationState==UIApplicationStateBackground) { [self stop]; return; }
            if (error || ![response isKindOfClass:NSHTTPURLResponse.class] ||
                ((NSHTTPURLResponse *)response).statusCode!=200 || !bytes.length || bytes.length>16384) {
                [self failed]; return;
            }
            NSDictionary *msg=[NSJSONSerialization JSONObjectWithData:bytes options:0 error:nil];
            if (![msg isKindOfClass:NSDictionary.class]) { [self failed]; return; }
            if (!self.token) {
                if (![msg[@"token"] isKindOfClass:NSString.class] || [msg[@"token"] length]!=43) { [self failed]; return; }
                self.token=msg[@"token"];
                SIFASMVBindingsEditorSetVisibility(SIFASMVEditorVisible);
            }
            if (!msg[@"request"]) { [self exchange:@{}]; return; }
            NSDictionary *request=msg[@"request"];
            if (![msg[@"key"] isKindOfClass:NSString.class] || ![request isKindOfClass:NSDictionary.class] ||
                ![@[@"open",@"close",@"status",@"play",@"pause",@"seek",@"previewEdits"] containsObject:request[@"command"] ?: @""]) {
                [self failed]; return;
            }
            NSString *reason=nil;
            NSMutableDictionary *status=[SIFASMVBindingsEditorRequest(request,&reason) mutableCopy];
            if ([status[@"available"] boolValue] && [status[@"actions"] containsObject:@"open"])
                status[@"preferredRenderer"]=@"original";
            NSDictionary *reply=status ? @{@"key":msg[@"key"],@"result":status} :
                @{@"key":msg[@"key"],@"error":reason ?: @"Original MV unavailable"};
            [self exchange:@{@"reply":reply}];
        });
    }] resume];
}
@end

static void ELMVPair(UIViewController *presenter) {
    if (editorRelay) { [editorRelay stop]; return; }
    UIAlertController *panel=[UIAlertController alertControllerWithTitle:@"3D MV · Elichika"
        message:ELMVText(@"Paste the Mac pairing details within two minutes.",@"Mac 앱의 연결 정보를 2분 안에 붙여넣으세요.",@"Macの接続情報を2分以内に貼り付けてください。")
        preferredStyle:UIAlertControllerStyleAlert];
    [panel addTextFieldWithConfigurationHandler:^(UITextField *f){
        f.secureTextEntry=YES;
        f.autocorrectionType=UITextAutocorrectionTypeNo;
    }];
    [panel addAction:[UIAlertAction actionWithTitle:ELMVText(@"Cancel",@"취소",@"キャンセル") style:UIAlertActionStyleCancel handler:nil]];
    __weak UIAlertController *weak=panel;
    [panel addAction:[UIAlertAction actionWithTitle:ELMVText(@"Connect",@"연결",@"接続") style:UIAlertActionStyleDefault handler:^(UIAlertAction *action){
        NSString *input=weak.textFields.firstObject.text ?: @"";
        NSRegularExpression *pattern=[NSRegularExpression regularExpressionWithPattern:
            @"^http://127[.]0[.]0[.]1:([0-9]{4,5})/mv-studio[?]embedded=1&lang=[A-Za-z_-]+#mv\\s*([A-Za-z0-9_-]{22})$" options:0 error:nil];
        NSTextCheckingResult *match=[pattern firstMatchInString:input options:0 range:NSMakeRange(0,input.length)];
        NSInteger port=match ? [[input substringWithRange:[match rangeAtIndex:1]] integerValue] : 0;
        ELClientAfterAlert(weak,^{
            ELMVRelay *relay=[ELMVRelay new];
            relay.presenter=presenter;
            if (port<1024 || port>65535) { [relay failed]; return; }
            [editorRelay stop];
            editorRelay=relay;
            relay.endpoint=[NSURL URLWithString:[NSString stringWithFormat:@"http://127.0.0.1:%ld/playcover-editor/exchange",(long)port]];
            NSURLSessionConfiguration *cfg=NSURLSessionConfiguration.ephemeralSessionConfiguration;
            cfg.HTTPCookieStorage=nil;
            cfg.URLCredentialStorage=nil;
            cfg.connectionProxyDictionary=@{};
            relay.client=[NSURLSession sessionWithConfiguration:cfg delegate:relay delegateQueue:nil];
            [relay exchange:@{@"pair":[input substringWithRange:[match rangeAtIndex:2]]}];
        },0);
    }]];
    [presenter presentViewController:panel animated:YES completion:nil];
}
