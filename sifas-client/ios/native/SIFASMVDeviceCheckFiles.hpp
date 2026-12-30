#pragma once
#import <AVFoundation/AVFoundation.h>
#import <CommonCrypto/CommonDigest.h>
#import <UIKit/UIKit.h>
#include <dlfcn.h>
#include <mach/mach.h>
#include <sys/sysctl.h>
#include <unistd.h>
#include "SIFASMVDeviceCheckReport.hpp"
#include "SIFASMVExportLanguage.hpp"
#include "SIFASMVRegion.h"
#import "SIFASMVStandaloneAdapter.h"
#if __has_include("../../sifas-client/ci/sifas_mv_export/sifac/sifac_runtime_sync.h")
#include "../../sifas-client/ci/sifas_mv_export/sifac/sifac_runtime_sync.h"
#define ELMV_CHECK_PRODUCT "standalone (Elichika)"
#else
#include "../../ci/sifas_mv_export/sifac/sifac_runtime_sync.h"
#define ELMV_CHECK_PRODUCT "standalone (SIFAS client)"
#endif
#if defined(ELICHIKA_UNIFIED_MV_EXPORT)
#undef ELMV_CHECK_PRODUCT
#define ELMV_CHECK_PRODUCT "unified"
#endif

// Included by SIFASMVDeviceCheck.mm: what the check reads from the device and
// the files it writes. The decisions are in SIFASMVDeviceCheckPolicy.hpp.

static std::string ELMVBytes(NSString *text) { return text.UTF8String ?: ""; }

#pragma mark Memory

// used: the figure that iOS limits for an app. most: its highest value since the
// app started, which the system keeps itself. left: until that limit. 0 when it is
// not known or, for left, when nothing limits the app, as on a Mac.
struct ELMVMemory { uint64_t used, most, left; };
static ELMVMemory ELMVMemoryNow(void) {
    // Looked up while running for the same reason as in ElichikaPythonRuntime.mm.
    static size_t (*available)(void); static dispatch_once_t once;
    dispatch_once(&once, ^{
        if (!SIFASMVStandaloneRunOnMac()) available=reinterpret_cast<size_t (*)(void)>(dlsym(RTLD_DEFAULT,"os_proc_available_memory"));
    });
    ELMVMemory memory={0,0,available ? available() : 0};
    task_vm_info_data_t info={};
    mach_msg_type_number_t count=TASK_VM_INFO_COUNT;
    if (task_info(mach_task_self(),TASK_VM_INFO,reinterpret_cast<task_info_t>(&info),&count)!=KERN_SUCCESS) return memory;
    memory.used=info.phys_footprint;
    if (count>=TASK_VM_INFO_REV3_COUNT && info.ledger_phys_footprint_peak>0) memory.most=uint64_t(info.ledger_phys_footprint_peak);
    return memory;
}

#pragma mark Device

