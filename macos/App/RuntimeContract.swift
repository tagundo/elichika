import Foundation
import Darwin

struct RuntimeReady: Decodable {
    let controlURL: URL
    let adminURL: URL
    let toolsURL: URL
    let token: String
    let uiToken: String
    let dataDirectory: String
    let sukustaDirectory: String

    enum CodingKeys: String, CodingKey {
        case controlURL = "control_url", adminURL = "admin_url", toolsURL = "tools_url"
        case token, uiToken = "ui_token", dataDirectory = "data_dir", sukustaDirectory = "sukusta_dir"
    }

    func validate() throws {
        for url in [controlURL, adminURL, toolsURL] {
            guard TrustedOrigin(url) != nil else { throw NativeError.invalidReadiness }
        }
        guard Set([controlURL.port, adminURL.port, toolsURL.port]).count == 3,
              token.utf8.count >= 24, uiToken.utf8.count >= 24, token != uiToken,
              dataDirectory.hasPrefix("/"), sukustaDirectory.hasPrefix("/") else {
            throw NativeError.invalidReadiness
        }
    }
}

struct TrustedOrigin: Equatable, Hashable {
    let port: Int

    init?(_ url: URL) {
        guard url.scheme == "http", url.host == "127.0.0.1", url.user == nil, url.password == nil,
              let port = url.port, (1...65535).contains(port) else { return nil }
        self.port = port
    }

    func contains(_ url: URL) -> Bool { TrustedOrigin(url) == self }
}

struct RuntimeState: Decodable, Equatable {
    var phase = "preparing"
    var serverRunning = false
    var busy = false
    var prepared = false
    var lanURLs: [String] = []
    var connectionTip: String?
    var homePreview = "idle"
    var costumeRecovery = false
    var error: String?
    var progress: ProgressState?
    var server: ServerState?
    var management: ServerState?
    var console: ConsoleState?
    var logFile: String?

    struct ProgressState: Decodable, Equatable {
        let stage: String?
        let completed: Int?
        let total: Int?
        let current: String?

        let percent: Int?

        var displayPercent: Int? {
            guard let stage, let completed, let total, let percent,
                  total > 0, completed >= 0, completed <= total, (0...100).contains(percent) else { return nil }
            if stage == "complete" { return completed == 1 && total == 1 && percent == 100 ? 100 : nil }
            guard ["copying_data", "validating", "snapshot", "merging", "verifying", "publishing", "recovering"].contains(stage), percent < 100 else { return nil }
            return percent
        }
    }

    var serverLoading: Bool { serverRunning && server?.httpReady != true }

    struct WebUIEndpoint: Equatable {
        let url: URL
        let localWebUIToken: String?

        var initialRequest: URLRequest {
            var request = URLRequest(url: url)
            if let localWebUIToken {
                request.setValue(localWebUIToken, forHTTPHeaderField: "X-Elichika-Local-Access")
            }
            return request
        }
    }

    func webUIURL(path: String) -> URL? { webUIEndpoint(path: path)?.url }

    func webUIEndpoint(path: String) -> WebUIEndpoint? {
        let source: ServerState?
        if serverRunning {
            source = server?.httpReady == true ? server : nil
        } else {
            source = management?.running == true && management?.httpReady == true ? management : nil
        }
        guard path == "/webui/admin/" || path == "/webui/user/",
              let raw = source?.url, let base = URL(string: raw),
              let components = URLComponents(url: base, resolvingAgainstBaseURL: false),
              let port = components.port, (1...65535).contains(port), base.scheme == "http",
              base.user == nil, base.password == nil, components.query == nil, components.fragment == nil,
              ["", "/"].contains(components.path) else { return nil }
        let rawHost = (base.host ?? "").trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        guard serverRunning || rawHost == "127.0.0.1" else { return nil }
        let literal = rawHost == "localhost" ? "127.0.0.1" : rawHost
        guard IPAddress.isLiteral(literal) else { return nil }
        let normalized = ["0.0.0.0", "localhost"].contains(rawHost) ? "127.0.0.1" : rawHost == "::" ? "::1" : literal
        // The server refuses these pages to any peer that is not loopback.
        guard normalized == "::1" || normalized.hasPrefix("127.") else { return nil }
        let host = normalized.contains(":") ? "[\(normalized)]" : normalized
        guard let url = URL(string: "http://\(host):\(port)" + path) else { return nil }
        // This capability comes only from the authenticated native control
        // state. Never send it to a LAN endpoint or put it in a URL.
        let token = source?.localWebUIToken
        let validToken = token.map { value in
            value.utf8.count == 32 && value.utf8.allSatisfy {
                (48...57).contains($0) || (97...102).contains($0)
            }
        } ?? false
        let localToken = ["127.0.0.1", "::1"].contains(normalized) && validToken ? token : nil
        return WebUIEndpoint(url: url, localWebUIToken: localToken)
    }

