#pragma once
#import <Foundation/Foundation.h>

@class UIAlertAction;
NS_ASSUME_NONNULL_BEGIN
/* The device check of the menu that also offers the MP4 export: it plays the
 * loaded SIFAC MV, exports a part of it, opens an ordinary MV and leaves one
 * report. SIFASMVDeviceCheck.mm implements these as class methods of the class
 * SIFASMVDeviceCheck. Callers look the class up at run time, so a target that
 * does not compile that file (the UIKit menu probe) simply gets nil. */
@protocol SIFASMVDeviceCheckMenu
- (NSString *)deviceCheckTitle;
/* Opens the form over the game, or brings a running check to the front. */
- (void)presentDeviceCheck;
- (NSString *)homePreviewTitle;
- (void)presentHomePreview;
- (NSString *)stageSlotsTitle;
- (NSString *)exportStageName:(int)number;
- (void)presentStageSlots;
- (void)updateFormation:(NSInteger)stageNumber missing:(NSInteger)missing;
- (nullable UIAlertAction *)playbackOutlineAction;
- (nullable UIAlertAction *)playbackFabricAction;
@end

static inline id<SIFASMVDeviceCheckMenu> _Nullable SIFASMVDeviceCheckMenuProvider(void) {
    return (id<SIFASMVDeviceCheckMenu>)(id)NSClassFromString(@"SIFASMVDeviceCheck");
}
NS_ASSUME_NONNULL_END
