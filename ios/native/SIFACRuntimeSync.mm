#import "SIFACRuntimeSync.h"
#if defined(SIFAS_STANDALONE)
#import <UIKit/UIKit.h>
#if __has_include("../../sifas-client/ci/sifas_mv_export/sifac/sifac_http.h")
#include "../../sifas-client/ci/sifas_mv_export/sifac/sifac_http.h"
#else
#include "../../ci/sifas_mv_export/sifac/sifac_http.h"
#endif
#include <atomic>
#include <cstdio>
#include <memory>
#include <mutex>
#import "SIFASMVExportLog.h"

// One request at a time. The answer is handed on while it arrives.
@interface SIFACRuntimeRequest : NSObject <NSURLSessionDataDelegate>
@property(nonatomic) int status;                        // 0 until the server answers
@property(nonatomic,copy) BOOL (^head)(int status);     // NO ends the request
@property(nonatomic,copy) BOOL (^body)(NSData *data);
@property(nonatomic) dispatch_semaphore_t done;
@end
@implementation SIFACRuntimeRequest
- (void)URLSession:(__unused NSURLSession *)session dataTask:(__unused NSURLSessionDataTask *)task
didReceiveResponse:(NSURLResponse *)response completionHandler:(void (^)(NSURLSessionResponseDisposition))decide {
    self.status=[response isKindOfClass:NSHTTPURLResponse.class]?int(((NSHTTPURLResponse *)response).statusCode):0;
    decide(self.head(self.status)?NSURLSessionResponseAllow:NSURLSessionResponseCancel);
}
- (void)URLSession:(__unused NSURLSession *)session dataTask:(NSURLSessionDataTask *)task didReceiveData:(NSData *)data {
    if(!self.body(data))[task cancel];
}
- (void)URLSession:(__unused NSURLSession *)session task:(__unused NSURLSessionTask *)task
didCompleteWithError:(__unused NSError *)error {
    dispatch_semaphore_signal(self.done);
}
@end