    /// Closing the window must not end these without telling the user.
    var hasBackgroundWork: Bool { serverRunning || (prepared && busy) }

    var preparationPercent: Int? {
        guard phase == "preparing", !prepared else { return nil }
        return progress?.displayPercent
    }
    struct ServerState: Decodable, Equatable {
        let running: Bool?
        let pid: Int?
        let url: String?
        let status: String?
        let error: String?
        let httpReady: Bool?
        let localWebUIToken: String?
        let autoStopMinutes: Int?
        let autoStopMinutesLeft: Int?
        enum CodingKeys: String, CodingKey {
            case running, pid, url, status, error
            case httpReady = "http_ready", localWebUIToken = "local_webui_token"
            case autoStopMinutes = "auto_stop_minutes", autoStopMinutesLeft = "auto_stop_minutes_left"
        }
    }

    enum CodingKeys: String, CodingKey { case phase, busy, prepared, error, progress, server, management, console; case lanURLs = "lan_urls", serverRunning = "server_running", logFile = "log_file", connectionTip = "connection_tip", costumeRecovery = "costume_recovery", homePreview = "home_preview" }
    init() {}
    init(from decoder: Decoder) throws {
        let c = try decoder.container(keyedBy: CodingKeys.self)
        phase = try c.decodeIfPresent(String.self, forKey: .phase) ?? "preparing"
        serverRunning = try c.decodeIfPresent(Bool.self, forKey: .serverRunning) ?? false
        busy = try c.decodeIfPresent(Bool.self, forKey: .busy) ?? false
        lanURLs = try c.decodeIfPresent([String].self, forKey: .lanURLs) ?? []
        connectionTip = try c.decodeIfPresent(String.self, forKey: .connectionTip)
        homePreview = try c.decodeIfPresent(String.self, forKey: .homePreview) ?? "idle"
        costumeRecovery = try c.decodeIfPresent(Bool.self, forKey: .costumeRecovery) ?? false
        prepared = try c.decodeIfPresent(Bool.self, forKey: .prepared) ?? false
        error = try c.decodeIfPresent(String.self, forKey: .error)
        progress = try c.decodeIfPresent(ProgressState.self, forKey: .progress)
        server = try c.decodeIfPresent(ServerState.self, forKey: .server)
        management = try c.decodeIfPresent(ServerState.self, forKey: .management)
        console = try c.decodeIfPresent(ConsoleState.self, forKey: .console)
        logFile = try c.decodeIfPresent(String.self, forKey: .logFile)
    }
}

struct ConsoleState: Decodable, Equatable {
    var cacheEnabled: Bool?
    var job: Job?

    enum CodingKeys: String, CodingKey { case cacheEnabled = "cache_enabled", job }

    struct Job: Decodable, Equatable {
        let id: String
        let action: ConsoleAction
        let region: ConsoleRegion?
        let platform: ConsolePlatform?
        let language: ConsoleGameLanguage?
        let status: String
        let running: Bool
        let cancellable: Bool
        let message: String
        let error: String?
        let progress: Progress?

        struct Progress: Decodable, Equatable {
            let stage: String?
            let completed: Int?
            let total: Int?
            let current: String?
            let percent: Int?

