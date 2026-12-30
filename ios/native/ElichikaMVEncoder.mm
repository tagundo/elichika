#include "SIFASMVExportCapabilities.h"
#import "ElichikaMVEncoder.h"
#if defined(SIFAS_STANDALONE) || defined(ELICHIKA_UNIFIED_MV_EXPORT)
#include "SIFASMVExportLanguage.hpp"
#else
// The encoder can also be linked independently in a host test.
static inline NSString *ELMVText(NSString *english, NSString *, NSString *) { return english; }
#endif
#import <AVFoundation/AVFoundation.h>
#import <AudioToolbox/AudioToolbox.h>
#import <CoreMedia/CoreMedia.h>
#import <CoreVideo/CoreVideo.h>
#import <VideoToolbox/VideoToolbox.h>
#include <cerrno>
#include <cmath>
#include <cstring>
#include <limits>
#include <stdio.h>

static NSString *const ELMVEncoderErrorDomain=@"ElichikaMVEncoder";
static NSError *ELMVError(NSInteger code, NSString *message, NSError *underlying=nil) {
    NSMutableDictionary *info=[@{NSLocalizedDescriptionKey:message} mutableCopy];
    if (underlying) info[NSUnderlyingErrorKey]=underlying;
    return [NSError errorWithDomain:ELMVEncoderErrorDomain code:code userInfo:info];
}

@implementation ELMVEncoderConfiguration
- (instancetype)init {
    if ((self=[super init])) {
        _width=1920; _height=1080; _fpsNumerator=30; _fpsDenominator=1;
        _codec=@"h264"; _videoBitRate=12000000;
        _audioSampleRate=48000; _audioChannels=2; _audioBitRate=192000;
    }
    return self;
}
- (id)copyWithZone:(NSZone *)zone {
    ELMVEncoderConfiguration *copy=[[[self class] allocWithZone:zone] init];
    copy.width=_width; copy.height=_height; copy.fpsNumerator=_fpsNumerator;
    copy.fpsDenominator=_fpsDenominator; copy.frameCount=_frameCount;
    copy.codec=_codec; copy.videoBitRate=_videoBitRate;
    copy.audioSampleRate=_audioSampleRate; copy.audioChannels=_audioChannels;
    copy.audioSampleCount=_audioSampleCount; copy.audioBitRate=_audioBitRate;
    return copy;
}
@end

@implementation ELMVPixelFrame {
    CVPixelBufferRef _pixelBuffer;
    NSUInteger _rowBytes;
}
- (instancetype)initWithPixelBuffer:(CVPixelBufferRef)pixelBuffer {
    if (!pixelBuffer) return nil;
    if ((self=[super init])) {
        _pixelBuffer=CVPixelBufferRetain(pixelBuffer);
        _rowBytes=CVPixelBufferGetBytesPerRow(pixelBuffer);
    }
    return self;
}
- (void)dealloc { if (_pixelBuffer) CVPixelBufferRelease(_pixelBuffer); }
- (CVPixelBufferRef)pixelBuffer { return _pixelBuffer; }
- (NSUInteger)rowBytes { return _rowBytes; }
@end

@interface ELMVEncoder () {
    AVAssetWriter *_writer;
    AVAssetWriterInput *_video;
    AVAssetWriterInput *_audio;
    AVAssetWriterInputPixelBufferAdaptor *_adaptor;
    CMAudioFormatDescriptionRef _pcmFormat;
    ELMVEncoderConfiguration *_configuration;
    int64_t _acceptedVideoFrames;
    int64_t _acceptedAudioSamples;
    NSError *_failure;
    NSString *_backpressureReason;
    NSURL *_outputURL;
    NSURL *_partialURL;
    BOOL _finishing;
    BOOL _completed;
    BOOL _videoFinished;
    BOOL _audioFinished;
    dispatch_queue_t _callbackQueue;
    void (^_completion)(NSURL *,NSError *);
}
- (void)failLocked:(NSError *)error;
- (void)deliverLocked:(NSURL *)output error:(NSError *)error;
- (ELMVAppendResult)appendPixelBufferLocked:(CVPixelBufferRef)pixel frameIndex:(int64_t)frameIndex;
@end

@implementation ELMVEncoder
- (void)dealloc {
    if (_pcmFormat) CFRelease(_pcmFormat);
    // Dropping an unfinished session cannot leave a partial export behind.
    if (!_completed) {
        [_writer cancelWriting];
        if (_partialURL) [NSFileManager.defaultManager removeItemAtURL:_partialURL error:NULL];
    }
}
- (int64_t)acceptedVideoFrames { @synchronized(self) { return _acceptedVideoFrames; } }
- (int64_t)acceptedAudioSamples { @synchronized(self) { return _acceptedAudioSamples; } }
- (NSError *)failure { @synchronized(self) { return _failure; } }
- (NSString *)backpressureReason { @synchronized(self) { return _backpressureReason; } }
- (NSString *)writerStatus {
    @synchronized(self) {
        switch (_writer.status) {
            case AVAssetWriterStatusUnknown: return @"unknown";
            case AVAssetWriterStatusWriting: return @"writing";
            case AVAssetWriterStatusCompleted: return @"completed";
            case AVAssetWriterStatusFailed: return @"failed";
            case AVAssetWriterStatusCancelled: return @"cancelled";
        }
    }
    return @"unrecognized";
}
- (NSURL *)outputURL { return _outputURL; }
- (NSURL *)partialURL { return _partialURL; }

