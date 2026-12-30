import AppKit
import SwiftUI
import UniformTypeIdentifiers
import WebKit

enum BrowserRoute: String, Hashable { case accounts, content, assets, serverSettings }

enum BrowserDownloadSavePolicy {
    static func contentType(for filename: String) -> UTType? {
        switch URL(fileURLWithPath: filename).pathExtension.lowercased() {
        case "png": return .png
        case "json": return .json
        default: return nil
        }
    }

    @MainActor
    static func configure(_ panel: NSSavePanel, suggestedFilename: String) {
        guard let type = contentType(for: suggestedFilename) else { return }
        // Let AppKit preserve the selected format when Save As has no suffix.
        // Unknown bundle/archive downloads keep their original save behavior.
        panel.allowedContentTypes = [type]
        panel.allowsOtherFileTypes = false
    }

    /// An account export must be saved even where WebKit could show the JSON.
    static func isAttachment(_ response: URLResponse) -> Bool {
        guard let value = (response as? HTTPURLResponse)?.value(forHTTPHeaderField: "Content-Disposition") else { return false }
        return value.split(separator: ";").first?.trimmingCharacters(in: .whitespaces).lowercased() == "attachment"
    }

    /// Pages build exported files as blob:<their own origin>/<id>.
    static func blobOrigin(_ url: URL) -> URL? {
        url.scheme == "blob" ? URL(string: String(url.absoluteString.dropFirst("blob:".count))) : nil
    }
}

@MainActor
final class BrowserSession: NSObject, ObservableObject, WKNavigationDelegate, WKUIDelegate, WKScriptMessageHandler, WKDownloadDelegate {
    let webView: WKWebView
    private weak var model: AppModel?
    private let route: BrowserRoute
    private let origin: TrustedOrigin?
    private let targetURL: URL?
    let initialRequest: URLRequest?
    private let bridgeEnabled: Bool
    private var loaded = false
    private var pendingHomePreview = false
    private var pendingPerform: (AssetEditorCommand, [String]?)?
    private var activeRequests = Set<String>()
    private var windowObservers: [NSObjectProtocol] = []
    private weak var observedWindow: NSWindow?
    private var fullscreenOwned = false
    private var viewerFullscreen = false
    private var currentLanguage: String
    private let initialLanguage: String
    private var assetNavigation: AssetNavigationState
    private var fullscreenCompletion: ((Result<Bool, Error>) -> Void)?
    @Published private(set) var navigationFailed = false

    init(model: AppModel, route: BrowserRoute) {
        self.model = model; self.route = route
        currentLanguage = model.language; initialLanguage = model.language
        let assetSection = model.selectedSection?.assetEditorSection ?? .tools
        assetNavigation = AssetNavigationState(desired: assetSection)
        bridgeEnabled = route == .content || route == .assets
        switch route {
        case .content: targetURL = model.connection?.adminURL
        case .assets: targetURL = model.connection.flatMap { AssetEditorSection.embeddedURL($0.toolsURL, section: assetSection) }
        case .accounts: targetURL = model.goURL(path: "/webui/user/")
        case .serverSettings: targetURL = model.goURL(path: "/webui/admin/")
        }
        if bridgeEnabled, let targetURL {
            var request = URLRequest(url: targetURL)
            if let uiToken = model.connection?.uiToken { request.setValue(uiToken, forHTTPHeaderField: "X-Elichika-Session") }
            initialRequest = request
        } else if !bridgeEnabled {
            let path = route == .accounts ? "/webui/user/" : "/webui/admin/"
            initialRequest = model.goEndpoint(path: path).map { endpoint in
                var request = endpoint.initialRequest
                request.url = endpoint.url.appending(queryItems: [URLQueryItem(name: "l", value: model.language)])
                return request
            }
        } else { initialRequest = nil }
        origin = targetURL.flatMap(TrustedOrigin.init)
        let configuration = WKWebViewConfiguration()
        configuration.websiteDataStore = bridgeEnabled ? model.websiteDataStore : model.goWebsiteDataStore
        configuration.preferences.javaScriptCanOpenWindowsAutomatically = false
        if route == .assets {
            // The editor starts audio from its motion clock, which can be
            // several seconds after the user's Play click.
            configuration.mediaTypesRequiringUserActionForPlayback = []
        }
        if bridgeEnabled {
            configuration.userContentController.addUserScript(Self.platformScript(language: model.language, editorSurface: route == .assets ? assetSection : nil))
        }
        webView = WKWebView(frame: .zero, configuration: configuration)
        super.init()
        webView.navigationDelegate = self; webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = false
        if bridgeEnabled { configuration.userContentController.add(self, name: "elichika") }
        if let initialRequest { webView.load(initialRequest) }
    }