            var fraction: Double? {
                if let completed, let total, total > 0, completed >= 0, completed <= total {
                    return Double(completed) / Double(total)
                }
                if let percent, (0...100).contains(percent) { return Double(percent) / 100 }
                return nil
            }
        }
    }
}

enum ConsoleRegion: String, CaseIterable, Identifiable, Decodable {
    case gl, jp, both
    var id: String { rawValue }
    static func defaultRegion(language: String) -> Self { language == "ja" ? .jp : .gl }
    func title(_ language: String) -> String {
        switch self {
        case .gl: return NativeText.value("GL (Global — EN / KO / ZH)", "GL (글로벌 — EN / KO / ZH)", "GL（グローバル — EN / KO / ZH）", language: language)
        case .jp: return NativeText.value("JP (Japan)", "JP (일본)", "JP（日本）", language: language)
        case .both: return NativeText.value("Both (GL + JP)", "둘 다 (GL + JP)", "両方（GL + JP）", language: language)
        }
    }
}

enum ConsolePlatform: String, CaseIterable, Identifiable, Decodable {
    case android, ios, both
    var id: String { rawValue }
    func title(_ language: String) -> String {
        switch self {
        case .android: return "Android"
        case .ios: return "iOS / PlayCover"
        case .both: return NativeText.value("Both platforms", "두 플랫폼", "両プラットフォーム", language: language)
        }
    }
}

enum ConsoleGameLanguage: String, CaseIterable, Identifiable, Decodable {
    case all, en, ko, zh, ja
    var id: String { rawValue }
    static func choices(region: ConsoleRegion) -> [Self] {
        switch region {
        case .gl: return [.all, .en, .ko, .zh]
        case .jp: return [.ja]
        case .both: return [.all]
        }
    }
    func title(_ language: String) -> String {
        switch self {
        case .all: return NativeText.value("All game languages", "모든 게임 언어", "すべてのゲーム言語", language: language)
        case .en: return "English (EN)"
        case .ko: return "한국어 (KO)"
        case .zh: return "中文 (ZH)"
        case .ja: return "日本語 (JA)"
        }
    }
}

enum ConsoleDownloadSource: String, CaseIterable, Identifiable {
    case cdn, archive
    var id: String { rawValue }
    var title: String { self == .cdn ? "CDN" : "archive.org" }
}

enum ConsoleArchiveScope: String, CaseIterable, Identifiable {
    case all, glAll, jpAll, glAndroid, glIOS, jpAndroid, jpIOS
    var id: String { rawValue }

    var selection: (region: ConsoleRegion, platform: ConsolePlatform, language: ConsoleGameLanguage) {
        switch self {
        case .all: return (.both, .both, .all)
        case .glAll: return (.gl, .both, .all)
        case .jpAll: return (.jp, .both, .ja)
        case .glAndroid: return (.gl, .android, .all)
        case .glIOS: return (.gl, .ios, .all)
        case .jpAndroid: return (.jp, .android, .ja)
        case .jpIOS: return (.jp, .ios, .ja)
        }
    }

    static func preferred(region: ConsoleRegion, allPlatforms: Bool) -> Self {
        switch region {
        case .gl: return allPlatforms ? .glAll : .glIOS
        case .jp: return allPlatforms ? .jpAll : .jpIOS
        case .both: return .all
        }
    }

    func title(_ language: String) -> String {
        switch self {
        case .all: return NativeText.value("All (GL + JP)", "전체 (GL + JP)", "すべて（GL + JP）", language: language)
        case .glAll: return NativeText.value("GL all", "GL 전체", "GL 全体", language: language)
        case .jpAll: return NativeText.value("JP all", "JP 전체", "JP 全体", language: language)
        case .glAndroid: return "GL · Android"
        case .glIOS: return "GL · iOS / PlayCover"
        case .jpAndroid: return "JP · Android"
        case .jpIOS: return "JP · iOS / PlayCover"
        }
    }
}

