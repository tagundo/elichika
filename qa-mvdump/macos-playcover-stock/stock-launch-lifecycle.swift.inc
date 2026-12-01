import Darwin

// Read-only mode. Dispatch before the existing NSScreen and AX/activation paths.
if CommandLine.arguments.dropFirst().first == "--stock-launch-lifecycle" {
    _ = alarm(14)
    let args = CommandLine.arguments
    guard args.count == 7, let pid = Int32(args[2]), pid > 0,
          let original = NSRunningApplication(processIdentifier: pid) else { exit(0) }
    let bundle = args[3]
    let appPath = args[4]
    let aliasPath = args[5]
    let executable = URL(fileURLWithPath: appPath).appendingPathComponent("global").resolvingSymlinksInPath()
    func ownsOriginal(_ app: NSRunningApplication) -> Bool {
        return app.processIdentifier == pid && app.bundleIdentifier == bundle &&
            (app.bundleURL?.path == appPath || app.bundleURL?.path == aliasPath) &&
            app.executableURL?.resolvingSymlinksInPath() == executable
    }
    guard ownsOriginal(original), !original.isTerminated,
          let originalStart = original.launchDate else { exit(0) }

    let deadline = ProcessInfo.processInfo.systemUptime + 12
    var windowObserved = false
    var windowSampled = false
    var foregroundObserved = false
    var foregroundSampled = false
    var end = "alive_at_probe_deadline"
    while true {
        if original.isTerminated {
            end = "terminated_during_probe"
            break
        }
        guard let app = NSRunningApplication(processIdentifier: pid) else {
            end = "owner_unavailable"
            break
        }
        guard ownsOriginal(app), app.launchDate == originalStart else {
            end = "owner_changed"
            break
        }
        let rows = CGWindowListCopyWindowInfo(
            [.optionOnScreenOnly, .excludeDesktopElements], kCGNullWindowID) as? [[String: Any]]
        let front = NSWorkspace.shared.frontmostApplication
        // Withhold the receipt if the observer itself took the foreground.
        guard front?.processIdentifier != ProcessInfo.processInfo.processIdentifier else { exit(0) }
        if original.isTerminated {
            end = "terminated_during_probe"
            break
        }
        if let rows = rows {
            windowSampled = true
            windowObserved = windowObserved || rows.contains { row in
                guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
                      (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
                      let bounds = row[kCGWindowBounds as String] as? [String: Any],
                      let rect = CGRect(dictionaryRepresentation: bounds as CFDictionary)
                else { return false }
                return rect.width.isFinite && rect.height.isFinite && rect.width > 0 && rect.height > 0
            }
        }
        if let front = front {
            foregroundSampled = true
            foregroundObserved = foregroundObserved ||
                (front.processIdentifier == pid && front.launchDate == originalStart && app.isActive)
        }
        if ProcessInfo.processInfo.systemUptime >= deadline { break }
        RunLoop.current.run(until: Date().addingTimeInterval(0.125))
    }
    func verdict(_ observed: Bool, _ sampled: Bool) -> String {
        return observed ? "observed" : (sampled ? "not_observed" : "unavailable")
    }
    let receipt = ["end": end, "window": verdict(windowObserved, windowSampled),
                   "foreground": verdict(foregroundObserved, foregroundSampled)]
    if let data = try? JSONSerialization.data(withJSONObject: receipt, options: [.sortedKeys]) {
        try? data.write(to: URL(fileURLWithPath: args[6]), options: [.atomic])
    }
    exit(0)
}