    func retryNavigation() {
        guard navigationFailed, let initialRequest else { return }
        navigationFailed = false
        if !bridgeEnabled { loaded = false; currentLanguage = initialLanguage }
        webView.load(initialRequest)
    }

    func dispose() {
        webView.stopLoading()
        webView.navigationDelegate = nil
        webView.uiDelegate = nil
        webView.configuration.userContentController.removeScriptMessageHandler(forName: "elichika")
        windowObservers.forEach(NotificationCenter.default.removeObserver)
        windowObservers.removeAll()
    }

    func setEditorSurface(_ surface: EditorSurface) {
        // SwiftUI can deliver a render formed before the page changed tabs.
        // Use the live selection so that render cannot send the old tab back.
        guard route == .assets,
              assetNavigation.selectFromRender(surface,
                  currentSelection: model?.selectedSection?.assetEditorSection) else { return }
        applyAssetSection()
    }

    func homePreview(open: Bool) {
        guard bridgeEnabled, route == .assets else { return }
        pendingHomePreview = open && !loaded
        guard loaded else { return }
        if open { showAssetSection(.tools) }
        webView.evaluateJavaScript(open
            ? "window.ElichikaNavigation?.openHomeCostume()"
            : "window.ElichikaNavigation?.refreshHomeCostume()")
    }

    func perform(_ action: String, paths: [String]? = nil) {
        guard bridgeEnabled, route == .assets, let command = AssetEditorCommand(rawValue: action) else { return }
        showAssetSection(command.surface)
        guard loaded else { pendingPerform = (command, paths); return }
        let arguments: [String: Any] = ["action": action, "payload": paths.map { ["paths": $0] } ?? [:]]
        let data = try! JSONSerialization.data(withJSONObject: arguments)
        let json = String(decoding: data, as: UTF8.self)
        webView.evaluateJavaScript("(function(){const a=" + json + ";if(window.ElichikaPlatform)window.ElichikaPlatform.perform(a.action,a.payload);})();")
    }

    func showAssetSection(_ section: AssetEditorSection) {
        guard route == .assets else { return }
        assetNavigation.select(section)
        applyAssetSection()
    }

    private func applyAssetSection() {
        guard route == .assets, loaded, assetNavigation.needsUpdate else { return }
        let section = assetNavigation.desired
        assetNavigation.markSent(section)
        let navigation = String(decoding: try! JSONSerialization.data(withJSONObject: [section.rawValue, section.command]), as: UTF8.self)
        let script = "(function(){const [section,command]=" + navigation + ";if(window.ElichikaDesktop)ElichikaDesktop.editorSurface=section;if(window.ElichikaNavigation&&typeof ElichikaNavigation.showSection==='function')return ElichikaNavigation.showSection(section,{notify:false})!==false;if(window.ElichikaPlatform)return ElichikaPlatform.perform(command);return false;})();"
        webView.evaluateJavaScript(script) { [weak self] result, error in
            let accepted = error == nil && (result as? Bool) == true
            Task { @MainActor in
                if !accepted { self?.assetNavigation.retry(section) }
            }
        }
    }

    func setLanguage(_ language: String) {
        guard ["en", "ko", "ja"].contains(language), language != currentLanguage else { return }
        guard bridgeEnabled else {
            // The server's pages take ?l= and switch with this same reload.
            // Before the first load ends, didFinish asks again.
            guard loaded else { return }
            currentLanguage = language
            webView.evaluateJavaScript("(function(){const u=new URL(location.href);u.searchParams.set('l','" + language + "');location.replace(u);})();")
            return
        }
        currentLanguage = language
        webView.configuration.userContentController.removeAllUserScripts()
        webView.configuration.userContentController.addUserScript(Self.platformScript(language: language, editorSurface: route == .assets ? assetNavigation.desired : nil))
        let json = String(decoding: try! JSONSerialization.data(withJSONObject: [language]), as: UTF8.self)
        webView.evaluateJavaScript("(function(){const l=" + json + "[0];if(window.ElichikaDesktop)window.ElichikaDesktop.language=l;if(typeof changeLang==='function')changeLang(l);})();")
    }

