#!/bin/bash
set -euo pipefail
work=$(mktemp -d "$RUNNER_TEMP/headroom-work.XXXXXXXX")
evidence="$RUNNER_TEMP/elichika-headroom-evidence"
mkdir -p "$evidence"
app="$work/Headroom.app"
bundle_id=org.elichika.ios.headroom.probe
model_id=
cleanup() {
    if [[ -n "$model_id" ]]; then
        xcrun simctl shutdown "$model_id" >/dev/null 2>&1 || true
        xcrun simctl delete "$model_id"
    fi
}
trap cleanup EXIT
mkdir "$app"
cat > "$work/main.m" <<'OBJC'
#import <UIKit/UIKit.h>
#import <Foundation/Foundation.h>
#import <dlfcn.h>

@interface Headroom : UIResponder <UIApplicationDelegate>
@property (nonatomic, strong) UIWindow *window;
@end

@implementation Headroom
- (BOOL)application:(UIApplication *)application didFinishLaunchingWithOptions:(NSDictionary *)options {
    self.window = [[UIWindow alloc] initWithFrame:UIScreen.mainScreen.bounds];
    self.window.rootViewController = [UIViewController new];
    [self.window makeKeyAndVisible];
    return YES;
}
- (void)applicationDidBecomeActive:(UIApplication *)application {
    size_t (*available)(void) = (size_t (*)(void))dlsym(RTLD_DEFAULT, "os_proc_available_memory");
    NSProcessInfo *process = NSProcessInfo.processInfo;
    BOOL iOSAppOnMac = NO;
    if (@available(iOS 14.0, *)) iOSAppOnMac = process.isiOSAppOnMac;
    NSDictionary *report = @{
        @"schema": @1,
        @"real_uikit_app": @YES,
        @"simulator": @YES,
        @"symbol_available": @(available != NULL),
        @"available_memory_bytes": @(available == NULL || iOSAppOnMac ? 0 : available()),
        @"is_ios_app_on_mac": @(iOSAppOnMac),
        @"active_processor_count": @(process.activeProcessorCount),
        @"total_processor_count": @(process.processorCount),
        @"operating_system": process.operatingSystemVersionString
    };
    NSURL *documents = [NSFileManager.defaultManager URLsForDirectory:NSDocumentDirectory inDomains:NSUserDomainMask].firstObject;
    NSData *raw = [NSJSONSerialization dataWithJSONObject:report options:0 error:nil];
    [raw writeToURL:[documents URLByAppendingPathComponent:@"headroom.json"] atomically:YES];
}
@end

int main(int argc, char **argv) {
    @autoreleasepool {
        return UIApplicationMain(argc, argv, nil, NSStringFromClass(Headroom.class));
    }
}
OBJC
cat > "$app/Info.plist" <<'PLIST'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundlePackageType</key><string>APPL</string>
<key>CFBundleIdentifier</key><string>org.elichika.ios.headroom.probe</string>
<key>CFBundleName</key><string>Headroom</string>
<key>CFBundleExecutable</key><string>Headroom</string>
<key>CFBundleShortVersionString</key><string>1.0</string>
<key>CFBundleVersion</key><string>1</string>
<key>MinimumOSVersion</key><string>13.0</string>
<key>UIDeviceFamily</key><array><integer>1</integer><integer>2</integer></array>
</dict></plist>
PLIST
uname -a > "$evidence/actual-host.txt"
xcodebuild -version > "$evidence/actual-xcode.txt"
xcrun --sdk iphonesimulator --show-sdk-version > "$evidence/actual-sdk.txt"
xcrun --sdk iphonesimulator clang -fobjc-arc -target arm64-apple-ios13.0-simulator \
    -isysroot "$(xcrun --sdk iphonesimulator --show-sdk-path)" \
    -framework Foundation -framework UIKit "$work/main.m" -o "$app/Headroom"
codesign --force --sign - "$app"
runtime=$(xcrun simctl list runtimes --json | python3 -c 'import json, sys
rows = [row for row in json.load(sys.stdin)["runtimes"] if row["isAvailable"] and row["version"] == "26.5" and ".iOS-" in row["identifier"]]
assert len(rows) == 1, rows
print(rows[0]["identifier"])')
for model in iPad-Pro-13-inch-M4-8GB iPhone-16-Pro; do
    model_id=$(xcrun simctl create "Elichika-headroom-$GITHUB_RUN_ID-$model" "com.apple.CoreSimulator.SimDeviceType.$model" "$runtime")
    xcrun simctl boot "$model_id"
    xcrun simctl bootstatus "$model_id" -b
    xcrun simctl install "$model_id" "$app"
    xcrun simctl launch "$model_id" "$bundle_id"
    app_data=$(xcrun simctl get_app_container "$model_id" "$bundle_id" data)
    for ((i=0; i<30; i++)); do
        [[ -f "$app_data/Documents/headroom.json" ]] && break
        sleep 1
    done
    python3 -m json.tool "$app_data/Documents/headroom.json" "$evidence/$model.json"
    cat "$evidence/$model.json"
    cleanup
    model_id=
done
