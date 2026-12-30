import AppKit
import SwiftUI
import UniformTypeIdentifiers

@main
struct ElichikaMacApp: App {
    @NSApplicationDelegateAdaptor(AppDelegate.self) private var delegate
    @StateObject private var model = AppModel()
    @Environment(\.openWindow) private var openWindow

    var body: some Scene {
        Window("Elichika", id: "main") {
            ScaledAppViewport(model: model, scale: model.uiSize.scale)
                .frame(minWidth: 920, minHeight: 640)
                .onAppear { model.launch(); delegate.attach(model, openWindow: { openWindow(id: "main") }) }
        }
        .defaultSize(width: 1280, height: 860)
        .commands {
            CommandGroup(replacing: .newItem) {
                Button(model.selectedSection == .mv
                    ? model.text("Open MV project…", "MV 프로젝트 열기…", "MVプロジェクトを開く…")
                    : model.text("Open model…", "모델 열기…", "モデルを開く…")) {
                    perform(model.selectedSection == .mv ? "openMV" : "openModel")
                }
                    .keyboardShortcut("o").disabled(!model.toolsReady)
            }
            CommandGroup(after: .saveItem) {
                Button(model.selectedSection == .mv
                    ? model.text("Save MV project", "MV 프로젝트 저장", "MVプロジェクトを保存")
                    : model.text("Save edited model", "편집 모델 저장", "編集モデルを保存")) {
                    perform(model.selectedSection == .mv ? "saveMV" : "saveModel")
                }
                    .keyboardShortcut("s").disabled(!model.toolsReady)
            }
            CommandGroup(replacing: .appSettings) {
                Button(model.text("App settings…", "앱 설정…", "アプリ設定…")) {
                    openWindow(id: "main")
                    model.selectedSection = .settings
                }
                    .keyboardShortcut(",")
            }
            CommandMenu(model.text("Server", "서버", "サーバー")) {
                Button(model.serverActionTitle) { model.toggleServer() }
                    .disabled(!model.canControlServer)
                Button(model.text("Show model viewer", "모델 뷰어 표시", "モデルビューアを表示")) { perform("showViewer") }
                    .keyboardShortcut("3", modifiers: [.command, .shift]).disabled(!model.toolsReady)
                Button(model.text("Show 3D MV", "3D MV 표시", "3D MVを表示")) { perform("showMV") }
                    .keyboardShortcut("4", modifiers: [.command, .shift]).disabled(!model.toolsReady)
                Menu(model.text("PlayCover Home & MV costumes", "PlayCover 홈·MV 의상", "PlayCover ホーム・MV衣装")) {
                    if model.snapshot.homePreview == "idle" {
                        ForEach(["gl", "jp"], id: \.self) { region in
                            Button(region.uppercased() + model.text(" · Copy code…", " · 연결 코드 복사…", " · コードをコピー…")) {
                                model.pairHome(region)
                            }
                        }
                    } else if model.snapshot.homePreview == "waiting" {
                        Button(model.text("Waiting · Cancel", "연결 대기 중 · 취소", "接続待ち · キャンセル")) { model.pairHome("stop") }
                    } else {
                        Button(model.snapshot.homePreview.uppercased() + model.text(" · Open preview", " · 미리보기 열기", " · プレビューを開く")) {
                            model.selectedSection = .assets
                            model.browser(.assets).homePreview(open: true)
                        }
                        Button(model.text("Disconnect and restore", "연결 끊고 원복", "切断して元に戻す")) { model.pairHome("stop") }
                    }
                }.disabled(!model.toolsReady || model.pairingHome)
                Button(model.text("Connect 3D MV editor in PlayCover…", "PlayCover의 3D MV 편집기 연결…", "PlayCoverの3D MVエディターに接続…")) {
                    model.pairPlayCover()
                }.disabled(!model.toolsReady)
            }
        }
    }

    /// A running server keeps the app in the Dock after its window closes.
    private func perform(_ action: String) {
        openWindow(id: "main")
        model.perform(action)
    }
}

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private weak var model: AppModel?
    private var pendingURLs: [URL] = []
    private var termination = AppTerminationGate()
    private var openWindow: (() -> Void)?
    private var toldServerKeepsRunning = false
    func attach(_ model: AppModel, openWindow: @escaping () -> Void) {
        self.model = model
        self.openWindow = openWindow
        toldServerKeepsRunning = false
        if !pendingURLs.isEmpty { model.openDocuments(pendingURLs); pendingURLs.removeAll() }
    }
    /// Like the phone app, closing the window leaves a running server alone.
    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        guard let model, model.smokeDirectory == nil, model.snapshot.hasBackgroundWork else { return true }
        // The notice is itself a window, so AppKit asks again when it closes.
        if !toldServerKeepsRunning {
            toldServerKeepsRunning = true
            DispatchQueue.main.async { [weak self] in self?.tellServerKeepsRunning() }
        }
        return false
    }
    private func tellServerKeepsRunning() {
        let hidden = "closeNoticeHidden"
        guard let model, !UserDefaults.standard.bool(forKey: hidden) else { return }
        let alert = NSAlert()
        alert.messageText = model.snapshot.serverRunning
            ? model.text("The server is still running", "서버가 계속 실행 중입니다", "サーバーは実行中です")
            : model.text("A task is still running", "작업이 아직 진행 중입니다", "処理がまだ実行中です")
        alert.informativeText = model.text(
            "Elichika stays in the Dock so connected games and running tasks keep working. Click its icon to open the window again. Stop and quit turns the server off and stops a running download. If the server and accounts are being reset, the reset finishes first.",
            "연결된 게임과 진행 중인 작업이 끊기지 않도록 Elichika가 Dock에 남아 있습니다. 아이콘을 클릭하면 창을 다시 엽니다. ‘중지하고 종료’를 누르면 서버가 꺼지고 진행 중인 다운로드도 멈춥니다. 서버·계정 초기화 중이면 초기화가 끝난 뒤에 종료됩니다.",
            "接続中のゲームや実行中の処理が切れないよう、ElichikaはDockに残ります。アイコンをクリックするとウィンドウを再表示します。「停止して終了」を押すとサーバーが停止し、実行中のダウンロードも止まります。サーバーとアカウントの初期化中は、初期化が完了してから終了します。")
        alert.addButton(withTitle: model.text("Keep running", "계속 실행", "実行を続ける"))
        alert.addButton(withTitle: model.text("Stop and quit", "중지하고 종료", "停止して終了"))
        alert.showsSuppressionButton = true
        let quit = alert.runModal() == .alertSecondButtonReturn
        if quit { NSApp.terminate(nil) }
        else if alert.suppressionButton?.state == .on { UserDefaults.standard.set(true, forKey: hidden) }
    }
    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows: Bool) -> Bool {
        if !hasVisibleWindows { openWindow?() }
        return true
    }
    func applicationDockMenu(_ sender: NSApplication) -> NSMenu? {
        guard let model else { return nil }
        let menu = NSMenu()
        menu.autoenablesItems = false
        menu.addItem(withTitle: model.serverStatusTitle, action: nil, keyEquivalent: "").isEnabled = false
        let toggle = menu.addItem(withTitle: model.serverActionTitle, action: #selector(toggleServer), keyEquivalent: "")
        toggle.target = self
        toggle.isEnabled = model.canControlServer
        return menu
    }
    @objc private func toggleServer() { model?.toggleServer() }
    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        guard let model else { return .terminateNow }
        model.smokeEvent?("appkit-termination-delegate")
        switch termination.request() {
        case .terminate:
            model.smokeEvent?("appkit-termination-ready")
            return .terminateNow
        case .cancel:
            model.smokeEvent?("appkit-termination-cancelled-during-cleanup")
            return .terminateCancel
        case .cleanUp:
            // Keep the ordinary main run loop active while async child cleanup
            // runs. terminateLater enters AppKit's termination loop, which can
            // prevent MainActor tasks and their continuations from progressing.
            model.quit { [weak self] in
                self?.termination.cleanupFinished()
                model.smokeEvent?("appkit-termination-retry")
                sender.terminate(nil)
            }
            return .terminateCancel
        }
    }
    func application(_ application: NSApplication, open urls: [URL]) {
        let files = urls.filter(\.isFileURL)
        guard let model else { pendingURLs.append(contentsOf: files); return }
        if !files.isEmpty { openWindow?() }
        model.openDocuments(files)
    }
}