enum ConsoleAction: String, Decodable, Identifiable {
    case downloadArchive = "download_archive"
    case downloadArchiveProfile = "download_archive_profile"
    case downloadPacks = "download_packs"
    case cdnCacheToggle = "cdn_cache_toggle"
    case rebuildAssets = "rebuild_assets"
    case fixTrainingTrees = "fix_training_trees"
    case resetProgress = "reset_progress"
    var isReset: Bool { self == .resetProgress || self == .resetServer }
    case resetServer = "reset_server"
    var id: String { rawValue }
    var usesDownloadScope: Bool { self == .downloadArchiveProfile || self == .downloadPacks }
    func title(_ language: String) -> String {
        let values: (String, String, String)
        switch self {
        case .downloadArchive: values = ("Download everything in the chosen scope (archive.org)…", "고른 범위 전체 받기 (archive.org)…", "選んだ範囲をすべて取得 (archive.org)…")
        case .downloadArchiveProfile: values = ("Download missing game files (archive.org)…", "누락 게임 파일 받기 (archive.org)…", "不足ゲームファイルを取得 (archive.org)…")
        case .downloadPacks: values = ("Download missing game files (choose source)…", "누락 게임 파일 받기 (출처 선택)…", "不足ゲームファイルを取得（取得元を選択）…")
        case .cdnCacheToggle: values = ("CDN cache", "CDN 캐시", "CDNキャッシュ")
        case .rebuildAssets: values = ("Rebuild master data…", "마스터 데이터 재빌드…", "マスターデータ再構築…")
        case .fixTrainingTrees: values = ("Fix training trees…", "트레이닝 트리 복구…", "トレーニングツリー修復…")
        case .resetProgress: values = ("Reset all account progress…", "모든 계정의 진행 상황 초기화…", "全アカウントの進行状況を初期化…")
        case .resetServer: values = ("Reset server and accounts…", "서버·계정 초기화…", "サーバーとアカウントを初期化…")
        }
        return NativeText.value(values.0, values.1, values.2, language: language)
    }

    func resolvedDownloadAction(source: ConsoleDownloadSource) -> ConsoleAction {
        if self == .downloadArchive || (self == .downloadPacks && source == .archive) {
            return .downloadArchiveProfile
        }
        return self
    }

    func requestBody(region: ConsoleRegion? = nil, platform: ConsolePlatform? = nil,
                     gameLanguage: ConsoleGameLanguage? = nil) -> [String: String] {
        var body = ["action": rawValue, "confirmation": "STOP_SERVER"]
        if self == .downloadArchive || usesDownloadScope {
            body["region"] = (region ?? .gl).rawValue
        }
        if usesDownloadScope {
            body["platform"] = (platform ?? .ios).rawValue
            body["language"] = (gameLanguage ?? .all).rawValue
        }
        if self == .resetProgress { body["reset_confirmation"] = "RESET_PROGRESS_ONLY" }
        if self == .resetServer { body["reset_confirmation"] = "RESET_SERVER_AND_ACCOUNTS" }
        return body
    }
}

enum ConsolePresentation: Identifiable, Equatable {
    case action(ConsoleAction), guide, about
    var id: String {
        switch self {
        case .action(let action): return action.rawValue
        case .guide: return "guide"
        case .about: return "about"
        }
    }
    var action: ConsoleAction? { if case .action(let value) = self { return value }; return nil }
}

struct RuntimeLog: Decodable, Identifiable { let id: Int; let line: String }
struct RuntimeLogs: Decodable { let entries: [RuntimeLog]; let next: Int }
struct AuthorizedFiles: Decodable { let paths: [String] }

enum RuntimePreparationGate: Equatable {
    case ready, waiting, unavailable

    static func evaluate(ready: Bool, launching: Bool, running: Bool, failed: Bool, stopping: Bool) -> Self {
        guard !failed, !stopping else { return .unavailable }
        if ready { return .ready }
        // Launch queues the Process creation on the main actor; no PID exists yet.
        return launching || running ? .waiting : .unavailable
    }
}

struct AppTerminationGate {
    enum Phase { case idle, cleaning, ready }
    enum Decision: Equatable { case cleanUp, cancel, terminate }
    private(set) var phase: Phase = .idle

    mutating func request() -> Decision {
        switch phase {
        case .idle: phase = .cleaning; return .cleanUp
        case .cleaning: return .cancel
        case .ready: return .terminate
        }
    }

