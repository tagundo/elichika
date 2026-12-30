#include "mv_pack_fetch.h"
#include <algorithm>
#include <cmath>
#include <zlib.h>
#pragma once
// D88's SIFAC stage renderer in both iOS products. Include this at file scope and
// sifac_render.inc inside the anonymous namespace of SIFASMVExportBindings.mm,
// after sifac_ios_cues.inc. SIFAC_RENDER_DIR names this folder as seen from a
// directory on the compiler's -I list, because .incbin searches only those.
//
// The tables in data/ come from build_data.py and are not committed. Without them
// SIFAC_RENDER is 0 and every hook below only reports that once.
#include <math.h>
#include <pthread.h>
#include <stdarg.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <atomic>
#if __has_include("data/mv_contact.bin") && __has_include("data/lanes8.inc") && __has_include("data/focus_data.inc")
#define SIFAC_RENDER 1
static std::atomic<unsigned> stockShadowMode{0};
static void queryStockShadow(unsigned token) {
#if defined(__OBJC__) && !defined(SIFAC_RENDER_HOST_TEST)
    NSString *base=@"http://127.0.0.1:8080";
#if defined(SIFAS_STANDALONE) && !defined(ELICHIKA_UNIFIED_MV_EXPORT)
    NSString *custom=[[NSUserDefaults.standardUserDefaults stringForKey:@"ServerEndpoint"]
                       stringByTrimmingCharactersInSet:NSCharacterSet.whitespaceAndNewlineCharacterSet];
    if (custom.length) base=custom;
#endif
    NSURLComponents *url=[NSURLComponents componentsWithString:base];
    if (!url.host.length || url.password || url.user || url.query || url.fragment ||
        ![@[@"http",@"https"] containsObject:url.scheme.lowercaseString]) return;
    url.path=url.path.length>1 ? [url.path stringByAppendingPathComponent:@"sifac/runtime/stock-shadow"] : @"/sifac/runtime/stock-shadow";
    if (!url.URL) return;
    NSMutableURLRequest *req=[NSMutableURLRequest requestWithURL:url.URL
        cachePolicy:NSURLRequestReloadIgnoringLocalCacheData timeoutInterval:3];
    req.HTTPShouldHandleCookies=NO;
    [[[NSURLSession sharedSession] dataTaskWithRequest:req completionHandler:^(NSData *data, NSURLResponse *r, NSError *err) {
        if (!err && [r isKindOfClass:NSHTTPURLResponse.class] && ((NSHTTPURLResponse *)r).statusCode==200 &&
            [r.URL isEqual:req.URL] && data.length==5 && !memcmp(data.bytes,"sifac",5)) {
            unsigned expected=token;
            stockShadowMode.compare_exchange_strong(expected,token|1u);
        }
    }] resume];
#else
    (void)token;
#endif
}

#define MV_CONTACT_BLOB SIFAC_RENDER_DIR "data/mv_contact.bin"
#pragma clang diagnostic push
#pragma clang diagnostic ignored "-Wunused-function"
#include "d88/mv_contact.h"
#include "trial_pose.h"
#include "d88/hand_fan.h"
#include "d88/towel.h"
#include "d88/mv_brow.h"
#include "d88/mv_glint.h"
#include "d88/sifac_focus.h"
#include "../d88/sifac_mobile.h"
#include "d88/monitor_ahead.h"
#include "sifac_bank_file.h"
#pragma clang diagnostic pop
#else
#define SIFAC_RENDER 0
#endif

namespace {
// Called on Unity's thread only. Stage effects belong to SIFAC songs.
// Optional costume filtering and best-quality export also cover stock MVs.
// time() also runs in the menus. There it shows the SIFAC stage in the song list.
namespace sifacRender {
#if SIFAC_RENDER
namespace splitMSAA {
struct Session {
    void *owner=nullptr; // Borrowed from the export split-effect root.
    int32_t saved=0;
    bool start(void *manager,void *effect,uint32_t requested);
    bool valid() const;
    bool restore(void *retained);
};
bool refresh(void *manager,void *effect);
}
namespace msaa {
bool bind();
bool set(void *target,int32_t samples);
bool attach(void *owner,void *color,void *post,void *depth,bool cutin);
}
#endif
void attached();                    // Camera.FireOnPostRender: managed code runs on this thread, so il2cpp is up
void time();                        // TimeManager.Update, before the original
void step();                        // before the offline clock moves on, after the frame was read
void live(void *director);          // LiveDirectorBase.Update, after the original
void late(void *manager);           // LiveCoreMemberManager.LateUpdate, after the original and sifacCues::sample
void forget(const char *reason);    // the live director was replaced or is gone
bool drawing(void *camera);
bool pauseShadow();
void offline(bool enabled);         // an MP4 session starts, or its scene is being restored
bool prepare(void *target,int32_t width,int32_t height); // after the MP4 render targets exist
void *compose(void *target,bool core_output);            // the image to encode; target itself when nothing applies
}
}