+ (instancetype)encoderWithConfiguration:(ELMVEncoderConfiguration *)configuration
                               outputURL:(NSURL *)outputURL error:(NSError **)error {
    auto reject=[&](NSError *problem) -> ELMVEncoder * { if (error) *error=problem; return nil; };
    if (NSThread.isMainThread) return reject(ELMVError(1,ELMVText(@"Start MP4 encoding on the export worker, away from the UI thread.",@"MP4 인코딩은 화면 처리와 분리된 내보내기 작업에서 시작해야 합니다.",@"MP4のエンコードは画面処理とは別の書き出し処理で開始してください。")));
    ELMVEncoderConfiguration *c=[configuration copy];
    if (!c || ![@[@"h264",@"hevc"] containsObject:c.codec])
        return reject(ELMVError(2,ELMVText(@"Choose H.264 or HEVC for MP4 export.",@"MP4 코덱은 H.264 또는 HEVC를 선택하세요.",@"MP4にはH.264またはHEVCを選んでください。")));
    if (c.width<16 || c.height<16 || c.width%2 || c.height%2 ||
#if defined(SIFAS_MV_PLAYCOVER)
        c.width>INT32_MAX || c.height>INT32_MAX || c.width>NSUInteger(INT32_MAX)/4/c.height ||
#else
        c.width>7680 || c.height>4320 ||
#endif
        c.fpsNumerator<=0 || c.fpsDenominator<=0 ||
#if !defined(SIFAS_MV_PLAYCOVER)
        (double)c.fpsNumerator/c.fpsDenominator>120 ||
#endif
        c.frameCount<=0 || c.frameCount>INT64_MAX/c.fpsDenominator ||
#if defined(SIFAS_MV_PLAYCOVER)
        !c.videoBitRate || c.videoBitRate>NSUInteger(INT64_MAX) ||
#else
        c.videoBitRate<10000 || c.videoBitRate>200000000 ||
#endif
        (c.audioSampleRate!=44100 && c.audioSampleRate!=48000) ||
        (c.audioChannels!=1 && c.audioChannels!=2) || c.audioSampleCount<=0 ||
        c.audioBitRate<32000 || c.audioBitRate>512000)
        return reject(ELMVError(3,ELMVText(@"The MP4 dimensions, frame rate, duration or audio format are outside the supported limits.",@"MP4 크기, 프레임 속도, 길이 또는 오디오 형식이 지원 범위를 벗어났습니다.",@"MP4のサイズ、フレームレート、長さ、音声形式のいずれかが対応範囲外です。")));
    CMTime duration=CMTimeMake(c.frameCount*c.fpsDenominator,c.fpsNumerator);
    CMTime audioEnd=CMTimeMake(c.audioSampleCount,c.audioSampleRate);
    // The final PCM sample may straddle the exact video boundary, by <1 sample.
    CMTime audioBeforeEnd=CMTimeMake(c.audioSampleCount-1,c.audioSampleRate);
    if (CMTimeCompare(audioEnd,duration)<0 || CMTimeCompare(audioBeforeEnd,duration)>=0)
        return reject(ELMVError(4,ELMVText(@"The PCM sample count must cover the exact video duration, rounded up to one audio sample.",@"PCM 샘플 수는 영상 길이를 샘플 단위로 올림한 값과 일치해야 합니다.",@"PCMのサンプル数は映像の長さをサンプル単位で切り上げた値と一致する必要があります。")));
    if (!outputURL.isFileURL || !outputURL.path.isAbsolutePath ||
        ![outputURL.pathExtension.lowercaseString isEqual:@"mp4"])
        return reject(ELMVError(5,ELMVText(@"The export destination must be an absolute local MP4 file URL.",@"저장 위치에는 기기 내 MP4 파일의 절대 URL이 필요합니다.",@"保存先には端末内のMP4ファイルの絶対URLが必要です。")));
    BOOL directory=NO;
    if (![NSFileManager.defaultManager fileExistsAtPath:outputURL.URLByDeletingLastPathComponent.path isDirectory:&directory] || !directory)
        return reject(ELMVError(6,ELMVText(@"The MP4 export folder does not exist.",@"MP4 저장 폴더가 없습니다.",@"MP4の保存フォルダがありません。")));
    if ([NSFileManager.defaultManager fileExistsAtPath:outputURL.path])
        return reject(ELMVError(7,ELMVText(@"An export already exists at this destination. Choose a new filename.",@"이미 같은 이름의 파일이 있습니다. 다른 파일 이름을 선택하세요.",@"同名のファイルがあります。別のファイル名を選んでください。")));
    VTCompressionSessionRef codecProbe=NULL;
    OSStatus codecStatus=VTCompressionSessionCreate(kCFAllocatorDefault,(int32_t)c.width,(int32_t)c.height,
        [c.codec isEqual:@"hevc"] ? kCMVideoCodecType_HEVC : kCMVideoCodecType_H264,
        NULL,NULL,NULL,NULL,NULL,&codecProbe);
    if (codecProbe) { VTCompressionSessionInvalidate(codecProbe); CFRelease(codecProbe); }
    if (codecStatus!=noErr)
        return reject(ELMVError(27,[NSString stringWithFormat:ELMVText(@"The requested %@ encoder is unavailable on this device (%d).",@"이 기기에서는 %@ 인코더를 사용할 수 없습니다(%d).",@"この端末では%@エンコーダーを使用できません（%d）。"),c.codec,(int)codecStatus]));
    ELMVEncoder *encoder=[ELMVEncoder new]; encoder->_configuration=c; encoder->_outputURL=[outputURL copy];
    NSString *partialName=[NSString stringWithFormat:@".%@.%@.partial.mp4",outputURL.lastPathComponent,NSUUID.UUID.UUIDString];
    encoder->_partialURL=[outputURL.URLByDeletingLastPathComponent URLByAppendingPathComponent:partialName];
    NSError *problem=nil;
    encoder->_writer=[[AVAssetWriter alloc] initWithURL:encoder->_partialURL fileType:AVFileTypeMPEG4 error:&problem];
    if (!encoder->_writer) return reject(ELMVError(8,ELMVText(@"Could not create the MP4 file in the export folder.",@"저장 폴더에 MP4 파일을 만들 수 없습니다.",@"保存フォルダにMP4ファイルを作成できません。"),problem));
    encoder->_writer.movieTimeScale=c.fpsNumerator;
    NSDictionary *videoSettings=@{
        AVVideoCodecKey:[c.codec isEqual:@"hevc"] ? AVVideoCodecTypeHEVC : AVVideoCodecTypeH264,
        AVVideoWidthKey:@(c.width), AVVideoHeightKey:@(c.height),
        AVVideoCompressionPropertiesKey:@{AVVideoAverageBitRateKey:@(c.videoBitRate),
            AVVideoExpectedSourceFrameRateKey:@((double)c.fpsNumerator/c.fpsDenominator),
            AVVideoAllowFrameReorderingKey:@NO},
        // Source is display-referred sRGB; make the transfer conversion explicit.
        AVVideoColorPropertiesKey:@{AVVideoColorPrimariesKey:AVVideoColorPrimaries_ITU_R_709_2,
            AVVideoTransferFunctionKey:AVVideoTransferFunction_ITU_R_709_2,
            AVVideoYCbCrMatrixKey:AVVideoYCbCrMatrix_ITU_R_709_2}};
    NSDictionary *audioSettings=@{AVFormatIDKey:@(kAudioFormatMPEG4AAC),
        AVSampleRateKey:@(c.audioSampleRate), AVNumberOfChannelsKey:@(c.audioChannels),
        AVEncoderBitRateKey:@(c.audioBitRate)};
    if (![encoder->_writer canApplyOutputSettings:videoSettings forMediaType:AVMediaTypeVideo])
        return reject(ELMVError(9,[NSString stringWithFormat:ELMVText(@"The requested %@ video format is unavailable for these dimensions and frame rate.",@"%@ 형식은 선택한 해상도와 프레임 속도를 지원하지 않습니다.",@"%@形式では指定した解像度とフレームレートを使用できません。"),c.codec]));
    if (![encoder->_writer canApplyOutputSettings:audioSettings forMediaType:AVMediaTypeAudio])
        return reject(ELMVError(10,ELMVText(@"AAC encoding is unavailable for the requested PCM format.",@"선택한 PCM 형식으로 AAC 인코딩을 할 수 없습니다.",@"指定したPCM形式ではAACにエンコードできません。")));
    encoder->_video=[AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeVideo outputSettings:videoSettings];
    encoder->_audio=[AVAssetWriterInput assetWriterInputWithMediaType:AVMediaTypeAudio outputSettings:audioSettings];
    encoder->_video.mediaTimeScale=c.fpsNumerator;
    // A framework-selected chunk may need a longer audio lead than the bounded
    // offline pump supplies. Request small chunks on both tracks so mux
    // interleaving cannot wait for a default multi-frame/second-sized chunk.
    encoder->_video.preferredMediaChunkDuration=CMTimeMake(1,10);
    encoder->_audio.preferredMediaChunkDuration=CMTimeMake(1,10);
    encoder->_video.expectsMediaDataInRealTime=NO; encoder->_audio.expectsMediaDataInRealTime=NO;
    if (![encoder->_writer canAddInput:encoder->_video] || ![encoder->_writer canAddInput:encoder->_audio])
        return reject(ELMVError(11,ELMVText(@"The MP4 writer could not attach its video and AAC tracks.",@"MP4에 영상과 AAC 트랙을 추가하지 못했습니다.",@"MP4に映像とAACのトラックを追加できませんでした。")));
    [encoder->_writer addInput:encoder->_video]; [encoder->_writer addInput:encoder->_audio];
    encoder->_adaptor=[AVAssetWriterInputPixelBufferAdaptor assetWriterInputPixelBufferAdaptorWithAssetWriterInput:encoder->_video
        sourcePixelBufferAttributes:@{(id)kCVPixelBufferPixelFormatTypeKey:@(kCVPixelFormatType_32BGRA),
            (id)kCVPixelBufferWidthKey:@(c.width),(id)kCVPixelBufferHeightKey:@(c.height),
            (id)kCVPixelBufferIOSurfacePropertiesKey:@{}}];
    AudioStreamBasicDescription pcm={};
    pcm.mSampleRate=c.audioSampleRate; pcm.mFormatID=kAudioFormatLinearPCM;
    pcm.mFormatFlags=kLinearPCMFormatFlagIsSignedInteger|kLinearPCMFormatFlagIsPacked;
    pcm.mBytesPerPacket=(UInt32)c.audioChannels*2; pcm.mFramesPerPacket=1;
    pcm.mBytesPerFrame=pcm.mBytesPerPacket; pcm.mChannelsPerFrame=(UInt32)c.audioChannels; pcm.mBitsPerChannel=16;
    OSStatus formatStatus=CMAudioFormatDescriptionCreate(kCFAllocatorDefault,&pcm,0,NULL,0,NULL,NULL,&encoder->_pcmFormat);
    if (formatStatus!=noErr) return reject(ELMVError(12,[NSString stringWithFormat:ELMVText(@"Could not describe PCM audio (%d).",@"PCM 오디오 형식 정보를 만들 수 없습니다(%d).",@"PCM音声の形式情報を作成できません（%d）。"),(int)formatStatus]));
    if (![encoder->_writer startWriting])
        return reject(ELMVError(13,ELMVText(@"The device could not start the requested video/AAC encoder.",@"이 기기에서 영상 또는 AAC 인코더를 시작하지 못했습니다.",@"この端末で映像またはAACのエンコーダーを開始できませんでした。"),encoder->_writer.error));
    [encoder->_writer startSessionAtSourceTime:kCMTimeZero];
    if (!encoder->_adaptor.pixelBufferPool) {
        [encoder failLocked:ELMVError(14,ELMVText(@"The video encoder did not create its bounded pixel-buffer pool.",@"영상 인코더가 크기가 제한된 픽셀 버퍼 풀을 만들지 못했습니다.",@"映像エンコーダーが上限付きのピクセルバッファプールを作成できませんでした。"))];
        return reject(encoder.failure);
    }
    return encoder;
}