namespace {
// https:// only; see sifac_http.h.
struct Server : sifac_runtime::Transport {
    NSString *base;
    SIFACRuntimeRequest *current=[SIFACRuntimeRequest new];
    NSURLSession *session;
    explicit Server(NSString *address):base(address) {
        NSURLSessionConfiguration *configuration=NSURLSessionConfiguration.ephemeralSessionConfiguration;
        configuration.timeoutIntervalForRequest=20;
        configuration.URLCache=nil;
        session=[NSURLSession sessionWithConfiguration:configuration delegate:current delegateQueue:nil];
    }
    ~Server() override { [session invalidateAndCancel]; }
    int request(const char *path,uint64_t offset,BOOL (^head)(int),BOOL (^body)(NSData *)) {
        NSURL *url=[NSURL URLWithString:[base stringByAppendingString:@(path)]];
        if(!url)return 0;
        NSMutableURLRequest *request=[NSMutableURLRequest requestWithURL:url];
        if(offset)[request setValue:[NSString stringWithFormat:@"bytes=%llu-",(unsigned long long)offset]
               forHTTPHeaderField:@"Range"];
        current.status=0;current.head=head;current.body=body;
        current.done=dispatch_semaphore_create(0);
        [[session dataTaskWithRequest:request] resume];
        dispatch_semaphore_wait(current.done,DISPATCH_TIME_FOREVER);
        current.head=nil;current.body=nil;
        return current.status;
    }
    int get(const char *path,std::string *text,size_t limit) override {
        text->clear();
        return request(path,0,^BOOL(__unused int status) { return YES; },^BOOL(NSData *data) {
            text->append(static_cast<const char *>(data.bytes),data.length);
            return text->size()<=limit;
        });
    }
    int download(const char *path,const std::string &file,uint64_t offset,uint64_t size) override {
        const char *name=file.c_str();
        __block FILE *out=nullptr;
        __block uint64_t at=offset;
        const int status=request(path,offset,^BOOL(int answer) {
            if(answer!=200 && answer!=206)return NO;
            if(answer==200)at=0;                        // the server starts again
            out=fopen(name,at?"ab":"wb");
            return out!=nullptr;
        },^BOOL(NSData *data) {
            at+=data.length;
            return at<=size && fwrite(data.bytes,1,data.length,out)==data.length;
        });
        if(out)fclose(out);
        return status;
    }
};

std::mutex lastLock;
std::string last;                                       // how the last request ended

std::atomic<bool> busy{false};
ELSyncStatus result=ELUnknown;                            // protected by lastLock

void synchronize(bool manual) {
    // The game server of Settings > Server URL, or the one packaged in the GL Local game while that is empty.
    NSString *address=[[NSUserDefaults.standardUserDefaults stringForKey:@"ServerEndpoint"]
        stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    while([address hasSuffix:@"/"])address=[address substringToIndex:address.length-1];
#if defined(SIFAS_MV_JP)
    // Without a setting the Japanese game calls its former official server, which has no such files.
    if(!address.length) {
        const std::lock_guard<std::mutex> hold(lastLock);
        last="no server is set";
        result=ELNoServer;
        return;
    }
#endif
    if(!address.length)address=@"http://127.0.0.1:8080";
    NSString *root=[NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory,NSUserDomainMask,YES).firstObject
        stringByAppendingPathComponent:@"sifac-runtime"];
    if(!root) {
        const std::lock_guard<std::mutex> hold(lastLock);
        last="no application support directory";
        result=ELFailed;
        return;
    }
    std::string note;
    sifac_runtime::Outcome outcome;
    try {
        sifac_runtime::Http plain(address.UTF8String);
        std::unique_ptr<Server> secure;
        if(plain.host.empty())secure=std::make_unique<Server>(address);
        sifac_runtime::Transport &server=secure?static_cast<sifac_runtime::Transport &>(*secure):plain;
        outcome=sifac_runtime::sync(root.fileSystemRepresentation,server,&note,sifac_runtime::indexSha256,manual);
    } catch(...) {
        outcome=sifac_runtime::Outcome::Failed;
        note="C++ exception";
    }
    if(outcome==sifac_runtime::Outcome::Updated) {
        [[NSURL fileURLWithPath:root] setResourceValue:@YES forKey:NSURLIsExcludedFromBackupKey error:nil];
        NSLog(@"[SIFAC RUNTIME] updated");
    } else if(outcome==sifac_runtime::Outcome::Failed)NSLog(@"[SIFAC RUNTIME] not updated: %s",note.c_str());
    const std::lock_guard<std::mutex> hold(lastLock);
    result=outcome==sifac_runtime::Outcome::Failed?ELFailed:
        outcome==sifac_runtime::Outcome::None?ELNoData:ELCurrent;
    last=outcome==sifac_runtime::Outcome::Updated?"updated":outcome==sifac_runtime::Outcome::Current?"already current":
        outcome==sifac_runtime::Outcome::None?"the server has none":"not updated: "+note;
}
}

void SIFACRuntimeSyncLast(char *text,size_t size) {
    const std::lock_guard<std::mutex> hold(lastLock);
    if(size)snprintf(text,size,"%s",last.c_str());
}

static void requestSync(bool manual) {
    static NSTimeInterval next;                         // only read and written while busy
    if(busy.exchange(true))return;
    dispatch_async(dispatch_get_global_queue(QOS_CLASS_UTILITY,0),^{
        @autoreleasepool {
            if(manual || NSProcessInfo.processInfo.systemUptime>=next) {
                synchronize(manual);
                next=NSProcessInfo.processInfo.systemUptime+30;
            }
        }
        busy=false;
    });
}

void SIFACRuntimeSyncRequest(void) { requestSync(false); }

@interface ELSIFACSyncActions : NSObject
@end
@implementation ELSIFACSyncActions
+ (ELSyncStatus)sifacSyncStatus {
    if(busy.load())return ELChecking;
    const std::lock_guard<std::mutex> hold(lastLock);
    return result;
}
+ (void)refreshSifacData { requestSync(true); }
@end

__attribute__((constructor)) static void SIFACRuntimeSyncAtLaunch() {
    [NSNotificationCenter.defaultCenter addObserverForName:UIApplicationDidFinishLaunchingNotification object:nil
        queue:nil usingBlock:^(__unused NSNotification *note) { SIFACRuntimeSyncRequest(); }];
}
#endif