    private static func platformScript(language: String, editorSurface: EditorSurface?) -> WKUserScript {
        let storedWidth = UserDefaults.standard.integer(forKey: "viewerPanelWidth")
        let storedFilesWidth = UserDefaults.standard.integer(forKey: "viewerFilesWidth")
        var panelSettings: [String: Any] = [:]
        for scope in ["viewer", "tools", "content"] {
            if let data = UserDefaults.standard.data(forKey: "panelSettings." + scope),
               let settings = try? JSONDecoder().decode(NativeRequest.PanelPreferences.self, from: data), settings.isValid {
                panelSettings[scope] = ["hidden": settings.hidden, "order": settings.order]
            }
        }
        var capabilities = ["openFiles", "chooseDirectory", "reveal", "fullscreen", "setLanguage", "setViewerPanelWidth", "setViewerFilesWidth", "setPanelSettings"]
        if editorSurface != nil { capabilities.append(contentsOf: ["editorNavigation", "setSection"]) }
        let metadata: [String: Any] = ["platform": "macos", "version": 1,
            "capabilities": capabilities,
            "editorSurface": editorSurface?.rawValue ?? "tools",
            "language": language, "viewerPanelWidth": NativeRequest.viewerPanelWidthRange.contains(storedWidth) ? storedWidth : 0,
            "viewerFilesWidth": (160...360).contains(storedFilesWidth) ? storedFilesWidth : 0,
            "panelSettings": panelSettings]
        let json = String(decoding: try! JSONSerialization.data(withJSONObject: metadata), as: UTF8.self)
        return WKUserScript(source: "window.ElichikaDesktop=" + json + ";", injectionTime: .atDocumentStart, forMainFrameOnly: true)
    }

    private func trusted(_ message: WKScriptMessage) -> Bool {
        guard bridgeEnabled, message.frameInfo.isMainFrame, let origin,
              let current = webView.url, origin.contains(current) else { return false }
        let sender = message.frameInfo.securityOrigin
        return sender.protocol == "http" && sender.host == "127.0.0.1" && sender.port == origin.port
    }

    private func allowsDownload(_ url: URL) -> Bool {
        allowsNavigation(BrowserDownloadSavePolicy.blobOrigin(url) ?? url)
    }