static std::string ELMVSystemValue(const char *name) {
    char text[128]={}; size_t size=sizeof(text)-1;
    return sysctlbyname(name,text,&size,nullptr,0) ? "" : text;
}
static NSString *ELMVServerAddress(void) { return [NSUserDefaults.standardUserDefaults stringForKey:@"ServerEndpoint"] ?: @""; }
// Only used to keep these names out of the report. Main thread.
static std::vector<std::string> ELMVPrivateNames(void) {
    std::vector<std::string> names={ELMVBytes(UIDevice.currentDevice.name),ELMVBytes(NSFullUserName()),ELMVBytes(NSUserName())};
    NSArray<NSString *> *home=NSHomeDirectory().pathComponents;
    const NSUInteger users=[home indexOfObject:@"Users"];
    if (users!=NSNotFound && users+1<home.count) names.push_back(ELMVBytes(home[users+1]));
    char host[256]={};
    if (!gethostname(host,sizeof(host)-1)) {
        std::string name=host;
        names.push_back(name);
        if (const size_t dot=name.find('.'); dot!=std::string::npos) names.push_back(name.substr(0,dot));
    }
    NSString *address=ELMVServerAddress();
    if (!std::strcmp(elichika::check::serverKind(ELMVBytes(address)),"other"))
        names.push_back(ELMVBytes(([NSURL URLWithString:address].host ?: address)));
    return names;
}
static void ELMVDeviceFacts(elichika::check::Report &report) {
    NSBundle *app=NSBundle.mainBundle;
    NSProcessInfo *process=NSProcessInfo.processInfo;
    const auto fact=[&](const char *name, NSString *value) { report.fact(name,ELMVBytes(value)); };
    const auto info=[&](NSString *key) { return [[app objectForInfoDictionaryKey:key] description] ?: @""; };
    fact("app.build",info(@"SIFASBuildVersion"));
    fact("app.version",[NSString stringWithFormat:@"%@ (%@)",info(@"CFBundleShortVersionString"),info(@"CFBundleVersion")]);
    report.fact("app.product",ELMV_CHECK_PRODUCT);
    report.fact("app.install",elichika::check::installedAs(getenv("LC_HOME_PATH"))); // only whether it is set
    report.fact("app.region",SIFASMV_REGION);
    fact("app.language",ELMVLanguageTag());
    std::string model=ELMVSystemValue("hw.machine");
    if (report.mac) model+=" / "+ELMVSystemValue("hw.model");
    report.fact("device.model",model);
    fact("device.system",[NSString stringWithFormat:@"%@ %@",UIDevice.currentDevice.systemName,process.operatingSystemVersionString]);
    report.fact("device.mac",report.mac ? "yes" : "no");
    report.fact("device.memory_mb",elichika::check::megabytes(process.physicalMemory));
    report.fact("device.low_power",process.lowPowerModeEnabled ? "yes" : "no");
    report.fact("device.thermal_state",std::to_string(long(process.thermalState)));
    report.fact("server",elichika::check::serverKind(ELMVBytes(ELMVServerAddress())));
}
static NSString *ELMVDocuments(void) { return NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject; }
static std::string ELMVFreeSpace(void) {
    NSNumber *space=[NSFileManager.defaultManager attributesOfFileSystemForPath:ELMVDocuments() ?: @"/" error:NULL][NSFileSystemFreeSize];
    return space ? elichika::check::megabytes(space.unsignedLongLongValue) : "";
}
// The sifac-runtime index of a set; older folders have only client.idx.
static std::string ELMVRuntimeIndex(NSString *folder) {
    if (!folder.length) return "";
    NSData *index=[NSData dataWithContentsOfFile:[folder stringByAppendingPathComponent:@"index"]];
    NSData *data=index ?: [NSData dataWithContentsOfFile:[folder stringByAppendingPathComponent:@"client.idx"]];
    if (!data) return "";
    unsigned char hash[CC_SHA256_DIGEST_LENGTH];
    CC_SHA256(data.bytes,CC_LONG(data.length),hash);
    std::string text;
    for (unsigned char byte:hash) { char hex[3]; std::snprintf(hex,sizeof(hex),"%02x",byte); text+=hex; }
    if (!index) return text+" (client.idx)";
    return text+(text==sifac_runtime::indexSha256 ? " (made for this app)" : " (made for another app version)");
}

#pragma mark Files

// Exists only while a check runs. What is in it at the next start belongs to a
// check that did not finish.
static NSURL *ELMVCheckFolder(void) {
    NSString *support=NSSearchPathForDirectoriesInDomains(NSApplicationSupportDirectory,NSUserDomainMask,YES).firstObject;
    return [[NSURL fileURLWithPath:support ?: NSTemporaryDirectory() isDirectory:YES] URLByAppendingPathComponent:@"Elichika-Device-Check" isDirectory:YES];
}
static NSURL *ELMVCheckFile(NSString *name) { return [ELMVCheckFolder() URLByAppendingPathComponent:name]; }
static NSString *const ELMVCheckState=@"state.txt", *const ELMVCheckLog=@"log.txt", *const ELMVCheckReserve=@"reserve";
static BOOL ELMVFileExists(NSURL *file) { return file && [NSFileManager.defaultManager fileExistsAtPath:file.path]; }
static NSData *ELMVData(const std::string &text) { return [NSData dataWithBytes:text.data() length:text.size()]; }
static std::string ELMVContents(NSURL *file) {
    NSData *data=[NSData dataWithContentsOfURL:file];
    return data.length ? std::string(static_cast<const char *>(data.bytes),data.length) : "";
}
static BOOL ELMVSaveCheck(const std::string &state) {
    return [ELMVData(state) writeToURL:ELMVCheckFile(ELMVCheckState) options:NSDataWritingAtomic error:NULL];
}
static void ELMVRemoveCheckFile(NSString *name) { [NSFileManager.defaultManager removeItemAtURL:ELMVCheckFile(name) error:NULL]; }
// Space for the end of a check on a phone that has become full.
static void ELMVReserveSpace(void) { [[NSMutableData dataWithLength:2<<20] writeToURL:ELMVCheckFile(ELMVCheckReserve) options:0 error:NULL]; }
// The next start must not take a finished check for one that was cut off.
static void ELMVSaveFinishedCheck(const std::string &state) {
    ELMVRemoveCheckFile(ELMVCheckReserve);
    if (!ELMVSaveCheck(state)) ELMVRemoveCheckFile(ELMVCheckState);
}
static NSString *const ELMVCheckReportPrefix=@"SIFAS-device-check-";
// The newest report in Documents.
static NSURL *ELMVLastCheckReport(void) {
    NSString *folder=ELMVDocuments();
    NSArray<NSString *> *names=[NSFileManager.defaultManager contentsOfDirectoryAtPath:folder ?: @"" error:NULL];
    names=[names filteredArrayUsingPredicate:[NSPredicate predicateWithFormat:@"SELF BEGINSWITH %@ AND SELF ENDSWITH '.zip'",ELMVCheckReportPrefix]];
    NSString *last=[names sortedArrayUsingSelector:@selector(compare:)].lastObject;
    return last ? [NSURL fileURLWithPath:[folder stringByAppendingPathComponent:last]] : nil;
}
// Local time for a file name.
static NSString *ELMVTimeName(NSDate *date) {
    NSDateFormatter *format=[NSDateFormatter new];
    format.locale=[NSLocale localeWithLocaleIdentifier:@"en_US_POSIX"]; format.dateFormat=@"yyyyMMdd-HHmmss";
    return [format stringFromDate:date];
}
// Puts everything into one file in Documents and ends the check's folder.
static NSURL *ELMVWriteCheckReport(const elichika::check::Report &report, const elichika::check::Words &say, const std::vector<std::string> &names) {
    using namespace elichika::check;
    const std::vector<File> files=reportFiles(report,say,names,ELMVContents(ELMVCheckFile(ELMVCheckLog)),
        [](const std::string &picture) { return ELMVContents(ELMVCheckFile(@(picture.c_str()))); });
    ELMVRemoveCheckFile(ELMVCheckReserve);
    NSString *name=[NSString stringWithFormat:@"%@%@.zip",ELMVCheckReportPrefix,ELMVTimeName([NSDate dateWithTimeIntervalSince1970:report.started])];
    NSString *folder=ELMVDocuments();
    NSURL *file=folder ? [NSURL fileURLWithPath:[folder stringByAppendingPathComponent:name]] : nil;
    if (!file || ![ELMVData(zip(files,report.started)) writeToURL:file options:NSDataWritingAtomic error:NULL]) return nil;
    // The state goes first: without it the next start leaves the rest alone. With
    // it, it would write this report again from what is left.
    ELMVRemoveCheckFile(ELMVCheckState);
    [NSFileManager.defaultManager removeItemAtURL:ELMVCheckFolder() error:NULL];
    return file;
}