    mutating func cleanupFinished() {
        if case .cleaning = phase { phase = .ready }
    }
}

struct ServerNetworkConfig: Decodable, Equatable {
    let serverAddress: String
    let cdnServer: String
    let defaultCdnServer: String?
    enum CodingKeys: String, CodingKey { case serverAddress = "server_address", cdnServer = "cdn_server", defaultCdnServer = "default_cdn_server" }
    init(serverAddress: String, cdnServer: String, defaultCdnServer: String? = nil) {
        self.serverAddress = serverAddress; self.cdnServer = cdnServer; self.defaultCdnServer = defaultCdnServer
    }
    var localServerURL: URL? {
        let normalized = serverAddress.hasPrefix(":") ? "0.0.0.0" + serverAddress : serverAddress
        guard let value = URLComponents(string: "http://" + normalized),
              let host = value.host, value.user == nil, value.password == nil,
              value.path.isEmpty, value.query == nil, value.fragment == nil,
              let port = value.port, (1...65535).contains(port) else { return nil }
        let rawHost = host.trimmingCharacters(in: CharacterSet(charactersIn: "[]"))
        let local = ["0.0.0.0", "localhost"].contains(rawHost) ? "127.0.0.1" : rawHost == "::" ? "::1" : rawHost
        guard IPAddress.isLiteral(local) else { return nil }
        let formatted = local.contains(":") ? "[\(local)]" : local
        return URL(string: "http://\(formatted):\(port)")
    }
}

/// Which clients can reach the server. The port stays as it is.
enum ListenScope: String, CaseIterable, Identifiable {
    case thisMac, network, custom
    var id: String { rawValue }

    init(address: String) {
        switch address.range(of: ":", options: .backwards).map({ String(address[..<$0.lowerBound]) }) {
        case "127.0.0.1", "localhost", "[::1]": self = .thisMac
        case "", "0.0.0.0", "[::]": self = .network
        default: self = .custom
        }
    }

    func address(replacing current: String) -> String {
        let port = current.split(separator: ":").last.flatMap { Int($0) }.flatMap { (1...65535).contains($0) ? $0 : nil } ?? 8080
        switch self {
        case .thisMac: return "127.0.0.1:\(port)"
        case .network: return "0.0.0.0:\(port)"
        case .custom: return current
        }
    }
}

/// Which game data the server loads at its next start: config.json "locales".
enum GameDataLanguage: String, CaseIterable, Identifiable {
    case all = "ja,en,zh,ko", ja, en, ko, zh
    var id: String { rawValue }
    func title(_ language: String) -> String {
        switch self {
        case .all: return NativeText.value("All languages", "모든 언어", "すべての言語", language: language)
        case .ja: return NativeText.value("Japanese", "일본어", "日本語", language: language)
        case .en: return NativeText.value("English", "영어", "英語", language: language)
        case .ko: return NativeText.value("Korean", "한국어", "韓国語", language: language)
        case .zh: return NativeText.value("Chinese", "중국어", "中国語", language: language)
        }
    }
}

struct RuntimeSettings: Decodable {
    let locales: String?
}

enum AutoStop {
    static let range = 0...10_080
    static func minutes(_ text: String) -> Int? {
        Int(text.trimmingCharacters(in: .whitespaces)).flatMap { range.contains($0) ? $0 : nil }
    }
}

enum IPAddress {
    static func isLiteral(_ value: String) -> Bool {
        var v4 = in_addr(), v6 = in6_addr()
        return value.withCString { inet_pton(AF_INET, $0, &v4) == 1 || inet_pton(AF_INET6, $0, &v6) == 1 }
    }
}

struct NativeRequest: Decodable {
    // The viewer clamps the actual pane to the available window width. This
    // bound validates persisted preferences without imposing a desktop UI cap.
    static let viewerPanelWidthRange = 240...16_384
    enum Action: String, Decodable { case openFiles, chooseDirectory, reveal, setFullscreen, setLanguage, setViewerPanelWidth, setViewerFilesWidth, setPanelSettings, setEditorSurface, setSection }
    let id: String
    let action: Action
    let multiple: Bool?
    let extensions: [String]?
    let title: String?
    let path: String?
    let enabled: Bool?
    let language: String?
    let width: Int?
    let panelScope: String?
    let panelSettings: PanelPreferences?
    let editorSurface: EditorSurface?
    let section: String?
    let event: String?

