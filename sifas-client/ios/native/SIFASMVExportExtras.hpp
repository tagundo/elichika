#pragma once
#import <AVFoundation/AVFoundation.h>
#import <UIKit/UIKit.h>
#import <VideoToolbox/VideoToolbox.h>
#include "SIFASMVExportLanguage.hpp"

// Included by SIFASMVExportSession.mm: readable copies of finished MP4s and
// the device facts that Android shows and records for an export.

static NSString *ELMVErrorText(NSError *error) {
    return error.localizedDescription ?: ELMVText(@"Unknown error.",@"알 수 없는 오류입니다.",@"不明なエラーです。");
}
static BOOL ELMVRegularFile(NSURL *file) {
    if (!file) return NO;
    NSDictionary *attributes=[NSFileManager.defaultManager attributesOfItemAtPath:file.path error:NULL];
    return [attributes[NSFileType] isEqual:NSFileTypeRegular] && [attributes[NSFileSize] unsignedLongLongValue]>0;
}

#pragma mark Saving

// The same folder names as the Android exporter uses in Downloads. Documents
// is visible in the Files app, so this copy needs no permission.
static NSString *const ELMVSaveFolder=@"sukusuta/MV";
static NSString *const ELMVSaveFilesKey=@"SIFASMVExportSaveFiles";
static NSString *const ELMVSavePhotosKey=@"SIFASMVExportSavePhotos";
static BOOL ELMVSavesFiles(void) {
    NSUserDefaults *defaults=NSUserDefaults.standardUserDefaults;
    return [defaults objectForKey:ELMVSaveFilesKey]==nil || [defaults boolForKey:ELMVSaveFilesKey];
}
// iOS ends an app that saves to Photos without this text in its Info.plist.
static BOOL ELMVPhotosAvailable(void) {
    return [NSBundle.mainBundle objectForInfoDictionaryKey:@"NSPhotoLibraryAddUsageDescription"]!=nil;
}
static BOOL ELMVSavesPhotos(void) {
    return ELMVPhotosAvailable() && [NSUserDefaults.standardUserDefaults boolForKey:ELMVSavePhotosKey];
}
static NSURL *ELMVSaveDirectory(void) {
    NSString *documents=NSSearchPathForDirectoriesInDomains(NSDocumentDirectory,NSUserDomainMask,YES).firstObject;
    return documents ? [[NSURL fileURLWithPath:documents isDirectory:YES] URLByAppendingPathComponent:ELMVSaveFolder isDirectory:YES] : nil;
}
static NSURL *ELMVSavedCopy(NSDictionary *record) {
    if (record[@"saved_folder"])return nil;
    NSString *name=record[@"saved_file"];
    if (![name isKindOfClass:NSString.class] || !name.length || ![name.lastPathComponent isEqual:name]) return nil;
    NSURL *file=[ELMVSaveDirectory() URLByAppendingPathComponent:name];
    return ELMVRegularFile(file) ? file : nil;
}
// The copy shares its storage with the private MP4 on APFS. It gets its
// readable name only when it is complete. Returns that name.
static NSString *const ELMVDestinationKey=@"SIFASMVMP4Folder.v1";
static NSDictionary *ELMVDestination(void) {
    return [NSUserDefaults.standardUserDefaults dictionaryForKey:ELMVDestinationKey];
}
static NSString *ELMVFolderLabel(void) {
    return [NSString stringWithFormat:@"%@ · %@",ELMVText(@"MP4 folder",@"MP4 저장 폴더",@"MP4 保存先"),
        ELMVDestination()[@"label"] ?: ELMVSaveFolder];
}
static NSError *ELMVFolderPermissionError(void) {
    return [NSError errorWithDomain:NSCocoaErrorDomain code:NSFileWriteNoPermissionError
        userInfo:@{NSLocalizedDescriptionKey:ELMVText(@"Choose a writable MP4 folder again.",
            @"MP4를 저장할 수 있는 폴더를 다시 선택해 주세요.",@"書き込み可能なMP4保存先を選び直してください。")}];
}
// External folders are only accessed while delivering. The app's private
// output remains the file used for previews, sharing and retry.
static BOOL ELMVFileDelivered(NSDictionary *record) {
    if ([record[@"saved_folder"] length] && [record[@"saved_file"] length])return YES;
    return ELMVSavedCopy(record)!=nil;
}
static NSString *ELMVCopyInto(NSURL *output, NSString *name, NSURL *folder, NSError **error) {
    NSFileManager *files=NSFileManager.defaultManager;
    if (!folder || ![files createDirectoryAtURL:folder withIntermediateDirectories:YES attributes:nil error:error]) return nil;
    NSURL *partial=[folder URLByAppendingPathComponent:[NSString stringWithFormat:@".%@.partial",NSUUID.UUID.UUIDString]];
    BOOL copied=[files copyItemAtURL:output toURL:partial error:error];
    for (unsigned number=1;copied && number<1000;number++) {
        NSString *candidate=@(elichika::mvNumberedName(name.UTF8String,number).c_str());
        NSURL *destination=[folder URLByAppendingPathComponent:candidate];
        if ([files moveItemAtURL:partial toURL:destination error:error]) return candidate;
        if (![files fileExistsAtPath:destination.path]) break;
    }
    [files removeItemAtURL:partial error:NULL];
    return nil;
}
static NSString *ELMVCopyToFiles(NSURL *output, NSString *name, NSDictionary *target, NSError **error) {
    if (!target)return ELMVCopyInto(output,name,ELMVSaveDirectory(),error);
    NSData *data=target[@"bookmark"];
    BOOL stale=NO;
    NSURL *folder=[data isKindOfClass:NSData.class] ? [NSURL URLByResolvingBookmarkData:data
        options:NSURLBookmarkResolutionWithoutUI relativeToURL:nil bookmarkDataIsStale:&stale error:error] : nil;
    if (!folder.isFileURL || stale || ![folder startAccessingSecurityScopedResource]) {
        if (error)*error=ELMVFolderPermissionError();
        return nil;
    }
    @try {
        __block NSString *saved=nil;
        __block NSError *failure=nil;
        NSFileCoordinator *coordinator=[[NSFileCoordinator alloc] initWithFilePresenter:nil];
        [coordinator coordinateWritingItemAtURL:folder options:NSFileCoordinatorWritingForMerging error:error byAccessor:^(NSURL *dir) {
            BOOL isDir=NO;
            if ([NSFileManager.defaultManager fileExistsAtPath:dir.path isDirectory:&isDir] && isDir)
                saved=ELMVCopyInto(output,name,dir,&failure);
        }];
        if (!saved && error && !*error)*error=failure ?: ELMVFolderPermissionError();
        return saved;
    } @finally {
        [folder stopAccessingSecurityScopedResource];
    }
}
static void ELMVRemovePartialCopies(void) {
    NSURL *folder=ELMVSaveDirectory();
    for (NSURL *child in [NSFileManager.defaultManager contentsOfDirectoryAtURL:folder includingPropertiesForKeys:nil options:0 error:NULL])
        if ([child.lastPathComponent hasPrefix:@"."] && [child.pathExtension isEqual:@"partial"])
            [NSFileManager.defaultManager removeItemAtURL:child error:NULL];
}
// facts: title, live, stage, deck, min and max (FOV), clips, id and the video settings.
static NSString *ELMVFileName(NSDictionary *facts) {
    elichika::MVFileName name;
    name.title=([facts[@"title"] precomposedStringWithCanonicalMapping] ?: @"").UTF8String;
    name.codec=([facts[@"codec"] description] ?: @"").UTF8String;
    name.identifier=([facts[@"id"] description] ?: @"").UTF8String;
    name.live=[facts[@"live"] longLongValue]; name.stage=[facts[@"stage"] longLongValue];
    name.deck=[facts[@"deck"] longLongValue]; name.clips=[facts[@"clips"] longLongValue];
    name.width=[facts[@"width"] longLongValue]; name.height=[facts[@"height"] longLongValue];
    name.fps=[facts[@"fps"] longLongValue]; name.bitrate=[facts[@"bitrate"] longLongValue];
    name.fovMinimum=[facts[@"min"] floatValue]; name.fovMaximum=[facts[@"max"] floatValue];
    return @(elichika::mvFileName(name).c_str()) ?: @"MV.mp4";
}

