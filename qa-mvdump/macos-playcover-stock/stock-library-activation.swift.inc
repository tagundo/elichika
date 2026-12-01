func activateExactLibrary(_ pid: Int32, _ windowID: UInt32) throws {
    try require(AXIsProcessTrusted(), "Accessibility permission is unavailable; no request or system change was made")
    try require(CGPreflightScreenCaptureAccess(), "Screen capture permission is unavailable; no request or system change was made")
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: "io.playcover.PlayCover")
    guard apps.count == 1, let app = apps.first,
          app.processIdentifier == pid, !app.isTerminated,
          app.bundleURL?.standardizedFileURL.path == "/Applications/PlayCover.app" else {
        throw QAError.invalid("Exact settled PlayCover library owner is unavailable")
    }
    let records = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID)
        as? [[String: Any]] ?? []
    let visible = records.filter { row in
        guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
              (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
              ((row[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 0) > 0,
              let bounds = row[kCGWindowBounds as String] as? [String: Any],
              let frame = CGRect(dictionaryRepresentation: bounds as CFDictionary) else { return false }
        return frame.width > 50 && frame.height > 50
    }
    guard visible.count == 1, let library = visible.first,
          (library[kCGWindowNumber as String] as? NSNumber)?.uint32Value == windowID,
          library[kCGWindowName as String] as? String == "App Library" else {
        throw QAError.invalid("Exact settled PlayCover library window is unavailable")
    }
    func active() -> Bool {
        NSWorkspace.shared.frontmostApplication?.processIdentifier == pid && app.isActive && !app.isTerminated
    }
    if !active() { _ = app.activate(options: [.activateAllWindows, .activateIgnoringOtherApps]) }
    let deadline = ProcessInfo.processInfo.systemUptime + 5
    var stableReads = 0
    while ProcessInfo.processInfo.systemUptime < deadline && stableReads < 3 {
        RunLoop.current.run(until: Date().addingTimeInterval(0.05))
        stableReads = active() ? stableReads + 1 : 0
    }
    try require(stableReads == 3, "Exact settled PlayCover library activation did not stabilize")
    try foreground(pid)
}