    struct PanelPreferences: Codable {
        let hidden: [String]
        let order: [String]
        var isValid: Bool {
            [hidden, order].allSatisfy { values in
                values.count <= 256 && Set(values).count == values.count && values.allSatisfy { value in
                    (1...128).contains(value.utf8.count) &&
                    value.range(of: "^[A-Za-z0-9_-]+$", options: .regularExpression) != nil
                }
            }
        }
    }

    static func parse(_ body: Any) throws -> NativeRequest {
        guard JSONSerialization.isValidJSONObject(body) else { throw NativeError.invalidMessage }
        let data = try JSONSerialization.data(withJSONObject: body)
        guard data.count <= 32_768 else { throw NativeError.invalidMessage }
        let request = try JSONDecoder().decode(NativeRequest.self, from: data)
        guard (1...96).contains(request.id.utf8.count),
              request.id.unicodeScalars.allSatisfy({ CharacterSet.alphanumerics.union(CharacterSet(charactersIn: "-_:.")).contains($0) }),
              (request.extensions?.count ?? 0) <= 32, (request.title?.utf8.count ?? 0) <= 1024,
              (request.path?.utf8.count ?? 0) <= 16_384 else { throw NativeError.invalidMessage }
        if request.action == .setViewerPanelWidth {
            guard let width = request.width, width == 0 || viewerPanelWidthRange.contains(width) else { throw NativeError.invalidMessage }
        } else if request.action == .setViewerFilesWidth {
            guard let width = request.width, width == 0 || (160...360).contains(width) else { throw NativeError.invalidMessage }
        } else if request.action == .setEditorSurface {
            guard request.editorSurface != nil else { throw NativeError.invalidMessage }
        } else if request.action == .setSection {
            guard let section = request.section, AssetEditorSection(rawValue: section) != nil else { throw NativeError.invalidMessage }
            if let event = request.event, AssetSectionEvent(rawValue: event) == nil { throw NativeError.invalidMessage }
        } else if request.action == .setPanelSettings {
            guard let scope = request.panelScope, ["viewer", "tools", "content"].contains(scope),
                  let settings = request.panelSettings, settings.isValid else { throw NativeError.invalidMessage }
        }
        return request
    }
}

enum NativeError: LocalizedError {
    case invalidReadiness, invalidMessage, runtimeUnavailable, invalidResponse, deniedPath, runtimeExited
    case windowUnavailable, fullscreenChanging, timeout(String)
    case service(String)
    var errorDescription: String? { message(language: "en") }