struct RootView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        NavigationSplitView {
            List(AppSection.allCases, selection: $model.selectedSection) { section in
                Label(section.title(model.language), systemImage: section.symbol).tag(section)
            }
            .navigationTitle("Elichika")
            .navigationSplitViewColumnWidth(min: 180, ideal: 210, max: 280)
            .safeAreaInset(edge: .bottom) {
                VStack(alignment: .leading, spacing: 8) {
                    HStack {
                        if model.snapshot.serverLoading { ProgressView().controlSize(.small) }
                        else { Circle().fill(model.snapshot.serverRunning ? Color.green : Color.secondary).frame(width: 8, height: 8) }
                        Text(model.serverStatusTitle)
                            .font(.caption)
                    }
                    if let percent = model.snapshot.preparationPercent {
                        ProgressView(value: Double(percent), total: 100).controlSize(.small)
                    }
                    Button(model.serverActionTitle) { model.toggleServer() }
                        .disabled(!model.canControlServer)
                }.padding().frame(maxWidth: .infinity, alignment: .leading)
            }
        } detail: {
            VStack(spacing: 0) {
                if let message = model.message {
                    HStack(alignment: .top) {
                        Image(systemName: "exclamationmark.triangle.fill").foregroundStyle(.orange)
                        Text(message).textSelection(.enabled)
                        Spacer()
                        Button { model.message = nil } label: { Image(systemName: "xmark") }.buttonStyle(.plain)
                    }.padding(12).background(Color.orange.opacity(0.12))
                }
                destination
            }
            .navigationTitle((model.selectedSection ?? .server).title(model.language))
        }
        .onDrop(of: [UTType.fileURL.identifier], isTargeted: nil) { providers in
            for provider in providers.prefix(128) {
                provider.loadItem(forTypeIdentifier: UTType.fileURL.identifier, options: nil) { item, _ in
                    let url: URL?
                    if let data = item as? Data { url = URL(dataRepresentation: data, relativeTo: nil) }
                    else { url = item as? URL }
                    if let url, url.isFileURL { Task { @MainActor in model.openDocuments([url]) } }
                }
            }
            return !providers.isEmpty
        }
    }

    @ViewBuilder private var destination: some View {
        switch model.selectedSection ?? .server {
        case .server: ServerView(model: model)
        case .settings: SettingsView(model: model)
        case .serverSettings:
            if model.goURL(path: "/webui/admin/") != nil {
                WebPanel(model: model, route: .serverSettings)
                    .onAppear { model.retryManagement() }
            }
            else { ManagementPreparationView(model: model) }
        case .assets, .viewer, .mv:
            if model.toolsReady {
                WebPanel(model: model, route: .assets, editorSurface: model.selectedSection?.assetEditorSection)
            }
            else { PreparationView(model: model) }
        case .content:
            if model.recoveryReady {
                VStack(alignment: .leading) {
                    CostumeRecovery(model: model, inTools: true)
                    WebPanel(model: model, route: .content)
                }
            } else if model.toolsReady { WebPanel(model: model, route: .content) }
            else { PreparationView(model: model) }
        case .accounts:
            if model.goURL(path: "/webui/user/") != nil {
                WebPanel(model: model, route: .accounts)
                    .onAppear { model.retryManagement() }
            }
            else { ManagementPreparationView(model: model) }
        }
    }
}

private struct PreparationView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        VStack(spacing: 18) {
            if model.snapshot.phase != "error" && model.snapshot.preparationPercent == nil { ProgressView() }
            Text(model.preparationStatusTitle).font(.title3)
            PreparationProgressView(model: model).frame(width: 300)
            Text(model.text("The game server can remain stopped while editing assets.", "에셋을 편집할 때 게임 서버를 실행할 필요는 없습니다.", "アセット編集中はゲームサーバーを停止したままにできます。"))
                .foregroundStyle(.secondary)
            if model.snapshot.phase == "error" || (!model.launching && model.message != nil) {
                Button(model.text("Retry preparation", "준비 다시 시도", "準備を再試行")) { model.retryTools() }
                    .disabled(!model.canChangeStorage)
            }
        }.padding(30).frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct PreparationProgressView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        if let percent = model.snapshot.preparationPercent {
            VStack(spacing: 6) {
                ProgressView(value: Double(percent), total: 100)
                HStack {
                    Text(model.text("Game-data update progress", "게임 데이터 갱신 진행률", "ゲームデータ更新の進捗"))
                    Spacer()
                    Text("\(percent)%").monospacedDigit()
                }.font(.caption).foregroundStyle(.secondary)
            }
        }
    }
}

private struct StartServerView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        VStack(spacing: 18) {
            if model.snapshot.serverRunning { ProgressView(); Text(model.serverStatusTitle) }
            else {
                Image(systemName: "server.rack").font(.system(size: 44)).foregroundStyle(.secondary)
                Text(model.text("Start the server to open this page.", "이 화면을 열려면 서버를 시작하세요.", "この画面を開くにはサーバーを起動してください。"))
            }
            Button(model.serverActionTitle) { model.toggleServer() }
                .disabled(!model.canControlServer)
        }.frame(maxWidth: .infinity, maxHeight: .infinity)
    }
}

private struct ManagementPreparationView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        if !model.toolsReady {
            PreparationView(model: model)
        } else if model.snapshot.serverRunning && !model.snapshot.serverLoading {
            VStack(spacing: 16) {
                Text(model.text("The server listens on a custom address. Stop it to open this page.", "서버가 직접 입력한 주소에서 연결을 받고 있습니다. 이 화면을 열려면 서버를 중지하세요.", "サーバーは直接入力したアドレスで待ち受けています。この画面を開くにはサーバーを停止してください。"))
                Button(model.serverActionTitle) { model.toggleServer() }
                    .disabled(!model.canControlServer)
            }.padding(24).frame(maxWidth: .infinity, maxHeight: .infinity)
        } else {
            VStack(spacing: 16) {
                if model.snapshot.management?.error == nil { ProgressView() }
                Text(model.text("Preparing management tools…", "관리 도구를 준비하고 있습니다…", "管理ツールを準備しています…"))
                    .font(.title3)
                Text(model.text("Server settings and accounts can be managed while the game server is stopped.", "게임 서버가 꺼져 있어도 서버 설정과 계정 화면을 사용할 수 있습니다.", "ゲームサーバーを停止したままサーバー設定とアカウントを利用できます。"))
                    .foregroundStyle(.secondary)
                if model.snapshot.busy {
                    Text(model.text("Waiting for the current task to finish.", "현재 작업이 끝나기를 기다리고 있습니다.", "実行中の処理の完了を待っています。"))
                        .font(.caption).foregroundStyle(.secondary)
                }
                if let error = model.snapshot.management?.error {
                    Text(error).textSelection(.enabled)
                    Button(model.text("Retry", "다시 시도", "再試行")) { model.retryManagement() }
                        .disabled(model.snapshot.busy || model.snapshot.serverRunning)
                }
            }.padding(24).frame(maxWidth: .infinity, maxHeight: .infinity)
                .onAppear {
                    if model.snapshot.management?.error == nil { model.retryManagement() }
                }
                .onChange(of: model.snapshot.busy) { busy in
                    if !busy && model.snapshot.management?.error == nil && model.goURL(path: "/webui/admin/") == nil {
                        model.retryManagement()
                    }
                }
        }
    }
}

