#pragma once
// Downloads the SIFAC cue data of the configured Elichika server into
// Application Support/sifac-runtime, where sifac_ios_cues.inc looks for it.
// Standalone app only: the unified app's own server writes these files.
#include <stddef.h>
#if defined(__cplusplus)
extern "C" {
#endif
// Returns at once. Runs at launch, and again (at most every 30 seconds) while a
// SIFAC song cannot be evaluated with the files that are here.
void SIFACRuntimeSyncRequest(void);
// What the last request ended with, for the device check; empty before that.
void SIFACRuntimeSyncLast(char *text,size_t size);
#if defined(__cplusplus)
}
#endif

#if defined(__OBJC__) && defined(SIFAS_STANDALONE)
// The UIKit menu probe omits the sync implementation.
typedef enum { ELUnknown, ELNoServer, ELCurrent, ELNoData, ELFailed, ELChecking } ELSyncStatus;
@protocol ELSIFACSyncMenu
- (ELSyncStatus)sifacSyncStatus;
- (void)refreshSifacData;
@end
#endif