    func message(language: String) -> String {
        func text(_ en: String, _ ko: String, _ ja: String) -> String {
            NativeText.value(en, ko, ja, language: language)
        }
        switch self {
        case .invalidReadiness:
            return text("The bundled runtime returned an invalid local endpoint.", "내장 도구가 올바르지 않은 로컬 주소를 반환했습니다.", "内蔵ツールが無効なローカルアドレスを返しました。")
        case .invalidMessage:
            return text("The requested native action is invalid.", "앱에 보낸 요청이 올바르지 않습니다.", "アプリへのリクエストが正しくありません。")
        case .runtimeUnavailable:
            return text("The local tools are not ready.", "로컬 도구가 아직 준비되지 않았습니다.", "ローカルツールの準備ができていません。")
        case .invalidResponse:
            return text("The local runtime returned an invalid response.", "로컬 도구가 올바르지 않은 응답을 반환했습니다.", "ローカルツールが無効な応答を返しました。")
        case .deniedPath:
            return text("Choose this file or folder before opening it from the app.", "앱에서 열려면 먼저 해당 파일이나 폴더를 선택하세요.", "アプリで開くには、先にファイルまたはフォルダを選んでください。")
        case .runtimeExited:
            return text("The bundled runtime stopped unexpectedly. See the console for details.", "내장 도구가 예기치 않게 중단됐습니다. 자세한 내용은 콘솔에서 확인하세요.", "内蔵ツールが予期せず停止しました。詳しくはコンソールを確認してください。")
        case .windowUnavailable:
            return text("The app window is not available.", "앱 창을 사용할 수 없습니다.", "アプリのウィンドウを使用できません。")
        case .fullscreenChanging:
            return text("The window is changing fullscreen mode.", "전체 화면 모드를 전환하고 있습니다.", "フルスクリーンモードを切り替えています。")
        case .timeout(let stage):
            switch stage {
            case "the bundled tools":
                return text("Timed out while waiting for the bundled tools.", "내장 도구가 정해진 시간 안에 준비되지 않았습니다.", "内蔵ツールが時間内に起動しませんでした。")
            case "fullscreen":
                return text("Timed out while waiting for fullscreen.", "전체 화면 전환 시간이 초과됐습니다.", "フルスクリーンへの切り替えがタイムアウトしました。")
            default:
                return text("Timed out while waiting for \(stage).", "작업 대기 시간이 초과됐습니다: \(stage)", "処理の待機がタイムアウトしました: \(stage)")
            }
        case .service(let value): return NativeText.serviceMessage(value, language: language)
        }
    }
}

enum EditorSurface: String, Codable, CaseIterable, Sendable {
    case tools, viewer, mv
    var section: AppSection {
        switch self {
        case .tools: return .assets
        case .viewer: return .viewer
        case .mv: return .mv
        }
    }
    var command: String {
        switch self {
        case .tools: return AssetEditorCommand.showTools.rawValue
        case .viewer: return AssetEditorCommand.showViewer.rawValue
        case .mv: return AssetEditorCommand.showMV.rawValue
        }
    }
    var appSection: AppSection { section }

    static func embeddedURL(_ base: URL, section: Self) -> URL? {
        guard TrustedOrigin(base) != nil,
              var components = URLComponents(url: base, resolvingAgainstBaseURL: false) else { return nil }
        var items = components.queryItems ?? []
        items.removeAll { $0.name == "embedded" }
        items.append(URLQueryItem(name: "embedded", value: "1"))
        components.queryItems = items
        components.fragment = section.rawValue
        return components.url
    }
}

typealias AssetEditorSection = EditorSurface

enum AssetEditorCommand: String {
    case showTools, showViewer, showMV, openModel, saveModel, openMV, saveMV

    var surface: EditorSurface {
        switch self {
        case .showTools: return .tools
        case .showViewer, .openModel, .saveModel: return .viewer
        case .showMV, .openMV, .saveMV: return .mv
        }
    }
}

enum AppSection: String, CaseIterable, Identifiable {
    case server, accounts, serverSettings, content, assets, viewer, mv, settings
    var id: String { rawValue }
    var symbol: String {
        switch self {
        case .server: return "server.rack"
        case .accounts: return "person.crop.circle"
        case .serverSettings: return "slider.horizontal.3"
        case .content: return "externaldrive"
        case .assets: return "wrench.and.screwdriver"
        case .viewer: return "cube.transparent"
        case .mv: return "film"
        case .settings: return "gearshape"
        }
    }
    func title(_ language: String) -> String {
        let strings: [String: [String]] = [
            "server": ["Server", "서버", "サーバー"],
            "accounts": ["Accounts", "계정", "アカウント"],
            "content": ["Server content", "서버 콘텐츠", "サーバーコンテンツ"],
            "assets": ["Asset editing tools", "에셋 편집 도구", "アセット編集ツール"],
            "viewer": ["3D model", "3D 모델", "3Dモデル"],
            "mv": ["3D MV", "3D MV", "3D MV"],
            "settings": ["App settings", "앱 설정", "アプリ設定"],
            "serverSettings": ["Server settings", "서버 설정", "サーバー設定"],
        ]
        return strings[rawValue]![language == "ko" ? 1 : language == "ja" ? 2 : 0]
    }

    var assetEditorSection: AssetEditorSection? {
        switch self {
        case .assets: return .tools
        case .viewer: return .viewer
        case .mv: return .mv
        default: return nil
        }
    }
}