- (void)deliverLocked:(NSURL *)output error:(NSError *)error {
    void (^callback)(NSURL *,NSError *)=_completion;
    dispatch_queue_t queue=_callbackQueue;
    _completion=nil; _callbackQueue=nil;
    if (callback) dispatch_async(queue,^{ callback(output,error); });
}
- (void)failLocked:(NSError *)error {
    if (_completed) return;
    if (!_failure) _failure=error;
    [_writer cancelWriting];
    [NSFileManager.defaultManager removeItemAtURL:_partialURL error:NULL];
    [self deliverLocked:nil error:_failure];
}
- (BOOL)writableLocked {
    if (_failure || _completed || _finishing) return NO;
    if (_writer.status!=AVAssetWriterStatusWriting) {
        [self failLocked:ELMVError(15,ELMVText(@"MP4 encoding stopped before all samples were written.",@"모든 샘플을 기록하기 전에 MP4 인코딩이 멈췄습니다.",@"全サンプルの書き込み前にMP4のエンコードが停止しました。"),_writer.error)]; return NO;
    }
    return YES;
}
- (ELMVAppendResult)appendPixelBufferLocked:(CVPixelBufferRef)pixel frameIndex:(int64_t)frameIndex {
    CVBufferSetAttachment(pixel,kCVImageBufferColorPrimariesKey,kCVImageBufferColorPrimaries_ITU_R_709_2,kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(pixel,kCVImageBufferTransferFunctionKey,kCVImageBufferTransferFunction_sRGB,kCVAttachmentMode_ShouldPropagate);
    CVBufferSetAttachment(pixel,kCVImageBufferYCbCrMatrixKey,kCVImageBufferYCbCrMatrix_ITU_R_709_2,kCVAttachmentMode_ShouldPropagate);
    CMTime time=CMTimeMake(frameIndex*_configuration.fpsDenominator,_configuration.fpsNumerator);
    BOOL appended=[_adaptor appendPixelBuffer:pixel withPresentationTime:time];
    if (!appended) {
        [self failLocked:ELMVError(19,ELMVText(@"The video encoder rejected a complete rendered frame.",@"영상 인코더가 렌더링을 마친 프레임을 받지 못했습니다.",@"映像エンコーダーが描画済みフレームを受け付けませんでした。"),_writer.error)];
        return ELMVAppendFailed;
    }
    ++_acceptedVideoFrames; _backpressureReason=nil;
    if (_acceptedVideoFrames==_configuration.frameCount) { [_video markAsFinished]; _videoFinished=YES; }
    return ELMVAppendAccepted;
}
- (ELMVAppendResult)appendPixelBuffer:(CVPixelBufferRef)pixel frameIndex:(int64_t)frameIndex {
    @autoreleasepool {
    @synchronized(self) {
        if (![self writableLocked]) return ELMVAppendFailed;
        const size_t packed=_configuration.width*4;
        const size_t stride=pixel ? CVPixelBufferGetBytesPerRow(pixel) : 0;
        if (NSThread.isMainThread || frameIndex!=_acceptedVideoFrames || frameIndex>=_configuration.frameCount ||
            !pixel || CVPixelBufferIsPlanar(pixel) || CVPixelBufferGetPixelFormatType(pixel)!=kCVPixelFormatType_32BGRA ||
            CVPixelBufferGetWidth(pixel)!=_configuration.width || CVPixelBufferGetHeight(pixel)!=_configuration.height ||
            stride<packed || stride>SIZE_MAX/_configuration.height || CVPixelBufferGetDataSize(pixel)<stride*_configuration.height) {
            [self failLocked:ELMVError(16,ELMVText(@"A video pixel buffer had an invalid index, BGRA layout or dimensions, or arrived on the UI thread.",@"픽셀 버퍼의 순서, BGRA 배치, 크기 또는 처리 스레드가 올바르지 않습니다.",@"ピクセルバッファの順序、BGRA配置、サイズ、処理スレッドのいずれかが正しくありません。"))];
            return ELMVAppendFailed;
        }
        if (!_video.readyForMoreMediaData) { _backpressureReason=@"video-input-not-ready"; return ELMVAppendRetry; }
        return [self appendPixelBufferLocked:pixel frameIndex:frameIndex];
    }
    }
}
- (ELMVAppendResult)appendBGRA:(NSData *)data rowBytes:(NSUInteger)rowBytes frameIndex:(int64_t)frameIndex {
    @autoreleasepool {
    @synchronized(self) {
        if (![self writableLocked]) return ELMVAppendFailed;
        NSUInteger packed=_configuration.width*4;
        if (NSThread.isMainThread || frameIndex!=_acceptedVideoFrames || frameIndex>=_configuration.frameCount ||
            rowBytes<packed || rowBytes>NSUIntegerMax/_configuration.height || data.length<rowBytes*_configuration.height) {
            [self failLocked:ELMVError(16,ELMVText(@"A video frame had an invalid index, row stride or byte length, or arrived on the UI thread.",@"영상 프레임의 순서, 행 간격, 바이트 수 또는 처리 스레드가 올바르지 않습니다.",@"映像フレームの順序、行間隔、バイト数、処理スレッドのいずれかが正しくありません。"))];
            return ELMVAppendFailed;
        }
        if (!_video.readyForMoreMediaData) { _backpressureReason=@"video-input-not-ready"; return ELMVAppendRetry; }
        CVPixelBufferRef pixel=NULL;
        CVReturn status=CVPixelBufferPoolCreatePixelBufferWithAuxAttributes(kCFAllocatorDefault,_adaptor.pixelBufferPool,
            (__bridge CFDictionaryRef)@{(id)kCVPixelBufferPoolAllocationThresholdKey:@3},&pixel);
        if (status==kCVReturnWouldExceedAllocationThreshold) { _backpressureReason=@"three-video-buffers-retained"; return ELMVAppendRetry; }
        if (status!=kCVReturnSuccess || !pixel) {
            [self failLocked:ELMVError(17,[NSString stringWithFormat:ELMVText(@"Could not allocate a video buffer (%d).",@"영상 버퍼를 할당할 수 없습니다(%d).",@"映像バッファを確保できません（%d）。"),(int)status])];
            return ELMVAppendFailed;
        }
        status=CVPixelBufferLockBaseAddress(pixel,0);
        if (status!=kCVReturnSuccess) {
            CVPixelBufferRelease(pixel);
            [self failLocked:ELMVError(18,ELMVText(@"Could not map the video buffer for its final rendered image.",@"최종 렌더링 이미지를 쓸 영상 버퍼에 접근할 수 없습니다.",@"最終描画画像用の映像バッファにアクセスできません。"))]; return ELMVAppendFailed;
        }
        uint8_t *destination=(uint8_t *)CVPixelBufferGetBaseAddress(pixel);
        const uint8_t *source=(const uint8_t *)data.bytes;
        size_t destinationStride=CVPixelBufferGetBytesPerRow(pixel);
        // The BGRA contract already supplies the final opaque composite.
        for (NSUInteger y=0;y<_configuration.height;y++) {
            memcpy(destination+y*destinationStride,source+y*rowBytes,packed);
        }
        CVPixelBufferUnlockBaseAddress(pixel,0);
        ELMVAppendResult result=[self appendPixelBufferLocked:pixel frameIndex:frameIndex];
        CVPixelBufferRelease(pixel);
        return result;
    }
    }
}
- (ELMVAppendResult)appendPCM16:(NSData *)data firstSample:(int64_t)firstSample {
    @autoreleasepool {
    @synchronized(self) {
        if (![self writableLocked]) return ELMVAppendFailed;
        NSUInteger bytesPerFrame=_configuration.audioChannels*2;
        NSUInteger samples=data.length/bytesPerFrame;
        if (NSThread.isMainThread || firstSample!=_acceptedAudioSamples || !samples || samples>8192 ||
            data.length%bytesPerFrame || firstSample>_configuration.audioSampleCount ||
            samples>(uint64_t)(_configuration.audioSampleCount-firstSample)) {
            [self failLocked:ELMVError(20,ELMVText(@"A PCM chunk had an invalid sample index, byte length or size, or arrived on the UI thread.",@"PCM 데이터의 샘플 순서, 바이트 수, 크기 또는 처리 스레드가 올바르지 않습니다.",@"PCMデータのサンプル順序、バイト数、サイズ、処理スレッドのいずれかが正しくありません。"))];
            return ELMVAppendFailed;
        }
        if (!_audio.readyForMoreMediaData) { _backpressureReason=@"audio-input-not-ready"; return ELMVAppendRetry; }
        CMBlockBufferRef block=NULL; CMSampleBufferRef buffer=NULL;
        OSStatus status=CMBlockBufferCreateWithMemoryBlock(kCFAllocatorDefault,NULL,data.length,kCFAllocatorDefault,NULL,0,data.length,0,&block);
        if (status==noErr) status=CMBlockBufferReplaceDataBytes(data.bytes,block,0,data.length);
        CMSampleTimingInfo timing={CMTimeMake(1,_configuration.audioSampleRate),CMTimeMake(firstSample,_configuration.audioSampleRate),kCMTimeInvalid};
        size_t sampleBytes=bytesPerFrame;
        if (status==noErr) status=CMSampleBufferCreateReady(kCFAllocatorDefault,block,_pcmFormat,samples,1,&timing,1,&sampleBytes,&buffer);
        if (block) CFRelease(block);
        if (status!=noErr || !buffer) {
            if (buffer) CFRelease(buffer);
            [self failLocked:ELMVError(21,[NSString stringWithFormat:ELMVText(@"Could not create a PCM audio sample buffer (%d).",@"PCM 오디오 샘플 버퍼를 만들 수 없습니다(%d).",@"PCM音声のサンプルバッファを作成できません（%d）。"),(int)status])];
            return ELMVAppendFailed;
        }
        BOOL appended=[_audio appendSampleBuffer:buffer]; CFRelease(buffer);
        if (!appended) {
            [self failLocked:ELMVError(22,ELMVText(@"The AAC encoder rejected a PCM audio chunk.",@"AAC 인코더가 PCM 오디오 데이터를 받지 못했습니다.",@"AACエンコーダーがPCM音声データを受け付けませんでした。"),_writer.error)]; return ELMVAppendFailed;
        }
        _acceptedAudioSamples+=(int64_t)samples; _backpressureReason=nil;
        if (_acceptedAudioSamples==_configuration.audioSampleCount) { [_audio markAsFinished]; _audioFinished=YES; }
        return ELMVAppendAccepted;
    }
    }
}
- (void)finishOnQueue:(dispatch_queue_t)callbackQueue completion:(void (^)(NSURL *,NSError *))completion {
    @synchronized(self) {
        if (_finishing || _completed) {
            NSError *problem=ELMVError(23,ELMVText(@"This MP4 export has already been finalized or is finishing.",@"이 MP4는 이미 내보냈거나 마무리하는 중입니다.",@"このMP4は書き出し済みか、終了処理中です。"));
            dispatch_async(callbackQueue,^{ completion(nil,problem); }); return;
        }
        _callbackQueue=callbackQueue; _completion=[completion copy];
        if (_failure) { [self deliverLocked:nil error:_failure]; return; }
        if (NSThread.isMainThread || _acceptedVideoFrames!=_configuration.frameCount || _acceptedAudioSamples!=_configuration.audioSampleCount) {
            [self failLocked:ELMVError(24,ELMVText(@"MP4 finalization requires every planned video frame and PCM sample on the export worker.",@"MP4를 완성하려면 내보내기 작업에서 예정된 영상 프레임과 PCM 샘플을 모두 기록해야 합니다.",@"MP4を完成させるには予定した全映像フレームとPCMサンプルを書き出す必要があります。"))]; return;
        }
        _finishing=YES;
        if (!_videoFinished) { [_video markAsFinished]; _videoFinished=YES; }
        if (!_audioFinished) { [_audio markAsFinished]; _audioFinished=YES; }
        [_writer endSessionAtSourceTime:CMTimeMake(_configuration.frameCount*_configuration.fpsDenominator,_configuration.fpsNumerator)];
        [_writer finishWritingWithCompletionHandler:^{
            @synchronized(self) {
                if (self->_failure) { [self deliverLocked:nil error:self->_failure]; return; }
                if (self->_writer.status!=AVAssetWriterStatusCompleted) {
                    [self failLocked:ELMVError(25,ELMVText(@"The MP4 writer could not finish the video and AAC tracks.",@"MP4의 영상과 AAC 트랙을 마무리하지 못했습니다.",@"MP4の映像とAACトラックを完成できませんでした。"),self->_writer.error)]; return;
                }
                if (renamex_np(self->_partialURL.fileSystemRepresentation,self->_outputURL.fileSystemRepresentation,RENAME_EXCL)!=0) {
                    NSError *underlying=[NSError errorWithDomain:NSPOSIXErrorDomain code:errno userInfo:nil];
                    [self failLocked:ELMVError(26,ELMVText(@"Could not publish the completed MP4 without replacing an existing file.",@"기존 파일을 덮어쓰지 않고 완성한 MP4를 저장할 수 없습니다.",@"既存ファイルを上書きせずに完成したMP4を保存できません。"),underlying)]; return;
                }
                self->_completed=YES; [self deliverLocked:self->_outputURL error:nil];
            }
        }];
    }
}
- (void)cancel { @synchronized(self) { [self failLocked:ELMVError(NSUserCancelledError,ELMVText(@"MV export was cancelled.",@"MV 내보내기를 취소했습니다.",@"MVの書き出しをキャンセルしました。"))]; } }
@end

static BOOL ELMVLocalMP4(NSURL *url) {
    return url.isFileURL && url.path.isAbsolutePath && [url.pathExtension.lowercaseString isEqual:@"mp4"];
}

static AVURLAsset *ELMVCombinationAsset(NSURL *url) {
    return [AVURLAsset URLAssetWithURL:url options:@{AVURLAssetPreferPreciseDurationAndTimingKey:@YES}];
}

static id ELMVTrackFormat(AVAssetTrack *track) {
    NSArray *formats=track.formatDescriptions;
    return formats.count==1 ? formats.firstObject : nil;
}

static int32_t ELMVAACSampleRate(id description, UInt32 *channels) {
    CMFormatDescriptionRef format=(__bridge CMFormatDescriptionRef)description;
    if (!format || CMFormatDescriptionGetMediaSubType(format)!=kAudioFormatMPEG4AAC) return 0;
    const AudioStreamBasicDescription *audio=CMAudioFormatDescriptionGetStreamBasicDescription(format);
    if (!audio || (audio->mSampleRate!=44100 && audio->mSampleRate!=48000) ||
        (audio->mChannelsPerFrame!=1 && audio->mChannelsPerFrame!=2)) return 0;
    *channels=audio->mChannelsPerFrame;
    return (int32_t)audio->mSampleRate;
}

static BOOL ELMVTimeClose(CMTime a, CMTime b, CMTime tolerance) {
    return CMTIME_IS_NUMERIC(a) && CMTIME_IS_NUMERIC(b) &&
           CMTimeCompare(CMTimeAbsoluteValue(CMTimeSubtract(a,b)),tolerance)<=0;
}

static BOOL ELMVTrackSpans(AVAssetTrack *track, CMTime duration, CMTime tolerance) {
    CMTimeRange bounds=track.timeRange;
    if (!ELMVTimeClose(bounds.start,kCMTimeZero,tolerance) ||
        !ELMVTimeClose(CMTimeRangeGetEnd(bounds),duration,tolerance)) return NO;
    CMTime end=kCMTimeZero;
    BOOL hasMedia=NO;
    for (AVAssetTrackSegment *segment in track.segments) {
        CMTimeRange target=segment.timeMapping.target;
        if (!ELMVTimeClose(target.start,end,tolerance) || !CMTIME_IS_NUMERIC(target.duration) ||
            CMTimeCompare(target.duration,kCMTimeZero)<=0) return NO;
        if (segment.empty) {
            if (CMTimeCompare(target.duration,tolerance)>0) return NO;
        } else hasMedia=YES;
        end=CMTimeRangeGetEnd(target);
    }
    return hasMedia && ELMVTimeClose(end,duration,tolerance);
}

@interface ELMVMP4Combination () {
    NSArray<NSURL *> *_sources;
    NSURL *_outputURL;
    NSURL *_partialURL;
    dispatch_queue_t _workerQueue;
    dispatch_queue_t _callbackQueue;
    void (^_completion)(NSURL *,NSError *);
    AVAssetExportSession *_session;
    BOOL _cancelled;
    BOOL _finished;
}
- (instancetype)initWithSources:(NSArray<NSURL *> *)sources outputURL:(NSURL *)outputURL
                     workerQueue:(dispatch_queue_t)workerQueue callbackQueue:(dispatch_queue_t)callbackQueue
                      completion:(void (^)(NSURL *,NSError *))completion;
- (void)prepare;
- (void)complete:(NSError *)error;
@end

@implementation ELMVMP4Combination
+ (instancetype)combineSources:(NSArray<NSURL *> *)sources outputURL:(NSURL *)outputURL
                    workerQueue:(dispatch_queue_t)workerQueue callbackQueue:(dispatch_queue_t)callbackQueue
                     completion:(void (^)(NSURL *,NSError *))completion {
    ELMVMP4Combination *operation=[[self alloc] initWithSources:sources outputURL:outputURL
        workerQueue:workerQueue callbackQueue:callbackQueue completion:completion];
    dispatch_async(workerQueue,^{ [operation prepare]; });
    return operation;
}
- (instancetype)initWithSources:(NSArray<NSURL *> *)sources outputURL:(NSURL *)outputURL
                     workerQueue:(dispatch_queue_t)workerQueue callbackQueue:(dispatch_queue_t)callbackQueue
                      completion:(void (^)(NSURL *,NSError *))completion {
    if ((self=[super init])) {
        _sources=[sources copy]; _outputURL=[outputURL copy];
        _workerQueue=workerQueue; _callbackQueue=callbackQueue; _completion=[completion copy];
    }
    return self;
}
- (BOOL)isCancelled { @synchronized(self) { return _cancelled; } }
- (void)cancel {
    @synchronized(self) {
        if (_finished || _cancelled) return;
        _cancelled=YES;
    }
    dispatch_async(_workerQueue,^{ [self->_session cancelExport]; });
}
- (void)complete:(NSError *)error {
    void (^completion)(NSURL *,NSError *);
    @synchronized(self) {
        if (_finished) return;
        _finished=YES;
        if (_cancelled) error=ELMVError(NSUserCancelledError,ELMVText(@"Combining MP4s was cancelled.",@"MP4 합치기를 취소했습니다.",@"MP4の結合をキャンセルしました。"));
        if (!error && renamex_np(_partialURL.fileSystemRepresentation,_outputURL.fileSystemRepresentation,RENAME_EXCL)!=0) {
            NSError *underlying=[NSError errorWithDomain:NSPOSIXErrorDomain code:errno userInfo:nil];
            error=ELMVError(45,ELMVText(@"Could not publish the combined MP4 without replacing an existing file.",@"기존 파일을 덮어쓰지 않고 합친 MP4를 저장할 수 없습니다.",@"既存ファイルを上書きせずに結合したMP4を保存できません。"),underlying);
        }
        completion=_completion; _completion=nil;
    }
    _session=nil;
    if (error && _partialURL) [NSFileManager.defaultManager removeItemAtURL:_partialURL error:NULL];
    dispatch_async(_callbackQueue,^{ completion(error ? nil : self->_outputURL,error); });
}
- (void)prepare {
    if (self.isCancelled) { [self complete:nil]; return; }
    if (NSThread.isMainThread) {
        [self complete:ELMVError(40,ELMVText(@"Start combining MP4s on the export worker, away from the UI thread.",@"MP4 합치기는 화면 처리와 분리된 내보내기 작업에서 시작해야 합니다.",@"MP4の結合は画面処理とは別の書き出し処理で開始してください。"))]; return;
    }
    if (_sources.count<2 || _sources.count>100) {
        [self complete:ELMVError(40,ELMVText(@"Choose 2 to 100 completed MP4s to combine.",@"합칠 MP4를 완성된 파일 중에서 2~100개 선택하세요.",@"結合する完成済みMP4を2～100個選んでください。"))]; return;
    }
    NSFileManager *files=NSFileManager.defaultManager;
    NSURL *directory=_outputURL.URLByDeletingLastPathComponent;
    BOOL isDirectory=NO;
    if (!ELMVLocalMP4(_outputURL) ||
        ![files fileExistsAtPath:directory.path isDirectory:&isDirectory] || !isDirectory ||
        [files fileExistsAtPath:_outputURL.path]) {
        [self complete:ELMVError(40,ELMVText(@"Choose a new local MP4 destination in the export folder.",@"저장 폴더에서 새 MP4 파일의 위치를 선택하세요.",@"保存フォルダ内で新しいMP4の保存先を選んでください。"))]; return;
    }
    AVMutableComposition *composition=[AVMutableComposition composition];
    AVMutableCompositionTrack *joinedVideo=[composition addMutableTrackWithMediaType:AVMediaTypeVideo
        preferredTrackID:kCMPersistentTrackID_Invalid];
    AVMutableCompositionTrack *joinedAudio=[composition addMutableTrackWithMediaType:AVMediaTypeAudio
        preferredTrackID:kCMPersistentTrackID_Invalid];
    if (!joinedVideo || !joinedAudio) {
        [self complete:ELMVError(41,ELMVText(@"Could not start the combined video and audio tracks.",@"합본의 영상과 오디오 트랙을 시작할 수 없습니다.",@"結合用の映像と音声トラックを開始できません。"))]; return;
    }
    NSURL *destination=_outputURL.URLByResolvingSymlinksInPath;
    CMTime duration=kCMTimeZero;
    id expectedFormat=nil;
    float frameRate=0;
    CGAffineTransform transform=CGAffineTransformIdentity;
    UInt32 channels=0;
    int32_t sampleRate=0;
    for (NSURL *source in _sources) {
        if (self.isCancelled) { [self complete:nil]; return; }
        NSNumber *regular=nil;
        if (!ELMVLocalMP4(source) || [source.URLByResolvingSymlinksInPath isEqual:destination] ||
            ![source getResourceValue:&regular forKey:NSURLIsRegularFileKey error:NULL] || !regular.boolValue) {
            [self complete:ELMVError(41,ELMVText(@"A selected completed MP4 is missing or invalid.",@"선택한 MP4가 없거나 올바르지 않습니다.",@"選択したMP4が見つからないか無効です。"))]; return;
        }
        AVURLAsset *asset=ELMVCombinationAsset(source);
        NSArray<AVAssetTrack *> *videos=[asset tracksWithMediaType:AVMediaTypeVideo];
        NSArray<AVAssetTrack *> *audios=[asset tracksWithMediaType:AVMediaTypeAudio];
        if (!asset.composable || videos.count!=1 || audios.count!=1) {
            [self complete:ELMVError(41,ELMVText(@"Each completed MP4 must contain one video track and one AAC track.",@"각 MP4에 영상 트랙과 AAC 트랙이 하나씩 필요합니다.",@"各MP4に映像トラックとAACトラックが1本ずつ必要です。"))]; return;
        }
        AVAssetTrack *video=videos[0], *audio=audios[0];
        id videoFormat=ELMVTrackFormat(video);
        FourCharCode codec=videoFormat ? CMFormatDescriptionGetMediaSubType((__bridge CMFormatDescriptionRef)videoFormat) : 0;
        UInt32 audioChannels=0;
        int32_t audioRate=ELMVAACSampleRate(ELMVTrackFormat(audio),&audioChannels);
        CMTimeRange videoRange=video.timeRange, audioRange=audio.timeRange;
        CMTime audioTolerance=CMTimeMake(1,audioRate ? audioRate : 1);
        if ((codec!=kCMVideoCodecType_H264 && codec!=kCMVideoCodecType_HEVC) ||
            !std::isfinite(video.nominalFrameRate) || video.nominalFrameRate<=0 || !audioRate ||
            !CMTIME_IS_NUMERIC(videoRange.duration) || CMTimeCompare(videoRange.duration,kCMTimeZero)<=0 ||
            !ELMVTrackSpans(video,videoRange.duration,kCMTimeZero) ||
            !ELMVTrackSpans(audio,videoRange.duration,audioTolerance)) {
            [self complete:ELMVError(41,ELMVText(@"A selected MP4 has unsupported encoding or incomplete video or audio timing.",@"선택한 MP4의 인코딩이 지원되지 않거나 영상·오디오의 시간 정보가 부족합니다.",@"選択したMP4の符号化形式が未対応か、映像または音声の時間情報が不足しています。"))]; return;
        }
        if (!expectedFormat) {
            expectedFormat=videoFormat; frameRate=video.nominalFrameRate; transform=video.preferredTransform;
            sampleRate=audioRate; channels=audioChannels;
            joinedVideo.preferredTransform=transform;
        } else if (!CMFormatDescriptionEqual((__bridge CMFormatDescriptionRef)expectedFormat,
                                             (__bridge CMFormatDescriptionRef)videoFormat) ||
                   frameRate!=video.nominalFrameRate || !CGAffineTransformEqualToTransform(transform,video.preferredTransform) ||
                   audioRate!=sampleRate || audioChannels!=channels) {
            [self complete:ELMVError(41,ELMVText(@"Combined MP4s need matching video codec, resolution, frame rate and audio format.",@"합칠 MP4의 영상 코덱, 해상도, 프레임 속도와 오디오 형식이 같아야 합니다.",@"結合するMP4の映像コーデック、解像度、フレームレート、音声形式を揃えてください。"))]; return;
        }
        CMTimeRange editedAudio=CMTimeRangeGetIntersection(videoRange,audioRange);
        // AVAssetTrack exposes the edited presentation range. Keep any AAC
        // priming and tail samples outside the requested clip timeline.
        NSError *error=nil;
        if (!CMTIMERANGE_IS_VALID(editedAudio) || CMTIMERANGE_IS_EMPTY(editedAudio) ||
            ![joinedVideo insertTimeRange:videoRange ofTrack:video atTime:duration error:&error] ||
            ![joinedAudio insertTimeRange:editedAudio ofTrack:audio atTime:CMTimeAdd(duration,editedAudio.start) error:&error]) {
            [self complete:ELMVError(42,ELMVText(@"Could not insert a selected clip's edited video and audio ranges.",@"선택한 클립의 영상과 오디오 편집 구간을 넣지 못했습니다.",@"選択したクリップの映像と音声の編集範囲を挿入できませんでした。"),error)]; return;
        }
        duration=CMTimeAdd(duration,videoRange.duration);
    }
    if (self.isCancelled) { [self complete:nil]; return; }
    _session=[[AVAssetExportSession alloc] initWithAsset:composition presetName:AVAssetExportPresetPassthrough];
    if (![_session.supportedFileTypes containsObject:AVFileTypeMPEG4]) {
        [self complete:ELMVError(43,ELMVText(@"The system could not combine these tracks into an MP4 without re-encoding.",@"이 트랙은 다시 인코딩하지 않고 MP4로 합칠 수 없습니다.",@"これらのトラックは再エンコードせずにMP4に結合できません。"))]; return;
    }
    _partialURL=[directory URLByAppendingPathComponent:[NSString stringWithFormat:@".combine-%@.mp4",NSUUID.UUID.UUIDString]];
    _session.outputURL=_partialURL; _session.outputFileType=AVFileTypeMPEG4;
    _session.timeRange=CMTimeRangeMake(kCMTimeZero,duration);
    CMVideoDimensions dimensions=CMVideoFormatDescriptionGetDimensions((__bridge CMFormatDescriptionRef)expectedFormat);
    FourCharCode codec=CMFormatDescriptionGetMediaSubType((__bridge CMFormatDescriptionRef)expectedFormat);
    [_session exportAsynchronouslyWithCompletionHandler:^{
        dispatch_async(self->_workerQueue,^{
            if (self.isCancelled) { [self complete:nil]; return; }
            if (self->_session.status!=AVAssetExportSessionStatusCompleted) {
                [self complete:ELMVError(43,ELMVText(@"The system could not finish combining the MP4s.",@"MP4 합치기를 마치지 못했습니다.",@"MP4の結合を完了できませんでした。"),self->_session.error)]; return;
            }
            AVURLAsset *result=ELMVCombinationAsset(self->_partialURL);
            NSArray<AVAssetTrack *> *videos=[result tracksWithMediaType:AVMediaTypeVideo];
            NSArray<AVAssetTrack *> *audios=[result tracksWithMediaType:AVMediaTypeAudio];
            id format=ELMVTrackFormat(videos.firstObject);
            UInt32 outputChannels=0;
            CMVideoDimensions outputSize=format ? CMVideoFormatDescriptionGetDimensions((__bridge CMFormatDescriptionRef)format) : CMVideoDimensions{};
            float outputFrameRate=videos.firstObject.nominalFrameRate;
            if (!result.playable || videos.count!=1 || audios.count!=1 || !format ||
                CMFormatDescriptionGetMediaSubType((__bridge CMFormatDescriptionRef)format)!=codec ||
                outputSize.width!=dimensions.width || outputSize.height!=dimensions.height ||
                !std::isfinite(outputFrameRate) || std::fabs(outputFrameRate-frameRate)>0.001f ||
                !CGAffineTransformEqualToTransform(transform,videos[0].preferredTransform) ||
                ELMVAACSampleRate(ELMVTrackFormat(audios[0]),&outputChannels)!=sampleRate || outputChannels!=channels ||
                !ELMVTrackSpans(videos[0],duration,kCMTimeZero) ||
                !ELMVTrackSpans(audios[0],duration,CMTimeMake(1,sampleRate))) {
                [self complete:ELMVError(44,ELMVText(@"The combined MP4 did not preserve the expected audio and video timeline.",@"합친 MP4에서 영상과 오디오의 시간 정보가 달라졌습니다.",@"結合したMP4で映像と音声の時間情報が変わりました。"))]; return;
            }
            [self complete:nil];
        });
    }];
}
@end
