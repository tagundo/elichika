// Observe and operate the actual PlayCover/iPad windows from outside the app.
import AppKit
import ApplicationServices
import CoreGraphics
import Foundation

let args = Array(CommandLine.arguments.dropFirst())
guard args.count >= 1 && args.count <= 3 else { exit(2) }
let bundle = args[0]
let action = args.count >= 2 ? args[1] : "observe"
let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundle).filter { !$0.isTerminated }
var result: [String: Any] = ["applications": apps.count, "accessibility": AXIsProcessTrusted()]

func attribute(_ element: AXUIElement, _ name: String) -> CFTypeRef? {
    var value: CFTypeRef?
    return AXUIElementCopyAttributeValue(element, name as CFString, &value) == .success ? value : nil
}

func frontmost(_ app: NSRunningApplication) -> Bool {
    NSWorkspace.shared.frontmostApplication?.processIdentifier == app.processIdentifier && app.isActive && !app.isTerminated
}

func tileRectangle(_ element: AXUIElement) -> CGRect? {
    guard let position = attribute(element, kAXPositionAttribute), CFGetTypeID(position) == AXValueGetTypeID(),
          let dimensions = attribute(element, kAXSizeAttribute), CFGetTypeID(dimensions) == AXValueGetTypeID() else { return nil }
    var origin = CGPoint.zero
    var size = CGSize.zero
    guard AXValueGetValue(unsafeBitCast(position, to: AXValue.self), .cgPoint, &origin),
          AXValueGetValue(unsafeBitCast(dimensions, to: AXValue.self), .cgSize, &size), size.width > 0, size.height > 0 else { return nil }
    return CGRect(origin: origin, size: size)
}

func libraryWindow(_ pid: pid_t) -> CGRect? {
    let windows = (CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]] ?? [])
        .filter { ($0[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid &&
            ($0[kCGWindowLayer as String] as? NSNumber)?.intValue == 0 }
    guard windows.count == 1, windows[0][kCGWindowName as String] as? String == "App Library",
          let bounds = windows[0][kCGWindowBounds as String] as? [String: Any] else { return nil }
    return CGRect(dictionaryRepresentation: bounds as CFDictionary)
}

func launchTile(_ element: AXUIElement, in app: NSRunningApplication) -> Bool {
    guard frontmost(app), let target = tileRectangle(element), let window = libraryWindow(app.processIdentifier) else { return false }
    let point = CGPoint(x: target.midX, y: target.midY)
    guard point.x.isFinite, point.y.isFinite, window.contains(point) else { return false }
    for count in 1...2 {
        guard frontmost(app), libraryWindow(app.processIdentifier) == window,
              let mouseDown = CGEvent(mouseEventSource: nil, mouseType: .leftMouseDown, mouseCursorPosition: point, mouseButton: .left),
              let mouseUp = CGEvent(mouseEventSource: nil, mouseType: .leftMouseUp, mouseCursorPosition: point, mouseButton: .left) else { return false }
        mouseDown.setIntegerValueField(.mouseEventClickState, value: Int64(count))
        mouseUp.setIntegerValueField(.mouseEventClickState, value: Int64(count))
        mouseDown.post(tap: .cghidEventTap)
        Thread.sleep(forTimeInterval: 0.09)
        mouseUp.post(tap: .cghidEventTap)
        if count == 1 { Thread.sleep(forTimeInterval: 0.08) }
    }
    return true
}

if apps.count == 1, let app = apps.first {
    let pid = app.processIdentifier
    result["pid"] = pid
    result["bundle_path"] = app.bundleURL?.path
    result["executable_path"] = app.executableURL?.path
    result["launched_at"] = app.launchDate?.timeIntervalSince1970
    if action == "activate" {
        result["activated"] = app.activate(options: [.activateAllWindows, .activateIgnoringOtherApps])
    }
    if action != "process" && action != "activate" && AXIsProcessTrusted() {
        let labels: Set<String> = ["Server and game settings", "서버·게임 설정", "サーバー・ゲーム設定", "3D MV",
            "Load MV from game", "게임에서 MV 불러오기", "ゲームからMVを読み込む", "Follow playhead", "재생 위치 따라가기",
            "再生位置に追従", "Hide entries not in the MV list", "MV 목록에 없는 항목 숨기기", "MV一覧にない項目を非表示",
            "Don’t Check", "Don't Check", "Check for updates automatically?"]
        let application = AXUIElementCreateApplication(pid)
        AXUIElementSetMessagingTimeout(application, 1)
        var matches: [String: [AXUIElement]] = [:]
        var seen = Set<String>()
        var tiles: [AXUIElement] = []
        var visited = 0
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        func visit(_ element: AXUIElement, _ depth: Int) {
            guard depth < 30, visited < 1800, ProcessInfo.processInfo.systemUptime < deadline else { return }
            visited += 1
            let role = attribute(element, kAXRoleAttribute) as? String
            let values = [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute, kAXHelpAttribute]
                .compactMap { attribute(element, $0) as? String }
            if action == "launch-tile", args.count == 3, role == kAXStaticTextRole, values.contains(args[2]),
               attribute(element, kAXEnabledAttribute) as? Bool == true { tiles.append(element) }
            for label in Set(values).intersection(labels) {
                seen.insert(label)
                if role == kAXButtonRole && attribute(element, kAXEnabledAttribute) as? Bool != false {
                    matches[label, default: []].append(element)
                }
            }
            for child in attribute(element, kAXChildrenAttribute) as? [AXUIElement] ?? [] {
                visit(child, depth + 1)
            }
        }
        visit(application, 0)
        result["labels"] = seen.sorted()
        result["enabled_buttons"] = matches.keys.sorted()
        result["visited_elements"] = visited
        if action == "launch-tile", bundle == "io.playcover.PlayCover", args.count == 3 {
            result["tile_count"] = tiles.count
            result["screen_capture_available"] = CGPreflightScreenCaptureAccess()
            result["double_clicked"] = CGPreflightScreenCaptureAccess() && tiles.count == 1 && visited < 1800 &&
                ProcessInfo.processInfo.systemUptime < deadline && launchTile(tiles[0], in: app)
        } else if action == "press" && args.count == 3 {
            let elements = matches[args[2]] ?? []
            result["match_count"] = elements.count
            if elements.count == 1 && visited < 1800 && ProcessInfo.processInfo.systemUptime < deadline &&
                frontmost(app) {
                result["pressed"] = AXUIElementPerformAction(elements[0], kAXPressAction as CFString) == .success
            } else {
                result["pressed"] = false
            }
        }
    }
}
let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