#pragma mark Pictures

// Three stills of the finished MP4, because a picture of the running Metal view
// is not reliable. names stays nil when the file cannot be read.
struct ELMVStills { NSArray<NSString *> *names; NSString *failure, *times; double seconds; elichika::check::Say says; };
static ELMVStills ELMVCheckPictures(NSURL *movie) {
    AVURLAsset *asset=[AVURLAsset URLAssetWithURL:movie options:nil];
    AVAssetImageGenerator *generator=[AVAssetImageGenerator assetImageGeneratorWithAsset:asset];
    // Exactly these moments. By default any key frame nearby would do, three times the same one too.
    generator.requestedTimeToleranceBefore=generator.requestedTimeToleranceAfter=kCMTimeZero;
    ELMVStills stills={}; stills.seconds=CMTimeGetSeconds(asset.duration);
    NSMutableArray<NSString *> *names=[NSMutableArray new], *times=[NSMutableArray new];
    std::vector<std::vector<uint8_t>> small;
    for (int number=1;number<=3;number++) {
        NSError *error=nil; CMTime actual=kCMTimeInvalid;
        CGImageRef image=[generator copyCGImageAtTime:CMTimeMakeWithSeconds(stills.seconds*(number*3-1)/10,600) actualTime:&actual error:&error];
        if (!image) { stills.failure=error.localizedDescription ?: @""; return stills; }
        std::vector<uint8_t> gray(64*36);
        CGColorSpaceRef space=CGColorSpaceCreateDeviceGray();
        CGContextRef context=CGBitmapContextCreate(gray.data(),64,36,8,64,space,kCGImageAlphaNone);
        CGColorSpaceRelease(space);
        if (context) { CGContextDrawImage(context,CGRectMake(0,0,64,36),image); CGContextRelease(context); }
        [times addObject:[NSString stringWithFormat:@"%.2f s%s",CMTimeGetSeconds(actual),elichika::check::blankPicture(gray.data(),gray.size()) ? " empty" : ""]];
        small.push_back(std::move(gray));
        NSString *name=[NSString stringWithFormat:@"mp4-%d.jpg",number];
        NSData *data=UIImageJPEGRepresentation([UIImage imageWithCGImage:image],.85);
        CGImageRelease(image);
        if (!data || ![data writeToURL:ELMVCheckFile(name) options:NSDataWritingAtomic error:&error]) { stills.failure=error.localizedDescription ?: @""; return stills; }
        [names addObject:name];
    }
    stills.names=names; stills.times=[times componentsJoinedByString:@", "]; stills.says=elichika::check::judgePictures(small);
    return stills;
}