#pragma mark Encoder and render report

// What the device says about the chosen video. Only the actual encoder start decides.
static NSString *ELMVEncoderAdvisory(NSString *codec, int32_t width, int32_t height) {
    const CMVideoCodecType type=[codec isEqual:@"h264"] ? kCMVideoCodecType_H264 : kCMVideoCodecType_HEVC;
    NSMutableArray<NSString *> *names=[NSMutableArray new];
    CFArrayRef list=nullptr;
    if (VTCopyVideoEncoderList(nullptr,&list)==noErr && list) {
        for (NSDictionary *encoder in (__bridge NSArray *)list) {
            if ([encoder[(__bridge NSString *)kVTVideoEncoderList_CodecType] unsignedIntValue]!=type) continue;
            NSString *name=encoder[(__bridge NSString *)kVTVideoEncoderList_DisplayName] ?: codec;
            const BOOL hardware=[encoder[(__bridge NSString *)kVTVideoEncoderList_IsHardwareAccelerated] boolValue];
            [names addObject:hardware ? [name stringByAppendingString:@" (hardware)"] : name];
        }
    }
    if (list) CFRelease(list);
    CFStringRef identifier=nullptr;
    const OSStatus status=VTCopySupportedPropertyDictionaryForEncoder(width,height,type,nullptr,&identifier,nullptr);
    if (identifier) CFRelease(identifier);
    NSString *size=[NSString stringWithFormat:status==noErr ?
        ELMVText(@"%d×%d reported",@"%d×%d 지원으로 보고됨",@"%d×%d 対応と報告") :
        ELMVText(@"%d×%d not reported",@"%d×%d 지원으로 보고되지 않음",@"%d×%d 対応の報告なし"),width,height];
    return [NSString stringWithFormat:@"%@: %@",names.count ? [names componentsJoinedByString:@", "] :
        ELMVText(@"No encoder reported",@"보고된 인코더 없음",@"エンコーダーの報告なし"),size];
}
static NSURL *ELMVReportFile(NSURL *output) {
    return output ? [output URLByAppendingPathExtension:@"render-report.txt"] : nil;
}
static NSString *ELMVFactLines(NSString *heading, NSDictionary *facts) {
    NSMutableString *text=[NSMutableString stringWithFormat:@"%@\n",heading];
    for (NSString *key in [facts.allKeys sortedArrayUsingSelector:@selector(compare:)])
        [text appendFormat:@"  %@=%@\n",key,facts[key]];
    return text;
}
