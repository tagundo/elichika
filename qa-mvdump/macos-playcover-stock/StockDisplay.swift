import AppKit
import CoreGraphics
import Foundation

struct Desktop {
    let mode: CGDisplayMode
    let bounds: CGRect
    let workArea: CGRect
}

func emit(_ status: String, _ desktop: Desktop? = nil) {
    var record: [String: Any] = ["status": status]
    if let desktop = desktop {
        record["mode"] = [desktop.mode.width, desktop.mode.height]
        record["work_area"] = [Double(desktop.workArea.width), Double(desktop.workArea.height)]
    }
    let bytes = try! JSONSerialization.data(withJSONObject: record, options: [.sortedKeys])
    FileHandle.standardOutput.write(bytes)
    FileHandle.standardOutput.write(Data([10]))
}

func singlePrimary(_ display: CGDirectDisplayID) -> Bool {
    var count: UInt32 = 0
    return CGGetActiveDisplayList(0, nil, &count) == .success &&
        count == 1 && CGMainDisplayID() == display && CGDisplayIsInMirrorSet(display) == 0
}

@MainActor
func desktop(_ display: CGDirectDisplayID) -> Desktop? {
    let screens = NSScreen.screens
    guard singlePrimary(display), screens.count == 1, let mode = CGDisplayCopyDisplayMode(display) else {
        return nil
    }
    let bounds = CGDisplayBounds(display)
    let screen = screens[0]
    let cocoa = screen.visibleFrame
    guard screen.frame.origin == .zero && bounds.origin == .zero,
          abs(screen.frame.width - bounds.width) < 0.5 && abs(screen.frame.height - bounds.height) < 0.5,
          abs(bounds.width - CGFloat(mode.width)) < 0.5 && abs(bounds.height - CGFloat(mode.height)) < 0.5 else {
        return nil
    }
    let workArea = CGRect(x: cocoa.minX, y: bounds.height - cocoa.maxY, width: cocoa.width, height: cocoa.height)
    guard workArea.width > 0, workArea.height > 0, bounds.contains(workArea) else { return nil }
    return Desktop(mode: mode, bounds: bounds, workArea: workArea)
}

func configure(_ display: CGDirectDisplayID, _ mode: CGDisplayMode) -> Bool {
    guard singlePrimary(display) else { return false }
    var configuration: CGDisplayConfigRef?
    guard CGBeginDisplayConfiguration(&configuration) == .success, let configuration = configuration else {
        return false
    }
    guard CGConfigureDisplayWithDisplayMode(configuration, display, mode, nil) == .success else {
        _ = CGCancelDisplayConfiguration(configuration)
        return false
    }
    return CGCompleteDisplayConfiguration(configuration, .forAppOnly) == .success
}

@MainActor
func settled(_ display: CGDirectDisplayID, _ expected: CGDisplayMode) -> Desktop? {
    let deadline = ProcessInfo.processInfo.systemUptime + 3
    var previous: Desktop?
    repeat {
        if let current = desktop(display), current.mode.ioDisplayModeID == expected.ioDisplayModeID,
           current.mode.width == expected.width, current.mode.height == expected.height {
            if previous?.workArea == current.workArea { return current }
            previous = current
        } else {
            previous = nil
        }
        RunLoop.current.run(until: Date().addingTimeInterval(0.12))
    } while ProcessInfo.processInfo.systemUptime < deadline
    return nil
}

@MainActor
func prepare() -> Int32 {
    let app = NSApplication.shared
    app.setActivationPolicy(.prohibited)
    app.finishLaunching()
    let display = CGMainDisplayID()
    guard let original = desktop(display) else {
        emit("single_primary_geometry_unavailable")
        return 2
    }
    // Exact visible logical window size observed for this stock case.
    let minimumWidth: CGFloat = 1478
    let minimumHeight: CGFloat = 859
    func fits(_ desktop: Desktop) -> Bool {
        desktop.workArea.width >= minimumWidth && desktop.workArea.height >= minimumHeight
    }
    if fits(original) {
        emit("ready_unchanged", original)
        _ = readLine()
        emit("cleanup_unchanged", desktop(display))
        return 0
    }
    let minimumModeWidth = minimumWidth + (original.bounds.width - original.workArea.width)
    let minimumModeHeight = minimumHeight + (original.bounds.height - original.workArea.height)
    let modes = CGDisplayCopyAllDisplayModes(display, nil) as? [CGDisplayMode] ?? []
    let candidates = modes.filter {
        $0.isUsableForDesktopGUI() && CGFloat($0.width) >= minimumModeWidth && CGFloat($0.height) >= minimumModeHeight
    }.sorted { $0.width * $0.height < $1.width * $1.height }
    guard !candidates.isEmpty else {
        emit("no_suitable_mode", original)
        return 2
    }
    var changed = false
    defer {
        if changed {
            if configure(display, original.mode), let restored = settled(display, original.mode) {
                emit("restore_verified", restored)
            } else {
                // Quartz also reverts the app-lifetime configuration when this helper exits.
                emit("restore_unverified", desktop(display))
            }
        }
    }
    for mode in candidates {
        if configure(display, mode) {
            changed = true
            if let selected = settled(display, mode), fits(selected) {
                emit("ready_changed", selected)
                _ = readLine()
                return 0
            }
        }
    }
    emit("suitable_mode_unverified", desktop(display))
    return 2
}

exit(MainActor.assumeIsolated { prepare() })