    private func allowsNavigation(_ url: URL) -> Bool {
        if bridgeEnabled { return origin?.contains(url) == true }
        guard let targetURL, url.scheme == "http", url.user == nil, url.password == nil,
              url.host == targetURL.host, url.port == targetURL.port else { return false }
        let host = (url.host ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        return IPAddress.isLiteral(host)
    }

    func userContentController(_ userContentController: WKUserContentController, didReceive message: WKScriptMessage) {
        guard message.name == "elichika", trusted(message), let model else { return }
        let request: NativeRequest
        do { request = try NativeRequest.parse(message.body) } catch { return }
        guard activeRequests.count < 16, !activeRequests.contains(request.id) else { return }
        activeRequests.insert(request.id)
        Task {
            do {
                let result: [String: Any]
                switch request.action {
                case .openFiles:
                    let urls = try await chooseFiles(request)
                    result = urls.isEmpty ? ["cancelled": true] : ["paths": try await model.authorize(urls)]
                case .chooseDirectory:
                    let urls = try await chooseDirectory(request)
                    if !urls.isEmpty, let first = try await model.authorize(urls).first { result = ["path": first] }
                    else { result = ["cancelled": true] }
                case .reveal:
                    guard let path = request.path else { throw NativeError.invalidMessage }
                    try model.reveal(path); result = ["path": path]
                case .setFullscreen:
                    guard let enabled = request.enabled else { throw NativeError.invalidMessage }
                    result = ["active": try await setFullscreen(enabled), "settled": true]
                case .setLanguage:
                    guard let language = request.language, ["en", "ko", "ja"].contains(language) else { throw NativeError.invalidMessage }
                    model.setLanguage(language); result = ["language": language]
                case .setViewerPanelWidth:
                    guard let width = request.width else { throw NativeError.invalidMessage }
                    if width == 0 { UserDefaults.standard.removeObject(forKey: "viewerPanelWidth") }
                    else { UserDefaults.standard.set(width, forKey: "viewerPanelWidth") }
                    result = ["width": width]
                case .setViewerFilesWidth:
                    guard let width = request.width else { throw NativeError.invalidMessage }
                    if width == 0 { UserDefaults.standard.removeObject(forKey: "viewerFilesWidth") }
                    else { UserDefaults.standard.set(width, forKey: "viewerFilesWidth") }
                    result = ["width": width]
                case .setEditorSurface:
                    guard route == .assets, let surface = request.editorSurface else { throw NativeError.invalidMessage }
                    assetNavigation.pageChanged(surface)
                    model.assetSectionChanged(surface)
                    result = ["editorSurface": surface.rawValue]
                case .setSection:
                    guard route == .assets, let name = request.section,
                          let section = AssetEditorSection(rawValue: name) else { throw NativeError.invalidMessage }
                    if request.event == AssetSectionEvent.ready.rawValue {
                        assetNavigation.pageReady()
                        applyAssetSection()
                    } else {
                        assetNavigation.pageChanged(section)
                        model.assetSectionChanged(section)
                    }
                    result = ["section": assetNavigation.desired.rawValue]
                case .setPanelSettings:
                    guard let scope = request.panelScope, let settings = request.panelSettings else { throw NativeError.invalidMessage }
                    UserDefaults.standard.set(try JSONEncoder().encode(settings), forKey: "panelSettings." + scope)
                    result = ["panelScope": scope]
                }
                reply(id: request.id, result: result)
            } catch { reply(id: request.id, error: model.errorMessage(error)) }
            activeRequests.remove(request.id)
        }
    }

    private func reply(id: String, result: [String: Any]? = nil, error: String? = nil) {
        var message: [String: Any] = ["id": id]
        if let result { message["result"] = result }
        if let error { message["error"] = error }
        guard let data = try? JSONSerialization.data(withJSONObject: message) else { return }
        let json = String(decoding: data, as: UTF8.self)
        webView.evaluateJavaScript("if(window.ElichikaPlatform)window.ElichikaPlatform.receive(" + json + ");")
    }

    private func chooseFiles(_ request: NativeRequest) async throws -> [URL] {
        guard let model else { throw NativeError.runtimeUnavailable }
        if let directory = model.smokeDirectory {
            return [directory.appendingPathComponent("분수 의상.zip")]
        }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true; panel.canChooseDirectories = false
        panel.allowsMultipleSelection = request.multiple ?? false
        panel.allowedContentTypes = (request.extensions ?? []).compactMap { UTType(filenameExtension: $0) }
        panel.allowsOtherFileTypes = true
        panel.title = request.title ?? model.text("Choose model files", "모델 파일 선택", "モデルファイルを選択")
        let response = await present(panel)
        return response == .OK ? Array(panel.urls.prefix(128)) : []
    }

    private func chooseDirectory(_ request: NativeRequest) async throws -> [URL] {
        guard let model else { throw NativeError.runtimeUnavailable }
        if model.smokeDirectory != nil { return [URL(fileURLWithPath: model.libraryDirectory, isDirectory: true)] }
        let panel = NSOpenPanel()
        panel.canChooseFiles = false; panel.canChooseDirectories = true; panel.canCreateDirectories = true
        panel.title = request.title ?? model.text("Choose folder", "폴더 선택", "フォルダーを選択")
        return await present(panel) == .OK ? Array(panel.urls.prefix(1)) : []
    }

    private func present(_ panel: NSOpenPanel) async -> NSApplication.ModalResponse {
        await withCheckedContinuation { continuation in
            if let window = webView.window {
                panel.beginSheetModal(for: window) { continuation.resume(returning: $0) }
            } else { panel.begin { continuation.resume(returning: $0) } }
        }
    }

    private func observeWindow() {
        guard let window = webView.window, observedWindow !== window else { return }
        windowObservers.forEach(NotificationCenter.default.removeObserver)
        windowObservers.removeAll(); observedWindow = window
        for (name, active) in [(NSWindow.didEnterFullScreenNotification, true), (NSWindow.didExitFullScreenNotification, false)] {
            windowObservers.append(NotificationCenter.default.addObserver(forName: name, object: window, queue: .main) { [weak self] _ in
                Task { @MainActor in
                    guard let self else { return }
                    self.emitFullscreen(active, settled: true)
                    self.fullscreenCompletion?(.success(active)); self.fullscreenCompletion = nil
                    if !active { self.fullscreenOwned = false; self.viewerFullscreen = false }
                }
            })
        }
        emitFullscreen(false, settled: false)
    }

    private func emitFullscreen(_ active: Bool, settled: Bool) {
        guard bridgeEnabled else { return }
        webView.evaluateJavaScript("window.dispatchEvent(new CustomEvent('elichika-native-fullscreen-changed',{detail:{active:\(active),settled:\(settled)}}));")
    }

    private func setFullscreen(_ enabled: Bool) async throws -> Bool {
        observeWindow()
        guard let window = webView.window else { throw NativeError.windowUnavailable }
        guard fullscreenCompletion == nil else { throw NativeError.fullscreenChanging }
        let actual = window.styleMask.contains(.fullScreen)
        if enabled && actual { viewerFullscreen = true; emitFullscreen(true, settled: true); return true }
        if !enabled && !fullscreenOwned {
            viewerFullscreen = false; emitFullscreen(false, settled: true); return false
        }
        if actual == enabled { return actual }
        if enabled { fullscreenOwned = true; viewerFullscreen = true }
        return try await withCheckedThrowingContinuation { continuation in
            fullscreenCompletion = { result in continuation.resume(with: result) }
            window.toggleFullScreen(nil)
            Task { [weak self] in
                try? await Task.sleep(nanoseconds: 6_000_000_000)
                guard let self, let pending = self.fullscreenCompletion else { return }
                self.fullscreenCompletion = nil
                pending(.failure(NativeError.timeout("fullscreen")))
            }
        }
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        navigationFailed = false
        loaded = true
        assetNavigation.pageReady()
        applyAssetSection()
        observeWindow()
        if let model { setLanguage(model.language) }
        if pendingHomePreview {
            homePreview(open: model?.selectedSection == .assets)
        }
        if let (command, paths) = pendingPerform {
            pendingPerform = nil
            if command.surface == model?.selectedSection?.assetEditorSection {
                perform(command.rawValue, paths: paths)
            }
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { navigationFailed = true }
    }

    func webView(_ webView: WKWebView, didFail navigation: WKNavigation!, withError error: Error) {
        if (error as NSError).code != NSURLErrorCancelled { navigationFailed = true }
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction,
                 decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else { decisionHandler(.cancel); return }
        if allowsNavigation(url) {
            decisionHandler(navigationAction.shouldPerformDownload ? .download : .allow)
            return
        }
        if navigationAction.shouldPerformDownload, allowsDownload(url) { decisionHandler(.download); return }
        if url.absoluteString == "about:blank" { decisionHandler(.allow); return }
        if navigationAction.navigationType == .linkActivated && ["https", "http"].contains(url.scheme ?? "") {
            NSWorkspace.shared.open(url)
        }
        decisionHandler(.cancel)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse,
                 decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        guard let url = navigationResponse.response.url, allowsNavigation(url) else { decisionHandler(.cancel); return }
        let attachment = BrowserDownloadSavePolicy.isAttachment(navigationResponse.response)
        decisionHandler(navigationResponse.canShowMIMEType && !attachment ? .allow : .download)
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) { download.delegate = self }
    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) { download.delegate = self }

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String,
                  completionHandler: @escaping (URL?) -> Void) {
        guard let url = response.url, allowsDownload(url) else { completionHandler(nil); return }
        let panel = NSSavePanel()
        panel.nameFieldStringValue = URL(fileURLWithPath: suggestedFilename).lastPathComponent
        panel.canCreateDirectories = true
        BrowserDownloadSavePolicy.configure(panel, suggestedFilename: suggestedFilename)
        if let window = webView.window {
            panel.beginSheetModal(for: window) { completionHandler($0 == .OK ? panel.url : nil) }
        } else { panel.begin { completionHandler($0 == .OK ? panel.url : nil) } }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        if let model { model.message = model.errorMessage(error) }
    }

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration,
                 for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        guard let url = navigationAction.request.url else { return nil }
        if allowsNavigation(url) { webView.load(navigationAction.request) }
        else if navigationAction.navigationType == .linkActivated && ["https", "http"].contains(url.scheme ?? "") { NSWorkspace.shared.open(url) }
        return nil
    }

    // Without these WebKit answers a page's alert, confirm and prompt itself,
    // silently: every confirmed action would count as cancelled.
    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping () -> Void) {
        showDialog(message, cancellable: false) { _ in completionHandler() }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping (Bool) -> Void) {
        showDialog(message, cancellable: true, completion: completionHandler)
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?,
                 initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let input = NSTextField(string: defaultText ?? "")
        input.frame = NSRect(x: 0, y: 0, width: 320, height: 24)
        showDialog(prompt, cancellable: true, input: input) { completionHandler($0 ? input.stringValue : nil) }
    }

    private func showDialog(_ message: String, cancellable: Bool, input: NSTextField? = nil, completion: @escaping (Bool) -> Void) {
        // Nobody can answer during the automated app test.
        guard let model, model.smokeDirectory == nil else { completion(false); return }
        let alert = NSAlert()
        alert.messageText = "Elichika"
        alert.informativeText = String(message.prefix(4096))
        alert.addButton(withTitle: model.text("OK", "확인", "OK"))
        if cancellable {
            alert.addButton(withTitle: model.text("Cancel", "취소", "キャンセル")).keyEquivalent = "\u{1b}"
        }
        if let input {
            alert.accessoryView = input
            alert.window.initialFirstResponder = input
        }
        if let window = webView.window {
            alert.beginSheetModal(for: window) { completion($0 == .alertFirstButtonReturn) }
        } else { completion(alert.runModal() == .alertFirstButtonReturn) }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo,
                 completionHandler: @escaping ([URL]?) -> Void) {
        guard frame.isMainFrame, let source = frame.request.url, allowsNavigation(source),
              frame.securityOrigin.protocol == "http", frame.securityOrigin.port == source.port,
              frame.securityOrigin.host.trimmingCharacters(in: CharacterSet(charactersIn: "[]")) == source.host?.trimmingCharacters(in: CharacterSet(charactersIn: "[]")) else { completionHandler(nil); return }
        let panel = NSOpenPanel()
        panel.canChooseFiles = true; panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.begin { completionHandler($0 == .OK ? panel.urls : nil) }
    }

    func webViewWebContentProcessDidTerminate(_ webView: WKWebView) {
        loaded = false
        navigationFailed = true
        assetNavigation.pageReady()
        model?.message = "The web editor stopped. Reopen the app after preserving any exported files."
    }
}

struct WebPanel: View {
    @ObservedObject var model: AppModel
    let route: BrowserRoute
    var editorSurface: EditorSurface? = nil

    var body: some View {
        let session = model.browser(route)
        BrowserSessionView(session: session, editorSurface: editorSurface)
            .id(ObjectIdentifier(session.webView))
            .overlay(alignment: .top) {
                BrowserRetryView(model: model, session: session)
            }
    }
}

private struct BrowserRetryView: View {
    @ObservedObject var model: AppModel
    @ObservedObject var session: BrowserSession
    var body: some View {
        if session.navigationFailed {
            Button(model.text("Retry page", "페이지 다시 시도", "ページを再試行")) { session.retryNavigation() }
                .padding().background(.regularMaterial).cornerRadius(8).padding()
        }
    }
}

private struct BrowserSessionView: NSViewRepresentable {
    let session: BrowserSession
    let editorSurface: EditorSurface?

    func makeNSView(context: Context) -> WKWebView {
        if let editorSurface { session.setEditorSurface(editorSurface) }
        return session.webView
    }
    func updateNSView(_ view: WKWebView, context: Context) {
        if let editorSurface { session.setEditorSurface(editorSurface) }
    }
}