enum AssetSectionEvent: String { case ready, change }

/// Keep the latest native destination while the shared page is loading.
struct AssetNavigationState {
    private(set) var desired: AssetEditorSection
    private(set) var sent: AssetEditorSection?

    init(desired: AssetEditorSection = .tools) { self.desired = desired }
    var needsUpdate: Bool { sent != desired }
    mutating func select(_ section: AssetEditorSection) { desired = section }
    mutating func selectFromRender(_ section: AssetEditorSection,
                                   currentSelection: AssetEditorSection?) -> Bool {
        guard currentSelection == section else { return false }
        select(section)
        return true
    }
    mutating func pageReady() { sent = nil }
    mutating func markSent(_ section: AssetEditorSection) {
        if section == desired { sent = section }
    }
    mutating func retry(_ section: AssetEditorSection) {
        if section == desired && sent == section { sent = nil }
    }
    mutating func pageChanged(_ section: AssetEditorSection) {
        desired = section; sent = section
    }
}

enum NativeText {
    static func value(_ english: String, _ korean: String, _ japanese: String, language: String) -> String {
        language == "ko" ? korean : language == "ja" ? japanese : english
    }

    static func serviceMessage(_ source: String, language: String) -> String {
        switch source {
        case "SERVER_ADDRESS_INVALID":
            return value("Enter a valid server address.", "서버 주소를 올바르게 입력하세요.", "サーバーアドレスを正しく入力してください。", language: language)
        case "AUTO_STOP_INVALID":
            return value("Enter a whole number from 0 to 10080.", "0~10080 사이의 정수를 입력하세요.", "0〜10080の整数を入力してください。", language: language)
        case "CDN_URL_INVALID":
            return value("Enter a valid original CDN address.", "원본 CDN 주소를 올바르게 입력하세요.", "配信元CDNのアドレスを正しく入力してください。", language: language)
        case "CONFIG_INVALID", "CONFIG_SYMLINK":
            return value("The configuration file cannot be used. Check config.json.", "설정 파일을 사용할 수 없습니다. config.json을 확인하세요.", "設定ファイルを使用できません。config.jsonを確認してください。", language: language)
        case "Server files are not ready.":
            return value(source, "서버 파일이 아직 준비되지 않았습니다.", "サーバーファイルの準備ができていません。", language: language)
        case "Server files are being prepared.":
            return value(source, "서버 파일을 준비 중입니다.", "サーバーファイルを準備しています。", language: language)
        case "Bundled server executable is unavailable.":
            return value(source, "내장 서버 실행 파일을 사용할 수 없습니다.", "内蔵サーバーの実行ファイルを使用できません。", language: language)
        case "A Console operation is running. Retry after it finishes.":
            return value(source, "콘솔에서 작업이 진행 중입니다. 작업이 끝난 뒤 다시 시도하세요.", "コンソールで処理を実行中です。終了後にもう一度お試しください。", language: language)
        case "Configuration could not be read. Retry after the current operation.":
            return value(source, "설정을 읽을 수 없습니다. 현재 작업이 끝난 뒤 다시 시도하세요.", "設定を読み込めませんでした。現在の処理が終わってからもう一度お試しください。", language: language)
        case "Another Elichika window is using this data folder.":
            return value(source, "다른 Elichika 창이 이 데이터 폴더를 사용 중입니다.", "別のElichikaウィンドウがこのデータフォルダを使用しています。", language: language)
        case "The CDN cache setting could not be read. Check config.json.":
            return value(source, "CDN 캐시 설정을 읽을 수 없습니다. config.json을 확인하세요.", "CDNキャッシュの設定を読み込めませんでした。config.jsonを確認してください。", language: language)
        case "CDN cache change was not saved to config.json. Check the console.":
            return value(source, "CDN 캐시 변경 사항을 config.json에 저장하지 못했습니다. 콘솔을 확인하세요.", "CDNキャッシュの変更をconfig.jsonに保存できませんでした。コンソールを確認してください。", language: language)
        default:
            return source
        }
    }
}
