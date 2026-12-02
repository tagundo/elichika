import AppKit
import SwiftUI

enum AppUiSize: String, CaseIterable, Identifiable {
    case small, slightlySmall, normal, slightlyLarge, large

    var id: Self { self }

    var scale: CGFloat {
        switch self {
        case .small: return 0.8
        case .slightlySmall: return 0.9
        case .normal: return 1
        case .slightlyLarge: return 1.1
        case .large: return 1.2
        }
    }

    func title(_ language: String) -> String {
        switch self {
        case .small: return NativeText.value("Small", "작음", "小", language: language)
        case .slightlySmall: return NativeText.value("Slightly small", "약간 작음", "やや小", language: language)
        case .normal: return NativeText.value("Normal", "보통", "標準", language: language)
        case .slightlyLarge: return NativeText.value("Slightly large", "약간 큼", "やや大", language: language)
        case .large: return NativeText.value("Large", "큼", "大", language: language)
        }
    }

    static func load(from defaults: UserDefaults = .standard) -> Self {
        defaults.string(forKey: preferenceKey).flatMap(Self.init(rawValue:)) ?? .normal
    }

    func save(to defaults: UserDefaults = .standard) {
        defaults.set(rawValue, forKey: Self.preferenceKey)
    }

    private static let preferenceKey = "uiSize"
}

struct ScaledAppViewport: NSViewRepresentable {
    let model: AppModel
    let scale: CGFloat

    func makeNSView(context: Context) -> AppUiViewport<RootView> {
        AppUiViewport(RootView(model: model), scale: scale)
    }

    func updateNSView(_ view: AppUiViewport<RootView>, context: Context) {
        view.scale = scale
    }
}

/// Scale the AppKit coordinate system so embedded WebViews, native controls and
/// pointer events share one viewport. Keep the same hosting view on changes.
final class AppUiViewport<Content: View>: NSView {
    private let host: NSHostingView<Content>

    var scale: CGFloat {
        didSet { if oldValue != scale { needsLayout = true } }
    }

    init(_ content: Content, scale: CGFloat) {
        host = NSHostingView(rootView: content)
        self.scale = scale
        super.init(frame: .zero)
        host.sizingOptions = []
        addSubview(host)
    }

    @available(*, unavailable)
    required init?(coder: NSCoder) { fatalError("init(coder:) has not been implemented") }

    override func setFrameSize(_ newSize: NSSize) {
        super.setFrameSize(newSize)
        needsLayout = true
    }

    override func layout() {
        super.layout()
        let size = NSSize(width: frame.width / scale, height: frame.height / scale)
        if bounds.size != size { setBoundsSize(size) }
        if host.frame != bounds { host.frame = bounds }
    }
}

/// A SwiftUI sheet is a separate native window and needs its own fitted size.
struct ScaledConsoleSheetLayout: Layout {
    let scale: CGFloat

    func sizeThatFits(proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) -> CGSize {
        guard let sheet = subviews.first else { return .zero }
        let size = sheet.sizeThatFits(.unspecified)
        return CGSize(width: size.width * scale, height: size.height * scale)
    }

    func placeSubviews(in bounds: CGRect, proposal: ProposedViewSize, subviews: Subviews, cache: inout ()) {
        subviews.first?.place(at: bounds.origin, anchor: .topLeading, proposal: .unspecified)
    }
}
