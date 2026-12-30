#pragma once
#import <Foundation/Foundation.h>
#include "SIFASMVExportChinese.hpp"
#include "SIFASMVExportPolicy.hpp"
#if defined(SIFAS_STANDALONE)
#import "SIFASMVStandaloneAdapter.h"
#else
#import "ElichikaHost.h"
#endif

// The MP4 exporter's own texts, in the language of the app.
static inline NSString *ELMVLanguageTag(void) {
#if defined(SIFAS_STANDALONE)
    return SIFASMVStandaloneConfiguration()[@"language"] ?: @"en";
#elif defined(ELICHIKA_UNIFIED_MV_EXPORT)
    return ElichikaHostUILanguage();
#else
    return ElichikaHostConfiguration()[@"language"] ?: NSLocale.preferredLanguages.firstObject ?: @"en";
#endif
}
static inline NSUInteger ELMVLanguageIndex(void) {
    return static_cast<NSUInteger>(elichika::mvLanguage(ELMVLanguageTag().UTF8String));
}
static inline NSString *ELMVChineseScript(NSString *traditional) {
    return elichika::mvSimplifiedChinese(ELMVLanguageTag().UTF8String) ?
        [traditional stringByApplyingTransform:@"Hant-Hans" reverse:NO] ?: traditional : traditional;
}
static inline NSString *ELMVChinese(NSString *english) {
    NSString *text=ELMVChineseTexts()[english];
    return text ? ELMVChineseScript(text) : english;
}
static inline NSString *ELMVText(NSString *english, NSString *korean, NSString *japanese) {
    const NSUInteger index=ELMVLanguageIndex();
    return index<3 ? @[english,korean,japanese][index] : ELMVChinese(english);
}
