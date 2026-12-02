import AppKit
import SwiftUI
import XCTest
@testable import ElichikaMac

final class AppUiScaleTests: XCTestCase {
    func testDefaultAndSavedSizes() throws {
        let suite = UUID().uuidString
        let defaults = try XCTUnwrap(UserDefaults(suiteName: suite))
        defer { defaults.removePersistentDomain(forName: suite) }
        XCTAssertEqual(AppUiSize.load(from: defaults), .normal)
        for size in AppUiSize.allCases {
            size.save(to: defaults)
            XCTAssertEqual(AppUiSize.load(from: defaults), size)
        }
        defaults.set("unsupported", forKey: "uiSize")
        XCTAssertEqual(AppUiSize.load(from: defaults), .normal)
    }

    @MainActor
    func testScaleResizesTheSameHostToFitTheWindow() throws {
        _ = NSApplication.shared
        let viewport = AppUiViewport(Text("Console"), scale: AppUiSize.normal.scale)
        viewport.frame = NSRect(x: 0, y: 0, width: 960, height: 600)
        viewport.layoutSubtreeIfNeeded()
        let content = try XCTUnwrap(viewport.subviews.first)

        for size in AppUiSize.allCases {
            viewport.scale = size.scale
            viewport.layoutSubtreeIfNeeded()
            XCTAssertTrue(viewport.subviews.first === content)
            XCTAssertEqual(content.frame.width * size.scale, 960, accuracy: 0.01)
            XCTAssertEqual(content.frame.height * size.scale, 600, accuracy: 0.01)
        }
    }
}