private struct CostumeRecovery: View {
    @ObservedObject var model: AppModel
    let inTools: Bool
    var body: some View {
        GroupBox(model.text("Costume recovery", "의상 설치 복구", "衣装の復旧")) {
            VStack(alignment: .leading, spacing: 6) {
                Text(model.text(
                    "Review the interrupted installation first. Undo requires verified originals. A full database restore also rolls back all accounts.",
                    "중단된 설치를 먼저 확인하세요. 설치 전 사본과 변경 내역이 일치할 때만 되돌릴 수 있습니다. 별도의 DB 전체 복원은 모든 계정도 이전 시점으로 되돌립니다.",
                    "中断した導入を確認してください。元のファイルを検証できた場合だけ元に戻せます。DB全体の復元は全アカウントも以前の状態に戻します。"))
                HStack {
                    Button(model.text("Review interrupted installation…", "중단된 설치 확인·되돌리기…", "中断した導入を確認…")) {
                        model.reviewCostumeUndo()
                    }.disabled(!model.recoveryReady || !model.canChangeStorage)
                    if model.submittingConsoleAction { ProgressView().controlSize(.small) }
                    if !inTools && model.recoveryReady {
                        Button(model.text("Backup and restore…", "백업·복원 열기…", "バックアップと復元…")) { model.selectedSection = .content }
                    }
                    Button(model.text("Check again", "다시 점검", "再確認")) { model.retryTools() }
                        .disabled(!model.canChangeStorage)
                }
            }.frame(maxWidth: .infinity, alignment: .leading)
        }
    }
}

