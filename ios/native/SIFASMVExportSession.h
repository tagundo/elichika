#pragma once
#import <Foundation/Foundation.h>
#import <UIKit/UIKit.h>
#include "SIFASMVExportCapabilities.h"

NS_ASSUME_NONNULL_BEGIN
/* Main-thread entry points. Dismissing the form does not cancel its export. */
/* Also exported by the SIFAS_STANDALONE dylib for the existing client menu. */
FOUNDATION_EXPORT void ElichikaPresentMVExportMenu(UIViewController *presenter) __attribute__((visibility("default")));
FOUNDATION_EXPORT NSDictionary *SIFASMVExportStatus(void);
FOUNDATION_EXPORT void SIFASMVCancelExport(void);
#if defined(SIFAS_MV_PLAYCOVER)
/* For SIFASMVDeviceCheck.mm only. */
/* Why a check cannot use the exporter now, or nil. */
FOUNDATION_EXPORT NSString *_Nullable SIFASMVExportCheckObstacle(void);
/* While a check runs, the exporter counts as busy and its form stays closed. */
FOUNDATION_EXPORT void SIFASMVExportReserveForCheck(BOOL reserved);
/* Exports the first seconds of the loaded MV on the ordinary path, 1280x720 and
 * 30 fps, to exports/<folder>. The queue, the saved settings, the copies in Files
 * and Photos and the last completed MP4 stay as they are. finished gets the last
 * status; its "closedAway" says that the app was off the screen for too long. */
FOUNDATION_EXPORT void SIFASMVExportForCheck(NSUInteger seconds, NSString *folder,
                                             void (^finished)(NSDictionary *status, NSURL *_Nullable output));
#endif
NS_ASSUME_NONNULL_END
