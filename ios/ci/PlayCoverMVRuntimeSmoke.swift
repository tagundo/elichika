// Observe and operate the actual PlayCover/iPad windows from outside the app.
import AppKit
import ApplicationServices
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
        var visited = 0
        let deadline = ProcessInfo.processInfo.systemUptime + 4
        func visit(_ element: AXUIElement, _ depth: Int) {
            guard depth < 30, visited < 1800, ProcessInfo.processInfo.systemUptime < deadline else { return }
            visited += 1
            let role = attribute(element, kAXRoleAttribute) as? String
            let values = [kAXTitleAttribute, kAXDescriptionAttribute, kAXValueAttribute, kAXHelpAttribute]
                .compactMap { attribute(element, $0) as? String }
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
        if action == "press" && args.count == 3 {
            let elements = matches[args[2]] ?? []
            result["match_count"] = elements.count
            if elements.count == 1 && visited < 1800 && ProcessInfo.processInfo.systemUptime < deadline &&
                NSWorkspace.shared.frontmostApplication?.processIdentifier == pid && app.isActive && !app.isTerminated {
                result["pressed"] = AXUIElementPerformAction(elements[0], kAXPressAction as CFString) == .success
            } else {
                result["pressed"] = false
            }
        }
    }
}
let data = try JSONSerialization.data(withJSONObject: result, options: [.sortedKeys])
FileHandle.standardOutput.write(data)