private struct ServerView: View {
    @AppStorage("didShowSetupSteps") private var didShowSetup = false
    private func showSetupOnce() {
        guard model.toolsReady, model.smokeDirectory == nil, !didShowSetup, model.consolePresentation == nil else { return }
        model.presentConsole(.guide)
        didShowSetup = true
    }
    @ObservedObject var model: AppModel
    var body: some View {
        VStack(alignment: .leading, spacing: 12) {
            HStack(spacing: 18) {
                Image(systemName: "server.rack").font(.system(size: 40)).foregroundStyle(.pink)
                VStack(alignment: .leading, spacing: 5) {
                    HStack {
                        Text(model.serverStatusTitle).font(.title2)
                        if model.snapshot.serverLoading { ProgressView().controlSize(.small) }
                    }
                    Text(model.toolsReady ? model.text("Tools are ready", "도구 준비 완료", "ツール準備完了") : model.text("Preparing tools…", "도구 준비 중…", "ツール準備中…")).foregroundStyle(.secondary)
                }
                Spacer()
                if model.snapshot.serverRunning && !model.snapshot.serverLoading {
                    Button(model.text("Restart", "다시 시작", "再起動")) { model.toggleServer(restart: true) }
                        .disabled(!model.canControlServer)
                }
                Button(model.serverActionTitle) { model.toggleServer() }
                    .buttonStyle(.borderedProminent).disabled(!model.canControlServer)
            }
            if let url = model.connectionAddress ?? model.snapshot.server?.url, model.snapshot.serverRunning {
                HStack {
                    Text(url).font(.body.monospaced()).textSelection(.enabled)
                    Button(model.text("Copy connection address", "연결 주소 복사", "接続アドレスをコピー")) { NSPasteboard.general.clearContents(); NSPasteboard.general.setString(url, forType: .string) }
                    Menu(model.text("Open game", "게임 열기", "ゲームを開く")) {
                        Button("PlayCover · GL") { model.openPlayCoverGame(japanese: false) }
                        Button("PlayCover · JP") { model.openPlayCoverGame(japanese: true) }
                    }.fixedSize().disabled(model.snapshot.serverLoading || model.quitting)
                    Button(model.text("Server settings", "서버 설정", "サーバー設定")) { model.selectedSection = .serverSettings }
                }
            }
            PreparationProgressView(model: model).frame(maxWidth: 420, alignment: .leading)
            if model.snapshot.costumeRecovery {
                CostumeRecovery(model: model, inTools: false)
            } else {
                DisclosureGroup(model.text("Find connection problems", "연결 문제 찾기", "接続の問題を確認")) {
                    ForEach(model.snapshot.lanURLs, id: \.self) { address in
                        Text("LAN  " + address).font(.body.monospaced()).textSelection(.enabled)
                    }
                    Text(model.snapshot.connectionTip ?? model.serverStatusTitle)
                        .frame(maxWidth: .infinity, alignment: .leading).textSelection(.enabled)
                }
            }
            ConsoleActionsView(model: model)
                .onAppear { showSetupOnce() }
                .onChange(of: model.toolsReady) { _ in showSetupOnce() }
            if let job = model.consoleState?.job { ConsoleJobView(model: model, job: job) }
            if let minutes = model.snapshot.server?.autoStopMinutesLeft {
                Text(model.text("Automatically stops in \(minutes) min.", "\(minutes)분 뒤 자동 종료합니다.", "\(minutes)分後に自動停止します。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            HStack {
                Text(model.text("Console", "콘솔", "コンソール")).font(.headline)
                Spacer()
                Button(model.text("Copy log", "기록 복사", "ログをコピー")) {
                    let text = model.consoleLogs.snapshot.text
                    guard !text.isEmpty else { return }
                    NSPasteboard.general.clearContents()
                    NSPasteboard.general.setString(text, forType: .string)
                }
                if let log = model.logFile {
                    ShareLink(item: log) { Text(model.text("Share log", "기록 공유", "ログを共有")) }
                    Button(model.text("Show log file", "기록 파일 보기", "ログファイルを表示")) { try? model.reveal(log.path) }
                }
            }
            if !model.launching && model.process?.isRunning != true {
                Button(model.text("Retry preparation", "준비 다시 시도", "準備を再試行")) { model.retryTools() }
                    .disabled(!model.canChangeStorage)
            }
            ConsoleLogView(store: model.consoleLogs)
                .background(Color(nsColor: .textBackgroundColor)).cornerRadius(8)
                .frame(minHeight: 120, maxHeight: .infinity)
                .accessibilityIdentifier("console.logs")
        }.padding(24).background(ConsoleRenderMarker())
    }
}

/// An incremental, selectable log document observes only the log store. Its
/// text storage survives ordinary state polling and menu/body reevaluations.
private struct ConsoleLogView: NSViewRepresentable {
    @ObservedObject var store: ConsoleLogStore

    final class Coordinator {
        var revision: UInt64?
        var headUTF16Offset = 0
    }

    func makeCoordinator() -> Coordinator { Coordinator() }

    func makeNSView(context: Context) -> NSScrollView {
        let scroll = NSScrollView()
        scroll.hasVerticalScroller = true
        scroll.autohidesScrollers = true
        scroll.borderType = .noBorder
        let text = NSTextView(frame: scroll.contentView.bounds)
        text.isEditable = false
        text.isSelectable = true
        text.isRichText = false
        text.isVerticallyResizable = true
        text.isHorizontallyResizable = false
        text.autoresizingMask = [.width]
        text.minSize = .zero
        text.maxSize = NSSize(width: CGFloat.greatestFiniteMagnitude, height: CGFloat.greatestFiniteMagnitude)
        text.textContainer?.widthTracksTextView = true
        text.textContainer?.containerSize = NSSize(width: scroll.contentSize.width, height: CGFloat.greatestFiniteMagnitude)
        text.textContainerInset = NSSize(width: 12, height: 12)
        text.font = .monospacedSystemFont(ofSize: NSFont.smallSystemFontSize, weight: .regular)
        text.textColor = .labelColor
        text.backgroundColor = .textBackgroundColor
        text.identifier = NSUserInterfaceItemIdentifier("console.logs.document")
        text.setAccessibilityIdentifier("console.logs.document")
        scroll.documentView = text
        return scroll
    }

    func updateNSView(_ scroll: NSScrollView, context: Context) {
        let value = store.snapshot
        guard context.coordinator.revision != value.revision,
              let text = scroll.documentView as? NSTextView,
              let storage = text.textStorage else { return }
        let initial = context.coordinator.revision == nil
        let tailing = initial || (text.selectedRange().length == 0
            && scroll.contentView.bounds.maxY >= text.bounds.maxY - 20)
        let previousOrigin = scroll.contentView.bounds.origin
        let selections = text.selectedRanges.map(\.rangeValue)
        var anchor: (character: Int, y: CGFloat)?
        if !tailing, storage.length > 0, let layout = text.layoutManager,
           let container = text.textContainer {
            let point = NSPoint(x: 0, y: max(0, previousOrigin.y - text.textContainerInset.height))
            // Finish only the visible fragments before reading their on-screen
            // glyph position; hit testing can otherwise return provisional layout.
            layout.ensureLayout(forBoundingRect: NSRect(origin: point, size: scroll.contentView.bounds.size),
                                in: container)
            let character = min(storage.length - 1,
                layout.characterIndex(for: point, in: container, fractionOfDistanceBetweenInsertionPoints: nil))
            let glyph = layout.glyphIndexForCharacter(at: character)
            anchor = (character, layout.boundingRect(forGlyphRange: NSRange(location: glyph, length: 1),
                                                     in: container).minY)
        }
        let incremental = context.coordinator.revision == value.previousRevision
            && value.removedUTF16Count <= storage.length
        let headShift = max(0, value.headUTF16Offset - context.coordinator.headUTF16Offset)
        let attributes: [NSAttributedString.Key: Any] = [
            .font: NSFont.monospacedSystemFont(ofSize: NSFont.smallSystemFontSize, weight: .regular),
            .foregroundColor: NSColor.labelColor,
        ]
        // Ask for layout only through the visible range. AppKit can leave the
        // rest of this bounded document laid out on demand.
        text.layoutManager?.allowsNonContiguousLayout = true
        storage.beginEditing()
        if incremental {
            storage.deleteCharacters(in: NSRange(location: 0, length: value.removedUTF16Count))
            storage.append(NSAttributedString(string: value.appendedText, attributes: attributes))
        } else {
            storage.setAttributedString(NSAttributedString(string: value.text, attributes: attributes))
        }
        storage.endEditing()
        context.coordinator.revision = value.revision
        context.coordinator.headUTF16Offset = value.headUTF16Offset
        if tailing {
            text.scrollToEndOfDocument(nil)
        } else {
            // Preserve the selected surviving text when old head lines expire.
            // AppKit otherwise resets selection after a text-storage edit.
            let removed = headShift
            text.selectedRanges = selections.map { range in
                let start = max(0, range.location - removed)
                let end = max(start, range.location + range.length - removed)
                return NSValue(range: NSRange(location: min(start, storage.length),
                    length: max(0, min(end, storage.length) - min(start, storage.length))))
            }
            var origin = previousOrigin
            if let anchor, storage.length > 0, let layout = text.layoutManager,
               let container = text.textContainer {
                let character = min(storage.length - 1, max(0, anchor.character - removed))
                // Head trimming can invalidate preceding wrapped paragraphs.
                // Noncontiguous layout estimates their heights until requested;
                // lay out through the retained anchor so its Y stays stable when
                // AppKit later draws. The suffix remains laid out on demand.
                layout.ensureLayout(forCharacterRange: NSRange(location: 0, length: character + 1))
                let glyph = layout.glyphIndexForCharacter(at: character)
                let range = NSRange(location: glyph, length: 1)
                origin.y = max(0, origin.y + layout.boundingRect(forGlyphRange: range, in: container).minY - anchor.y)
            }
            scroll.contentView.scroll(to: origin)
            scroll.reflectScrolledClipView(scroll.contentView)
        }
    }
}

// An attached marker lets native QA wait for this destination's actual layout
// after SwiftUI has replaced the previous page.
private struct ConsoleRenderMarker: NSViewRepresentable {
    func makeNSView(context: Context) -> NSView {
        let view = NSView()
        view.identifier = NSUserInterfaceItemIdentifier("elichika.console.rendered")
        return view
    }
    func updateNSView(_ view: NSView, context: Context) {}
}

private struct ConsoleActionsView: View {
    @ObservedObject var model: AppModel
    @State private var advancedExpanded = false

    var body: some View {
        VStack(alignment: .leading, spacing: 10) {
            if model.resetSubmissionUncertain && !model.submittingConsoleAction {
                Label(model.text("Checking reset status…", "초기화 상태 확인 중…", "初期化の状態を確認中…"), systemImage: "clock.arrow.circlepath")
                    .font(.callout).foregroundStyle(.secondary).accessibilityIdentifier("console.checkingReset")
            }
            HStack(alignment: .top, spacing: 12) {
                GroupBox(model.text("Game data", "게임 데이터", "ゲームデータ")) {
                    VStack(spacing: 6) {
                        actionButton(.downloadArchiveProfile, symbol: "arrow.down.circle")
                        actionButton(.downloadPacks, symbol: "arrow.down.doc")
                        Button { model.presentConsole(.action(.cdnCacheToggle)) } label: {
                            Label(cacheTitle, systemImage: model.consoleState?.cacheEnabled == true ? "checkmark.circle" : "circle")
                                .frame(maxWidth: .infinity, alignment: .leading)
                        }
                        .disabled(!model.canRunConsoleAction || model.consoleState?.cacheEnabled == nil)
                        .accessibilityIdentifier("console.cdn_cache_toggle")
                        .accessibilityValue(cacheValue)
                    }.padding(4)
                }.frame(maxWidth: .infinity).accessibilityIdentifier("console.gameData")
                GroupBox(model.text("Settings & Help", "설정 및 도움말", "設定とヘルプ")) {
                    VStack(spacing: 6) {
                        Button { model.presentConsole(.guide) } label: {
                            Label(model.text("Guide", "사용 안내", "ガイド"), systemImage: "questionmark.circle").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.guide")
                        Button { model.selectedSection = .settings } label: {
                            Label(AppSection.settings.title(model.language), systemImage: "gearshape").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.settings")
                        Button { model.selectedSection = .serverSettings } label: {
                            Label(AppSection.serverSettings.title(model.language), systemImage: "slider.horizontal.3").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.serverSettings")
                        Button { model.presentConsole(.about) } label: {
                            Label(model.text("About", "앱 정보", "このアプリについて"), systemImage: "info.circle").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.about")
                    }.padding(4)
                }.frame(maxWidth: .infinity).accessibilityIdentifier("console.settingsHelp")
                GroupBox(model.text("Mod pages", "모드 페이지", "MODページ")) {
                    VStack(spacing: 6) {
                        Link(destination: URL(string: "https://ayakamods.com/games/love-live-school-idol-festival-all-stars.217/")!) {
                            Label("AyakaMods", systemImage: "arrow.up.right.square").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.ayakamods")
                        Link(destination: URL(string: "https://gamebanana.com/games/20519")!) {
                            Label("GameBanana", systemImage: "arrow.up.right.square").frame(maxWidth: .infinity, alignment: .leading)
                        }.accessibilityIdentifier("console.gamebanana")
                    }.padding(4)
                }.frame(maxWidth: .infinity).accessibilityIdentifier("console.modPages")
            }
            DisclosureGroup(isExpanded: $advancedExpanded) {
                HStack(spacing: 8) {
                    actionButton(.downloadArchive, symbol: "archivebox")
                    actionButton(.rebuildAssets, symbol: "arrow.triangle.2.circlepath")
                    actionButton(.fixTrainingTrees, symbol: "wrench.and.screwdriver")
                    actionButton(.resetProgress, symbol: "person.2", destructive: true)
                    actionButton(.resetServer, symbol: "exclamationmark.triangle", destructive: true)
                }.padding(.top, 6)
            } label: {
                Label(model.text("Advanced", "고급", "高度な操作"), systemImage: "slider.horizontal.3").font(.callout)
            }.accessibilityIdentifier("console.advanced")
        }
        .buttonStyle(.bordered).controlSize(.small)
        .lineLimit(2).multilineTextAlignment(.leading)
        .sheet(item: $model.consolePresentation) { presentation in
            ScaledConsoleSheetLayout(scale: model.uiSize.scale) {
                ConsoleSheet(model: model, presentation: presentation)
                    .scaleEffect(model.uiSize.scale, anchor: .topLeading)
            }
        }
    }

    private var cacheValue: String {
        guard let enabled = model.consoleState?.cacheEnabled else { return model.text("Unavailable", "확인 불가", "確認できません") }
        return enabled ? model.text("ON", "켜짐", "オン") : model.text("OFF", "꺼짐", "オフ")
    }
    private var cacheTitle: String { ConsoleAction.cdnCacheToggle.title(model.language) + ": " + cacheValue + "…" }

    private func actionButton(_ action: ConsoleAction, symbol: String, destructive: Bool = false) -> some View {
        Button(role: destructive ? .destructive : nil) { model.presentConsole(.action(action)) } label: {
            Label(action.title(model.language), systemImage: symbol).frame(maxWidth: .infinity, alignment: .leading)
        }.disabled(!model.canRunConsoleAction).accessibilityIdentifier("console." + action.rawValue)
    }
}

private struct ConsoleJobView: View {
    @ObservedObject var model: AppModel
    let job: ConsoleState.Job
    var body: some View {
        VStack(alignment: .leading, spacing: 6) {
            HStack(spacing: 10) {
                if job.running { ProgressView().controlSize(.small) }
                Text(job.action.title(model.language)).font(.callout.weight(.medium))
                if job.action == .downloadPacks { Text("CDN").font(.caption).foregroundStyle(.secondary) }
                if let region = job.region { Text(region.rawValue.uppercased()).font(.caption).foregroundStyle(.secondary) }
                Spacer()
                Text(statusTitle).font(.caption).foregroundStyle(job.status == "error" ? Color.red : Color.secondary)
                if job.running {
                    Button(model.text("Cancel", "취소", "キャンセル")) { model.cancelConsoleAction() }
                        .disabled(!job.cancellable || model.cancellingConsoleAction || job.status == "cancelling")
                        .accessibilityIdentifier("console.cancelJob")
                }
            }
            if job.action.usesDownloadScope, let platform = job.platform, let language = job.language {
                Text(platform.title(model.language) + " · " + language.title(model.language))
                    .font(.caption).foregroundStyle(.secondary).accessibilityIdentifier("console.jobScope")
            }
            if let fraction = job.progress?.fraction {
                HStack {
                    ProgressView(value: fraction).controlSize(.small)
                    Text("\(Int(fraction * 100))%").font(.caption).monospacedDigit()
                }
            }
            let detail = job.error.map { NativeText.serviceMessage($0, language: model.language) } ?? job.progress?.current
            if let detail, !detail.isEmpty {
                Text(detail).font(.caption).foregroundStyle(job.error == nil ? Color.secondary : Color.red)
                    .lineLimit(2).textSelection(.enabled)
            }
            if job.running && !job.cancellable {
                Text(model.text("Reset must finish safely before quitting.", "안전한 종료를 위해 초기화가 끝날 때까지 기다려야 합니다.", "安全に終了するため、初期化が完了するまでお待ちください。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
        }.padding(10).background(Color.secondary.opacity(0.08)).cornerRadius(8)
            .accessibilityIdentifier("console.job")
    }
    private var statusTitle: String {
        switch job.status {
        case "queued": return model.text("Queued", "대기 중", "待機中")
        case "running": return model.text("Running", "실행 중", "実行中")
        case "cancelling": return model.text("Cancelling…", "취소 중…", "キャンセル中…")
        case "done": return model.text("Complete", "완료", "完了")
        case "cancelled": return model.text("Cancelled", "취소됨", "キャンセル済み")
        case "error": return model.text("Failed", "실패", "失敗")
        default: return job.status
        }
    }
}

private struct ConsoleSheet: View {
    @ObservedObject var model: AppModel
    let presentation: ConsolePresentation

    private var action: ConsoleAction? { presentation.action }
    private var usesArchiveScope: Bool {
        action?.resolvedDownloadAction(source: model.consoleDownloadSource) == .downloadArchiveProfile
    }

    var body: some View {
        VStack(alignment: .leading, spacing: 18) {
            Text(title).font(.title2).accessibilityAddTraits(.isHeader)
            ScrollView {
                VStack(alignment: .leading, spacing: 16) {
                    Text(bodyText).textSelection(.enabled).frame(maxWidth: .infinity, alignment: .leading)
                    if action != nil {
                        Label(model.text("The server will be stopped first and stays stopped after the action. Start it again when you are ready.", "작업 전에 서버를 중지하며 작업 후에도 중지 상태를 유지합니다. 준비되면 서버를 다시 시작하세요.", "処理前にサーバーを停止し、完了後も停止したままになります。準備ができたら再起動してください。"), systemImage: "stop.circle")
                            .font(.callout).foregroundStyle(.secondary)
                    }
                }
            }.frame(height: contentHeight)
            if action == .downloadPacks {
                Picker(model.text("Download source", "다운로드 출처", "ダウンロード元"), selection: $model.consoleDownloadSource) {
                    ForEach(ConsoleDownloadSource.allCases) { value in Text(value.title).tag(value) }
                }.pickerStyle(.segmented).disabled(model.submittingConsoleAction)
                    .accessibilityIdentifier("console.downloadSource")
            }
            if usesArchiveScope {
                archiveScopePicker
            } else if action == .downloadPacks {
                downloadScopePickers
            }
            if let error = model.consoleActionError { Text(error).font(.callout).foregroundStyle(.red).textSelection(.enabled).accessibilityIdentifier("console.actionError") }
            HStack {
                if case .about = presentation, let url = URL(string: "https://github.com/tagundo/elichika/releases") {
                    Link(destination: url) {
                        Label(model.text("View releases", "배포 목록 보기", "リリース一覧"), systemImage: "arrow.up.right.square")
                    }.accessibilityIdentifier("console.releases")
                }
                Spacer()
                if let action {
                    Button(model.text("Cancel", "취소", "キャンセル")) { model.dismissConsolePresentation() }
                        .keyboardShortcut(.cancelAction).disabled(model.submittingConsoleAction)
                        .accessibilityIdentifier("console.cancel")
                    Button(role: action.isReset && model.consoleResetFinal ? .destructive : nil) {
                        Task { await model.confirmConsoleAction() }
                    } label: {
                        if model.submittingConsoleAction { ProgressView().controlSize(.small) }
                        else if action == .resetProgress && model.consoleResetFinal {
                            Text(model.text("Reset progress", "진행 상황 초기화", "進行状況を初期化"))
                        }
                        else { Text(action == .resetServer && model.consoleResetFinal ? model.text("Reset everything", "전부 초기화", "すべて初期化") : model.text("Continue", "계속", "続ける")) }
                    }
                    .disabled(!model.canRunConsoleAction)
                    .accessibilityIdentifier(model.consoleResetFinal ? "console.resetFinal" : "console.confirm")
                } else {
                    Button(model.text("Close", "닫기", "閉じる")) { model.dismissConsolePresentation() }.keyboardShortcut(.cancelAction)
                        .accessibilityIdentifier("console.close")
                }
            }
        }.padding(24).frame(width: 580).accessibilityIdentifier("console.sheet")
            .interactiveDismissDisabled(model.submittingConsoleAction)
    }

    private var archiveScopePicker: some View {
        Picker(model.text("archive.org download scope", "archive.org에서 받을 범위", "archive.orgから取得する範囲"),
               selection: $model.consoleArchiveScope) {
            ForEach(ConsoleArchiveScope.allCases) { scope in Text(scope.title(model.language)).tag(scope) }
        }.pickerStyle(.menu).disabled(model.submittingConsoleAction)
            .accessibilityIdentifier("console.archiveScope")
    }

    private var downloadRegionPicker: some View {
        Picker(model.text("Region", "지역", "地域"), selection: $model.consoleRegion) {
            ForEach(ConsoleRegion.allCases) { value in Text(value.title(model.language)).tag(value) }
        }.accessibilityIdentifier("console.region")
    }

    private var downloadScopePickers: some View {
        VStack(alignment: .leading, spacing: 10) {
            downloadRegionPicker
            Picker(model.text("Game platform", "게임 플랫폼", "ゲームのプラットフォーム"), selection: $model.consolePlatform) {
                ForEach(ConsolePlatform.allCases) { value in Text(value.title(model.language)).tag(value) }
            }.accessibilityIdentifier("console.platform")
            Picker(model.text("Game language", "게임 언어", "ゲーム言語"), selection: $model.consoleGameLanguage) {
                ForEach(ConsoleGameLanguage.choices(region: model.consoleRegion)) { value in Text(value.title(model.language)).tag(value) }
            }.disabled(model.consoleRegion != .gl).accessibilityIdentifier("console.gameLanguage")
            Text(model.text("Selected scope", "선택 범위", "選択範囲") + ": "
                 + model.consoleRegion.rawValue.uppercased() + " · "
                 + model.consolePlatform.title(model.language) + " · "
                 + model.consoleGameLanguage.title(model.language))
                .font(.caption).foregroundStyle(.secondary).accessibilityIdentifier("console.selectedScope")
        }.pickerStyle(.menu).disabled(model.submittingConsoleAction)
    }

    private var title: String {
        switch presentation {
        case .action(let action): return action.title(model.language)
        case .guide: return model.text("First-time setup steps", "처음 설치 순서", "はじめての設定手順")
        case .about:
            let version = Bundle.main.object(forInfoDictionaryKey: "ElichikaVersion") as? String
                ?? Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? "—"
            let build = Bundle.main.object(forInfoDictionaryKey: "CFBundleVersion") as? String
            return "Elichika " + version + (build.map { $0 == version ? "" : " (\($0))" } ?? "")
        }
    }
    private var contentHeight: CGFloat {
        if case .guide = presentation { return 390 }
        if case .about = presentation { return 180 }
        return action == .resetServer && !model.consoleResetFinal ? 300 : 140
    }
    private var bodyText: String {
        switch presentation {
        case .guide: return guideText
        case .about:
            return model.text(
                "Elichika is a private server for SIFAS (Love Live! School Idol Festival All Stars). This Mac app runs the server, its WebUI, and the development and modding tools.\n\nServer and development tools by the elichika project (forks of YumeMichi / arina999999997 / tatara_hisoka). Modding tools: SIFAS-MODDING-HELPING-TOOLS.",
                "Elichika는 SIFAS (Love Live! School Idol Festival All Stars)의 사설 서버입니다. 이 Mac 앱은 서버, 웹 UI, 개발 및 모딩 도구를 실행합니다.\n\n서버 및 개발 도구: elichika 프로젝트 (YumeMichi / arina999999997 / tatara_hisoka 포크). 모딩 도구: SIFAS-MODDING-HELPING-TOOLS.",
                "ElichikaはSIFAS（ラブライブ！スクールアイドルフェスティバル ALL STARS）のプライベートサーバーです。このMacアプリはサーバー、Web UI、開発・MODツールを実行します。\n\nサーバーと開発ツール：elichikaプロジェクト（YumeMichi / arina999999997 / tatara_hisokaのフォーク）。MODツール：SIFAS-MODDING-HELPING-TOOLS。")
        case .action(let action):
            switch action {
            case .downloadArchive, .downloadArchiveProfile, .downloadPacks:
                if usesArchiveScope {
                    if action != .downloadArchive {
                        return model.text(
                            "Check the files required by the server's current game catalog for this scope. Download missing or invalid original files from archive.org. Local files that match their published SHA-256 are reused.",
                            "이 범위에서 현재 서버 카탈로그에 필요한 파일을 검사합니다. 누락되거나 손상된 원본 파일은 archive.org에서 받습니다. 공개된 SHA-256과 일치하는 로컬 파일은 재사용합니다.",
                            "選択範囲について、サーバーの現在のゲームカタログに必要なファイルを確認します。不足または破損した元ファイルをarchive.orgから取得し、公開SHA-256と一致するローカルファイルは再利用します。")
                    }
                    return model.text("Use archive.org for the selected original game files and required shared files. Existing files are checked by SHA256: matching files are reused, and missing or different files are downloaded and repaired. The selected count and size appear during preparation. Wi-Fi is recommended.", "선택한 원본 게임 파일과 필요한 공용 파일을 archive.org에서 받습니다. 기존 파일은 SHA256으로 확인해 일치하면 재사용하고, 없거나 내용이 다르면 내려받아 복구합니다. 준비 중 선택된 파일 수와 용량이 표시됩니다. Wi-Fi를 권장합니다.", "選択した元ゲームファイルと必要な共通ファイルをarchive.orgから取得します。既存ファイルをSHA256で確認し、一致すれば再利用、不足または内容が異なるファイルは取得して修復します。準備中にファイル数と容量を表示します。Wi-Fiを推奨します。")
                }
                return model.text("Use the configured original CDN to download missing files for the region, game platform and game language selected below, including required shared files. The selected and missing file counts appear in the console after scanning. Game language is independent of app language. Wi-Fi is recommended.", "설정된 원본 CDN에서 아래 지역·게임 플랫폼·게임 언어에 필요한 누락 파일과 공용 파일을 받습니다. 검사 후 선택 범위와 누락 파일 수가 콘솔에 표시됩니다. 게임 언어는 앱 언어와 별개입니다. Wi-Fi를 권장합니다.", "設定済みの元CDNから、以下の地域・ゲームプラットフォーム・ゲーム言語に必要な不足ファイルと共通ファイルを取得します。走査後、選択範囲と不足ファイル数をコンソールに表示します。ゲーム言語はアプリの言語とは別です。Wi-Fiを推奨します。")
            case .cdnCacheToggle:
                return model.consoleState?.cacheEnabled == true
                    ? model.text("Turn CDN cache off? Missing original files will use the original CDN without saving new local copies. Installed mods and downloaded files remain available.", "CDN 캐시를 끌까요? 없는 원본 파일은 기존 CDN에서 받고 새로 캐시에 저장하지 않습니다. 설치한 모드와 이미 받은 파일은 계속 사용할 수 있습니다.", "CDNキャッシュをオフにしますか？不足する元ファイルは元のCDNから取得し、新しく保存しません。MODと取得済みファイルは引き続き利用できます。")
                    : model.text("Turn CDN cache on? Missing packs will download on demand during play and be saved to packs/.", "CDN 캐시를 켤까요? 플레이 중 누락된 팩을 자동으로 받아 packs/에 저장합니다.", "CDNキャッシュをオンにしますか？プレイ中に不足パックを自動取得してpacks/に保存します。")
            case .rebuildAssets: return model.text("Rebuild master data now?", "마스터 데이터를 지금 재빌드할까요?", "マスターデータを今すぐ再構築しますか？")
            case .fixTrainingTrees: return model.text("Repair training-tree data now?", "트레이닝 트리 데이터를 지금 복구할까요?", "トレーニングツリーのデータを今すぐ修復しますか？")
            case .resetProgress:
                return model.consoleResetFinal ?
                    model.text("Erase progress for every account now?", "모든 계정의 진행 상황을 지울까요?", "全アカウントの進行状況を消去しますか？") :
                    model.text("This stops the server and resets every account. Logins and installed mods stay. Export accounts first.",
                        "서버를 중지하고 모든 계정의 진행 상황을 초기화합니다. 로그인 정보와 설치한 모드는 유지합니다. 먼저 계정을 내보내세요.",
                        "サーバーを停止し、全アカウントの進行状況を初期化します。ログインと導入済みMODは残ります。先にアカウントを保存してください。")
            case .resetServer:
                if model.consoleResetFinal {
                    return model.text("Really reset the server AND all accounts now? This CANNOT be undone.", "정말 서버와 모든 계정을 지금 초기화할까요? 되돌릴 수 없습니다.", "本当にサーバーとすべてのアカウントを今すぐ初期化しますか？元に戻せません。")
                }
                return model.text(
                    "This restores the ORIGINAL (vanilla) game data and removes EVERY installed or cloned mod costume / live / card. It ALSO resets ALL accounts to a new-account state.\n\nLogins are kept, so game clients can still connect to the fresh server.\n\nKept: settings (config), downloaded game packs, and your asset-library files (mod zips, extracted/modded bundles, backups).\n\nThis CANNOT be undone. Make a database backup (Server content) and export your accounts (Accounts) first if you may need this data again.",
                    "원본(바닐라) 게임 데이터를 복원하여 설치·복제된 모든 모드 의상 / 라이브 / 카드를 삭제합니다. 또한 모든 계정을 새 계정 상태로 초기화합니다.\n\n로그인 정보는 유지되므로 게임 클라이언트는 초기화된 서버에 계속 접속할 수 있습니다.\n\n유지되는 것: 설정(config), 다운로드한 게임 팩, 에셋 보관 폴더의 파일(모드 zip, 추출/수정 번들, 백업).\n\n되돌릴 수 없습니다. 데이터가 필요할 수 있다면 먼저 데이터베이스 백업(서버 콘텐츠)과 계정 내보내기(계정)를 해두세요.",
                    "オリジナル（バニラ）のゲームデータを復元し、インストール・クローンされたすべてのMOD衣装／ライブ／カードを削除します。さらに、すべてのアカウントを新規アカウント状態にリセットします。\n\nログイン情報は保持され、ゲームクライアントは初期化されたサーバーに引き続き接続できます。\n\n保持：設定（config）、ダウンロード済みパック、アセット保存先のファイル（MOD zip、抽出・編集済みバンドル、バックアップ）。\n\n元に戻せません。必要なら先にデータベースのバックアップ（サーバーコンテンツ）とアカウントのエクスポート（アカウント）を行ってください。")
            }
        }
    }

    // Adapted from MainActivity.showGuide / values{,-ko,-ja}/strings.xml;
    // Mac storage uses the selected library and does not need Android permissions.
    private var guideText: String {
        let address = model.connectionAddress ?? "http://127.0.0.1:8080"
        return model.text(
            "1. Wait until the status at the lower left says Server stopped. The first launch can take a few minutes.\n2. Click Start server and wait for Server running.\n3. Open the game and tap the title screen. The address the game connects to is \(address) (see the LL-hax guide to prepare the game app). To play from another phone or tablet, choose Allow devices on this Wi-Fi / LAN in App settings > Network, then connect that device’s game to this Mac’s LAN address.\n4. Optional: Download missing game files (archive.org) lets you choose what to download from archive.org. Everything in a scope is under Advanced. Files you already have are not downloaded again. In Download missing game files (choose source), choosing CDN lets you select the region, game platform, and game language separately.\n\nAndroid game: In game, hold the top-right corner for 2 seconds to open FOV settings. iOS / PlayCover: Settings is shown initially. After hiding its button, hold the top-right corner for 2 seconds to reopen the menu.\n\nCDN cache: when on, game files that are missing are downloaded during play and kept. Downloading in advance is optional. Keep Elichika running while downloads finish.\n\nPages: Server settings = settings of the game server; Accounts = manage and export accounts; Server content = install costumes and songs, backup and restore; Asset editing tools = edit costume and model files; 3D model = look at models.\n\nAsset library (chosen in App settings): \(model.libraryDirectory)\nsuit / live / card / livetimeline = where you put mod files to install; backup = backups; packs = downloaded game files; logs = logs; extracted / modded = models to edit and the edited results; sql = extra files applied to the database.\n\nBefore Reset server and accounts, make a database backup in Server content and export your accounts in Accounts.",
            "1. 왼쪽 아래 표시가 ‘서버 중지됨’이 될 때까지 기다리세요. 처음에는 몇 분 걸릴 수 있습니다.\n2. ‘서버 시작’을 누르고 ‘서버 실행 중’이 될 때까지 기다리세요.\n3. 게임을 켜고 타이틀 화면을 누르세요. 게임이 연결할 주소는 \(address)입니다(게임 앱 준비는 LL-hax 가이드 참고). 다른 휴대폰이나 태블릿에서 하려면 앱 설정 > 네트워크에서 ‘같은 Wi-Fi·LAN의 다른 기기 허용’을 고른 뒤, 그 기기의 게임은 이 Mac의 LAN 주소로 연결하세요.\n4. 선택 사항: ‘누락 게임 파일 받기 (archive.org)’에서 받을 범위를 고르세요. 범위 전체는 ‘고급’에서 받을 수 있습니다. 이미 있는 같은 파일은 다시 받지 않습니다. ‘누락 게임 파일 받기 (출처 선택)’에서 CDN을 고르면 지역·게임 플랫폼·게임 언어를 따로 선택할 수 있습니다.\n\nAndroid 게임: 게임 화면 오른쪽 위를 2초간 길게 누르면 FOV 설정창을 열 수 있습니다. iOS / PlayCover: 처음에는 Settings 버튼이 표시됩니다. 버튼을 숨긴 뒤에도 오른쪽 위를 2초간 길게 누르면 설정 메뉴를 다시 열 수 있습니다.\n\nCDN 캐시: 켜져 있으면 플레이 중 필요한 게임 파일을 자동으로 받아 저장해 둡니다. 미리 받아 두지 않아도 됩니다. 다운로드가 끝날 때까지 Elichika를 켜 두세요.\n\n화면: 서버 설정 = 게임 서버 설정; 계정 = 계정 관리와 내보내기; 서버 콘텐츠 = 의상·곡 설치, 백업과 복원; 에셋 편집 도구 = 의상·모델 파일 편집; 3D 모델 = 모델 보기.\n\n에셋 보관 폴더(앱 설정에서 고릅니다): \(model.libraryDirectory)\nsuit / live / card / livetimeline = 설치할 모드 파일을 넣는 곳; backup = 백업; packs = 받은 게임 파일; logs = 기록; extracted / modded = 편집할 모델과 편집한 결과; sql = 데이터베이스에 적용할 추가 파일.\n\n서버·계정 초기화 전에 서버 콘텐츠에서 데이터베이스를 백업하고 계정에서 계정을 내보내세요.",
            "1. 左下の表示が「サーバー停止中」になるまでお待ちください。初回は数分かかることがあります。\n2. 「サーバー開始」をクリックし、「サーバー実行中」になるまで待ちます。\n3. ゲームを起動してタイトル画面をタップします。ゲームの接続先は\(address)です（ゲームアプリの準備はLL-haxガイド参照）。別のスマートフォンやタブレットで遊ぶ場合は、アプリ設定 > ネットワークで「同じWi-Fi・LANの端末を許可」を選び、その端末のゲームはこのMacのLANアドレスに接続してください。\n4. 任意：「不足ゲームファイルを取得 (archive.org)」で取得する範囲を選べます。範囲全体は「高度な操作」から取得できます。すでにある同じファイルは再取得しません。「不足ゲームファイルを取得（取得元を選択）」でCDNを選ぶと、地域・ゲームプラットフォーム・ゲーム言語を個別に選べます。\n\nAndroidゲーム：ゲーム画面の右上を2秒間長押しするとFOV設定を開けます。iOS / PlayCover：最初はSettingsボタンが表示されます。ボタンを非表示にした後も、右上を2秒間長押しするとメニューを再び開けます。\n\nCDNキャッシュ：オンの場合、プレイ中に必要なゲームファイルを自動で取得して保存します。事前の取得は任意です。完了までElichikaを開いたままにしてください。\n\n画面：サーバー設定 = ゲームサーバーの設定、アカウント = アカウントの管理とエクスポート、サーバーコンテンツ = 衣装・曲のインストール、バックアップと復元、アセット編集ツール = 衣装・モデルファイルの編集、3Dモデル = モデルの表示。\n\nアセット保存先（アプリ設定で選択）：\(model.libraryDirectory)\nsuit / live / card / livetimeline = インストールするMODファイルを入れる場所、backup = バックアップ、packs = 取得したゲームファイル、logs = ログ、extracted / modded = 編集するモデルと編集結果、sql = データベースに適用する追加ファイル。\n\nサーバーとアカウントを初期化する前に、サーバーコンテンツでデータベースをバックアップし、アカウントでエクスポートしてください。")
    }
}

private struct SettingsView: View {
    @ObservedObject var model: AppModel
    var body: some View {
        Form {
            Section {
                Picker(model.text("Language", "언어", "言語"), selection: Binding(get: { model.language }, set: model.setLanguage)) {
                    Text("English").tag("en"); Text("한국어").tag("ko"); Text("日本語").tag("ja")
                }
                Picker(model.text("UI size", "UI 크기", "UIサイズ"), selection: Binding(get: { model.uiSize }, set: model.setUiSize)) {
                    ForEach(AppUiSize.allCases) { size in Text(size.title(model.language)).tag(size) }
                }.accessibilityIdentifier("settings.uiSize")
            }
            Section(model.text("Asset library", "에셋 보관 폴더", "アセット保存先")) {
                Text(model.libraryDirectory).font(.callout.monospaced()).textSelection(.enabled)
                HStack {
                    Button(model.text("Choose folder…", "폴더 선택…", "フォルダーを選択…")) { model.chooseLibraryDirectory() }.disabled(!model.canChangeStorage)
                    Button(model.text("Show in Finder", "Finder에서 보기", "Finderで表示")) { try? model.reveal(model.libraryDirectory) }
                }
                Text(model.text("Stop the server and finish running jobs before changing the asset folder.", "에셋 보관 폴더를 바꾸기 전에 서버와 실행 중인 작업을 중지하세요.", "保存先を変更する前にサーバーと実行中の処理を停止してください。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section(model.text("Server data", "서버 데이터", "サーバーデータ")) {
                Text(model.dataDirectory.path).font(.callout.monospaced()).textSelection(.enabled)
                Button(model.text("Show in Finder", "Finder에서 보기", "Finderで表示")) { try? model.reveal(model.dataDirectory.path) }
            }
            Section(model.text("Game data", "게임 데이터", "ゲームデータ")) {
                Picker(model.text("Game-data languages loaded at startup", "서버 시작 시 불러올 게임 데이터 언어", "起動時に読み込むゲームデータの言語"),
                       selection: Binding(get: { model.gameDataLocales ?? GameDataLanguage.all.rawValue }, set: model.setGameDataLocales)) {
                    ForEach(GameDataLanguage.allCases) { Text($0.title(model.language)).tag($0.rawValue) }
                    if let other = model.gameDataLocales, GameDataLanguage(rawValue: other) == nil { Text(other).tag(other) }
                }.disabled(!model.canChangeStorage || model.gameDataLocales == nil)
                    .accessibilityIdentifier("settings.gameDataLanguage")
                Text(model.text("Loading fewer languages can shorten server startup. Stop the server to change this; it applies the next time the server starts.", "필요한 언어만 불러오면 서버 시작 시간을 줄일 수 있습니다. 서버를 중지한 뒤 바꿀 수 있으며, 다음에 서버를 시작할 때 적용됩니다.", "必要な言語だけを読み込むと起動時間を短縮できます。サーバーを停止してから変更でき、次に起動した時に適用されます。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section(model.text("Automatic server stop (minutes)", "서버 자동 종료 (분)", "サーバー自動停止（分）")) {
                HStack {
                    TextField(model.text("Minutes", "분", "分"), text: $model.autoStopDraft)
                        .onSubmit { model.saveAutoStop() }
                    Button(model.text("Save", "저장", "保存")) { model.saveAutoStop() }
                        .disabled(!model.toolsReady || model.autoStopDraft == String(model.autoStopMinutes))
                }
                Text(model.text("0 disables the timer. Enter 1–10080 minutes. The countdown starts when the server starts, or when this setting changes while running. Costume installation pauses the timer; restarting starts a fresh countdown.", "0은 자동 종료를 끕니다. 1~10080분을 입력하세요. 서버 시작 시 또는 실행 중 이 설정을 변경한 시점부터 셉니다. 의상 설치 중에는 일시 중지되며 재실행 후 다시 셉니다.", "0で無効になります。1〜10080分を入力してください。サーバー開始時、または実行中に設定を変更した時から数えます。衣装のインストール中は一時停止し、再起動後に再び数えます。"))
                    .font(.caption).foregroundStyle(.secondary)
            }
            Section(model.text("Network", "네트워크", "ネットワーク")) {
                Picker(model.text("Server connections", "서버 연결 범위", "サーバーの接続範囲"),
                       selection: Binding(get: { ListenScope(address: model.serverAddressDraft) },
                                          set: { model.serverAddressDraft = $0.address(replacing: model.serverAddressDraft) })) {
                    Text(model.text("This Mac only", "이 Mac만", "このMacのみ")).tag(ListenScope.thisMac)
                    Text(model.text("Allow devices on this Wi-Fi / LAN", "같은 Wi-Fi·LAN의 다른 기기 허용", "同じWi-Fi・LANの端末を許可")).tag(ListenScope.network)
                    if ListenScope(address: model.serverAddressDraft) == .custom {
                        Text(model.text("Custom address", "직접 입력", "直接入力")).tag(ListenScope.custom)
                    }
                }.disabled(!model.canChangeStorage || !model.networkReady || model.savingNetwork)
                if ListenScope(address: model.serverAddressDraft) == .network {
                    Text(model.text("LAN sharing is off by default. When it is on, any device on this Wi-Fi / LAN can connect to the game server. Connect other clients to this Mac’s LAN address on the same port. PlayCover on this Mac continues to use 127.0.0.1. Server settings and Accounts open only on this Mac.", "LAN 공유의 기본값은 꺼짐입니다. 켜면 같은 Wi-Fi·LAN의 모든 기기가 게임 서버에 접속할 수 있습니다. 다른 클라이언트는 이 Mac의 LAN 주소와 같은 포트로 연결하세요. 이 Mac의 PlayCover는 계속 127.0.0.1을 사용합니다. 서버 설정과 계정 화면은 이 Mac에서만 열 수 있습니다.", "LAN共有は初期状態ではオフです。オンにすると、同じWi-Fi・LANのすべての端末がゲームサーバーに接続できます。他のクライアントはこのMacのLANアドレスの同じポートに接続します。このMacのPlayCoverは引き続き127.0.0.1を使用します。サーバー設定とアカウントはこのMacでのみ開けます。"))
                        .font(.caption).foregroundStyle(.secondary)
                }
                if ListenScope(address: model.serverAddressDraft) == .custom {
                    Text(model.text("Devices that can reach this address can connect to the game server. Server settings and Accounts open only on this Mac, while the server is stopped.", "이 주소에 접근할 수 있는 기기는 게임 서버에 접속할 수 있습니다. 서버 설정과 계정 화면은 이 Mac에서만, 서버가 중지된 동안 열 수 있습니다.", "このアドレスに到達できる端末はゲームサーバーに接続できます。サーバー設定とアカウントは、このMacでサーバーの停止中にのみ開けます。"))
                        .font(.caption).foregroundStyle(.secondary)
                }
                TextField(model.text("Listen address", "서버 수신 주소", "待ち受けアドレス"), text: $model.serverAddressDraft)
                    .disabled(!model.canChangeStorage || !model.networkReady || model.savingNetwork)
                TextField(model.text("Original game CDN URL", "원본 게임 CDN 주소", "元のゲームCDN URL"), text: $model.cdnServerDraft)
                    .disabled(!model.canChangeStorage || !model.networkReady || model.savingNetwork)
                Text(model.text("Keep the original CDN address here. Installed mod files are provided by Elichika automatically. CDN cache controls whether missing original files are saved locally.", "여기에는 기존 원본 CDN 주소를 유지하세요. 설치한 모드 파일은 Elichika에서 자동으로 제공합니다. CDN 캐시는 누락된 원본 파일을 로컬에 저장할지 결정합니다.", "元のCDNアドレスを維持してください。インストールしたMODファイルはElichikaが自動配信します。CDNキャッシュは不足している元ファイルを保存するかを設定します。"))
                    .font(.caption).foregroundStyle(.secondary)
                if let original = model.defaultCdnServer {
                    Button(model.text("Use default original CDN", "기본 원본 CDN 주소 사용", "既定の元CDNを使用")) { model.cdnServerDraft = original }
                        .disabled(!model.canChangeStorage || model.savingNetwork || model.cdnServerDraft == original)
                }
                HStack {
                    Button(model.text("Save network settings", "네트워크 설정 저장", "ネットワーク設定を保存")) { model.saveNetworkConfig() }
                        .disabled(!model.canChangeStorage || !model.networkChanged || model.savingNetwork)
                    Button(model.text("Reload", "다시 읽기", "再読み込み")) { Task { await model.loadNetworkConfig() } }
                        .disabled(!model.toolsReady || model.savingNetwork)
                    if let address = model.connectionAddress {
                        Button(model.text("Copy connection address", "연결 주소 복사", "接続アドレスをコピー")) {
                            NSPasteboard.general.clearContents(); NSPasteboard.general.setString(address, forType: .string)
                        }
                    }
                }
            }
            Section {
                Text("Elichika " + (Bundle.main.object(forInfoDictionaryKey: "ElichikaVersion") as? String ?? Bundle.main.object(forInfoDictionaryKey: "CFBundleShortVersionString") as? String ?? ""))
                Text("Apple silicon · macOS 13+").font(.caption).foregroundStyle(.secondary)
                Text(model.text("Quitting Elichika stops its server and bundled tools.", "Elichika를 종료하면 서버와 내장 도구도 함께 종료됩니다.", "Elichikaを終了するとサーバーと内蔵ツールも停止します。"))
                    .foregroundStyle(.secondary)
            }
        }.formStyle(.grouped)
            .onAppear {
                if !model.networkChanged { Task { await model.loadNetworkConfig() } }
                model.autoStopDraft = String(model.autoStopMinutes)
            }
            .task(id: model.toolsReady) { await model.loadGameDataLocales() }
    }
}
