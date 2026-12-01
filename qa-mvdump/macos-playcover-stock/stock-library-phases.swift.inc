enum StockAXPhase: String {
    case workspaceHandoff = "workspace_handoff"
    case initialWindow = "initial_window"
    case initialCapture = "initial_capture_complete"
    case initialWindowRecheck = "initial_window_recheck"
    case initialCaption = "initial_caption"
    case initialCaptionRecheck = "initial_caption_recheck"
    case freshWindow = "fresh_window"
    case freshCapture = "fresh_capture_complete"
    case freshWindowRecheck = "fresh_window_recheck"
    case freshCaption = "fresh_caption"
    case freshCaptionRecheck = "fresh_caption_recheck"
    case click1Preflight = "click1_preflight"
    case click1Window = "click1_window"
    case beforeClick1 = "before_click1"
    case afterClick1 = "after_click1"
    case click2Preflight = "click2_preflight"
    case click2Window = "click2_window"
    case beforeClick2 = "before_click2"
    case afterInput = "after_input"
}

func stockLibraryFrontCategory(_ front: NSRunningApplication?, _ expectedPID: Int32) -> String {
    guard let front = front else { return "none" }
    if front.processIdentifier == expectedPID { return "expected_playcover" }
    if front.processIdentifier == ProcessInfo.processInfo.processIdentifier { return "this_helper" }
    if front.bundleIdentifier == "com.apple.UserNotificationCenter" { return "known_system_ui" }
    return "other_app"
}

func stockAXTrace(_ phase: StockAXPhase, _ pid: Int32, _ front: NSRunningApplication?) {
    let category = stockLibraryFrontCategory(front, pid)
    FileHandle.standardError.write(Data("STOCK_LIBRARY_AX \(phase.rawValue) \(category)\n".utf8))
}

func stockPostedClick(_ click: Int, _ window: Window, _ proof: URL) throws {
    let row: [String: Any] = ["click": click, "playcover_pid": window.pid,
        "window_id": window.id, "posted_at": Date().timeIntervalSince1970]
    let data = try JSONSerialization.data(withJSONObject: row)
    try data.write(to: proof.appendingPathComponent("stock-click-\(click)-posted.json"),
                   options: .withoutOverwriting)
}
