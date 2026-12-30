#pragma once
#import <Foundation/Foundation.h>
// The first language of the device. Where the app has no text in it, the Japanese app
// answers in Japanese and the Global one in English.
#if defined(SIFAS_MV_JP)
#define SIFASMV_DEFAULT_LANGUAGE @"ja"
static inline NSString *SIFASMVDeviceLanguage(void) {
    NSString *language=NSLocale.preferredLanguages.firstObject;
    for (NSString *known in @[@"ja",@"ko",@"en",@"zh"]) if ([language hasPrefix:known]) return language;
    return SIFASMV_DEFAULT_LANGUAGE;
}
#else
#define SIFASMV_DEFAULT_LANGUAGE @"en"
#define SIFASMVDeviceLanguage() (NSLocale.preferredLanguages.firstObject ?: SIFASMV_DEFAULT_LANGUAGE)
#endif
