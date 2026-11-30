} else if command == "fit-game-window" {
    var windowSize: [Double] = []
    var workArea: [Double] = []
    var largerMode: Bool? = nil

    func recordFit(_ reason: String) {
        var row: [String: Any] = ["reason": reason, "window_size": windowSize, "work_area": workArea]
        if let largerMode = largerMode { row["larger_mode_advertised"] = largerMode }
        if let data = try? JSONSerialization.data(withJSONObject: row) {
            try? data.write(to: proof.appendingPathComponent("window-fit-status.json"), options: .atomic)
        }
    }
    func stopFit(_ reason: String) -> Never {
        recordFit(reason)
        fail(reason)
    }
    func exactForeground() -> Bool {
        NSWorkspace.shared.frontmostApplication?.processIdentifier == pid && app.isActive && !app.isTerminated
    }
    func matchRect(_ a: CGRect, _ b: CGRect) -> Bool {
        zip(numbers(a), numbers(b)).allSatisfy { abs($0.0 - $0.1) < 0.5 }
    }
    func quartzWindow() -> (id: UInt32, rect: CGRect) {
        guard exactForeground() else { stopFit("foreground_lost") }
        guard let rows = CGWindowListCopyWindowInfo([.optionOnScreenOnly, .excludeDesktopElements],
                                                   kCGNullWindowID) as? [[String: Any]] else {
            stopFit("quartz_unavailable")
        }
        let owned: [(UInt32, CGRect)] = rows.compactMap { row in
            guard (row[kCGWindowOwnerPID as String] as? NSNumber)?.int32Value == pid,
                  (row[kCGWindowLayer as String] as? NSNumber)?.intValue == 0,
                  ((row[kCGWindowAlpha as String] as? NSNumber)?.doubleValue ?? 0) > 0,
                  let id = (row[kCGWindowNumber as String] as? NSNumber)?.uint32Value,
                  let bounds = row[kCGWindowBounds as String] as? [String: Any],
                  let rect = CGRect(dictionaryRepresentation: bounds as CFDictionary),
                  numbers(rect).allSatisfy({ $0.isFinite }),
                  rect.width > 50, rect.height > 50 else { return nil }
            return (id, rect)
        }
        if owned.isEmpty { stopFit("no_onscreen_game_window") }
        guard owned.count == 1 else { stopFit("ambiguous_onscreen_game_windows") }
        return owned[0]
    }

    guard args.count == 4, app.bundleIdentifier == "com.klab.lovelive.allstars.global" else {
        stopFit("unexpected_owner")
    }
    let screens = NSScreen.screens
    guard screens.count == 1 else { stopFit("display_count_not_one") }
    let displayID = CGMainDisplayID()
    let display = CGDisplayBounds(displayID)
    let screen = screens[0]
    let cocoa = screen.visibleFrame
    guard screen.frame.origin == .zero && display.origin == .zero
          && abs(screen.frame.width - display.width) < 0.5
          && abs(screen.frame.height - display.height) < 0.5 else {
        stopFit("display_coordinates_unmatched")
    }
    let visible = CGRect(x: cocoa.minX, y: display.height - cocoa.maxY,
                         width: cocoa.width, height: cocoa.height)
    guard numbers(visible).allSatisfy({ $0.isFinite }), display.contains(visible),
          visible.width >= 200, visible.height >= 150 else {
        stopFit("invalid_work_area")
    }
    workArea = [Double(visible.width), Double(visible.height)]

    let first = quartzWindow()
    RunLoop.current.run(until: Date().addingTimeInterval(0.15))
    let before = quartzWindow()
    guard first.id == before.id && matchRect(first.rect, before.rect) else {
        stopFit("window_unstable")
    }
    let rect = before.rect
    windowSize = [Double(rect.width), Double(rect.height)]
    guard rect.width >= 200 && rect.height >= 150 else { stopFit("game_window_too_small") }
    if visible.contains(rect) {
        recordFit("stable_already_visible")
        action = ["command": command, "performed": false, "already_visible": true,
                  "physical_display_visible": true, "before": numbers(rect)]
    } else {
        guard rect.width <= visible.width && rect.height <= visible.height else {
            if let modes = CGDisplayCopyAllDisplayModes(displayID, nil) as? [CGDisplayMode] {
                let minimumWidth = rect.width + display.width - visible.width
                let minimumHeight = rect.height + display.height - visible.height
                largerMode = modes.contains { CGFloat($0.width) >= minimumWidth && CGFloat($0.height) >= minimumHeight }
            }
            stopFit("needs_larger_work_area")
        }
        let windows = attribute(application, kAXWindowsAttribute) as? [AXUIElement] ?? []
        guard windows.count == 1, let axRect = rectangle(windows[0]), matchRect(axRect, rect) else {
            stopFit("no_matching_ax_window")
        }
        var positionSettable = DarwinBoolean(false)
        guard AXUIElementIsAttributeSettable(windows[0], kAXPositionAttribute as CFString,
                                             &positionSettable) == .success,
              positionSettable.boolValue else { stopFit("ax_position_not_settable") }

        let marginX = min(8, (visible.width - rect.width) / 2)
        let marginY = min(8, (visible.height - rect.height) / 2)
        let usable = visible.insetBy(dx: marginX, dy: marginY)
        var point = CGPoint(x: min(max(rect.minX, usable.minX), usable.maxX - rect.width),
                            y: min(max(rect.minY, usable.minY), usable.maxY - rect.height))
        guard let value = AXValueCreate(.cgPoint, &point) else { stopFit("invalid_ax_position") }
        let preWrite = quartzWindow()
        guard preWrite.id == before.id && matchRect(preWrite.rect, rect) else { stopFit("window_unstable") }
        guard AXUIElementSetAttributeValue(windows[0], kAXPositionAttribute as CFString, value) == .success else {
            stopFit("ax_position_rejected")
        }
        RunLoop.current.run(until: Date().addingTimeInterval(0.5))
        let landed = quartzWindow()
        RunLoop.current.run(until: Date().addingTimeInterval(0.15))
        let after = quartzWindow()
        guard landed.id == before.id, after.id == before.id, matchRect(landed.rect, after.rect),
              abs(after.rect.width - rect.width) < 0.5, abs(after.rect.height - rect.height) < 0.5,
              visible.contains(after.rect) else { stopFit("move_unverified") }

        recordFit("stable_position_only")
        action = ["command": command, "performed": true, "physical_display_visible": true,
                  "before": numbers(rect), "after": numbers(after.rect)]
    }
