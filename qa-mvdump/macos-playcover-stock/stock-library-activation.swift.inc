func activateExactLibrary(_ pid: Int32, _ windowID: UInt32) throws {
    try require(AXIsProcessTrusted(), "Accessibility permission is unavailable; no request or system change was made")
    try require(CGPreflightScreenCaptureAccess(), "Screen capture permission is unavailable; no request or system change was made")
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: "io.playcover.PlayCover")
    guard apps.count == 1, let app = apps.first,
          app.processIdentifier == pid, !app.isTerminated,
          app.bundleURL?.standardizedFileURL.path == "/Applications/PlayCover.app" else {
        throw QAError.invalid("Exact settled PlayCover library owner is unavailable")
    }
    func settledWindow() -> CGRect? {
        let records = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
            as? [[String: Any]] ?? []
        let visible = records.compactMap { row -> (UInt32, String?, CGRect)? in
            guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
                  (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
                  ((row[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 0) > 0,
                  let id = (row[kCGWindowNumber as String] as? NSNumber)?.uint32Value,
                  let bounds = row[kCGWindowBounds as String] as? [String: Any],
                  let frame = CGRect(dictionaryRepresentation: bounds as CFDictionary),
                  frame.width > 50, frame.height > 50 else { return nil }
            return (id, row[kCGWindowName as String] as? String, frame)
        }
        guard visible.count == 1, let (id, title, frame) = visible.first,
              id == windowID, title == "App Library" else { return nil }
        return frame
    }
    guard let originalWindow = settledWindow() else {
        throw QAError.invalid("Exact settled PlayCover library window is unavailable")
    }

    func frontCategory(_ front: NSRunningApplication?) -> String {
        guard let front = front else { return "none" }
        if front.processIdentifier == pid { return "expected_playcover" }
        if front.processIdentifier == ProcessInfo.processInfo.processIdentifier { return "this_helper" }
        if front.bundleIdentifier == "com.apple.UserNotificationCenter" { return "known_system_ui" }
        return "other_app"
    }
    func active(_ front: NSRunningApplication?) -> Bool {
        front?.processIdentifier == pid && app.isActive && !app.isTerminated
    }
    let workspace = NSWorkspace.shared
    let before = workspace.frontmostApplication
    var openStatus = "not_needed"
    var stablePeak = 0
    defer {
        let result: [String: Any] = ["before": frontCategory(before),
            "after": frontCategory(workspace.frontmostApplication),
            "workspace_open": openStatus, "stable_peak": stablePeak,
            "target_active": app.isActive && !app.isTerminated]
        if let data = try? JSONSerialization.data(withJSONObject: result, options: [.sortedKeys]) {
            FileHandle.standardError.write(Data("STOCK_LIBRARY_FOREGROUND ".utf8))
            FileHandle.standardError.write(data)
            FileHandle.standardError.write(Data("\n".utf8))
        }
    }
    let deadline = ProcessInfo.processInfo.systemUptime + 5
    if !active(before) {
        try require(!app.isTerminated, "Exact settled PlayCover library owner is unavailable")
        let url = URL(fileURLWithPath: "/Applications/PlayCover.app", isDirectory: true)
        let configuration = NSWorkspace.OpenConfiguration()
        configuration.activates = true
        configuration.createsNewApplicationInstance = false
        configuration.allowsRunningApplicationSubstitution = false
        configuration.promptsUserIfNeeded = false
        configuration.addsToRecentItems = false
        var completion: String?
        workspace.openApplication(at: url, configuration: configuration) { opened, error in
            DispatchQueue.main.async {
                if error != nil {
                    completion = "callback_error"
                } else if let opened = opened, !opened.isTerminated,
                          opened.processIdentifier == pid,
                          opened.bundleIdentifier == "io.playcover.PlayCover",
                          opened.bundleURL?.standardizedFileURL.path == url.path {
                    completion = "same_pid"
                } else {
                    completion = "different_owner"
                }
            }
        }
        while completion == nil && ProcessInfo.processInfo.systemUptime < deadline {
            RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        }
        openStatus = completion ?? "callback_timeout"
        try require(openStatus == "same_pid", "Exact settled PlayCover Workspace open could not verify the same owner")
    }
    var stableReads = 0
    while ProcessInfo.processInfo.systemUptime < deadline && stableReads < 3 {
        RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        stableReads = active(workspace.frontmostApplication) ? stableReads + 1 : 0
        stablePeak = max(stablePeak, stableReads)
    }
    try require(stableReads == 3, "Exact settled PlayCover library activation did not stabilize")
    guard let finalWindow = settledWindow(),
          abs(finalWindow.minX - originalWindow.minX) < 0.5,
          abs(finalWindow.minY - originalWindow.minY) < 0.5,
          abs(finalWindow.width - originalWindow.width) < 0.5,
          abs(finalWindow.height - originalWindow.height) < 0.5 else {
        throw QAError.invalid("Exact settled PlayCover library window is unavailable")
    }
    try foreground(pid)
}
