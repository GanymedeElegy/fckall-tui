import Cocoa
import WebKit

private enum AppConfig {
    static let defaultProjectPath = "/Users/aleksandr/vibe"
    static let bundleDisplayName = "F#CK ALL"
    static let windowAutosaveName = "SuperDisciplinaMainWindow"
    static let zoomDefaultsKey = "SuperDisciplinaPageZoom"
    static let defaultPort = 5000
    static let serverStartupTimeout: TimeInterval = 12.0
    static let pollInterval: TimeInterval = 0.12
}

private enum ZoomLimits {
    static let min: CGFloat = 0.7
    static let max: CGFloat = 1.6
    static let step: CGFloat = 0.1
}

private extension NSToolbarItem.Identifier {
    static let back = NSToolbarItem.Identifier("sd.back")
    static let forward = NSToolbarItem.Identifier("sd.forward")
    static let home = NSToolbarItem.Identifier("sd.home")
    static let reload = NSToolbarItem.Identifier("sd.reload")
    static let sleep = NSToolbarItem.Identifier("sd.sleep")
    static let anki = NSToolbarItem.Identifier("sd.anki")
}

private enum Palette {
    static let background = NSColor(calibratedRed: 0.027, green: 0.039, blue: 0.071, alpha: 1.0)
    static let panel = NSColor(calibratedRed: 0.067, green: 0.102, blue: 0.169, alpha: 1.0)
    static let panelBorder = NSColor(calibratedRed: 1.0, green: 1.0, blue: 1.0, alpha: 0.10)
    static let accent = NSColor(calibratedRed: 0.541, green: 0.486, blue: 1.0, alpha: 1.0)
    static let text = NSColor(calibratedRed: 0.945, green: 0.929, blue: 0.902, alpha: 1.0)
    static let muted = NSColor(calibratedRed: 0.631, green: 0.655, blue: 0.722, alpha: 1.0)
    static let faint = NSColor(calibratedRed: 0.459, green: 0.486, blue: 0.565, alpha: 1.0)
}

private struct ServerEndpoint {
    let port: Int
    let ownsProcess: Bool

    var baseURL: URL {
        URL(string: "http://127.0.0.1:\(port)/")!
    }
}

private final class BackendController {
    private let projectPath: String
    private var process: Process?
    private var stderrPipe: Pipe?
    private var stderrBuffer = Data()
    private let stderrLock = NSLock()
    private(set) var endpoint: ServerEndpoint?

    init(projectPath: String) {
        self.projectPath = projectPath
    }

    var isRunningOwnedProcess: Bool {
        process?.isRunning ?? false
    }

    func recentErrorOutput() -> String {
        stderrLock.lock()
        let data = stderrBuffer
        stderrLock.unlock()
        let text = String(data: data, encoding: .utf8) ?? ""
        return text.trimmingCharacters(in: .whitespacesAndNewlines)
    }

    func startOrAttach(completion: @escaping (Result<ServerEndpoint, Error>) -> Void) {
        DispatchQueue.global(qos: .userInitiated).async {
            do {
                let ep = try self.startOrAttachSync()
                self.endpoint = ep
                DispatchQueue.main.async {
                    completion(.success(ep))
                }
            } catch {
                DispatchQueue.main.async {
                    completion(.failure(error))
                }
            }
        }
    }

    func stop() {
        guard let proc = process else { return }
        process = nil

        if let pipe = stderrPipe {
            pipe.fileHandleForReading.readabilityHandler = nil
            stderrPipe = nil
        }

        if proc.isRunning {
            proc.terminate()
            let deadline = Date().addingTimeInterval(2.0)
            while proc.isRunning && Date() < deadline {
                Thread.sleep(forTimeInterval: 0.05)
            }
            if proc.isRunning {
                kill(proc.processIdentifier, SIGKILL)
            }
        }
    }

    private func startOrAttachSync() throws -> ServerEndpoint {
        // 1. Check whether the journal is already running on the default localhost:5000.
        if Self.isJournalResponding(on: AppConfig.defaultPort) {
            return ServerEndpoint(port: AppConfig.defaultPort, ownsProcess: false)
        }

        // 2. Verify project directory & Python interpreter.
        let fm = FileManager.default
        let pkgAppPy = (projectPath as NSString).appendingPathComponent("src/fckall/web/app.py")
        let legacyAppPy = (projectPath as NSString).appendingPathComponent("app.py")
        guard fm.fileExists(atPath: pkgAppPy) || fm.fileExists(atPath: legacyAppPy) else {
            throw NSError(
                domain: "SuperDisciplina",
                code: 1,
                userInfo: [
                    NSLocalizedDescriptionKey: "Не найден файл проекта: \(pkgAppPy)",
                    NSLocalizedRecoverySuggestionErrorKey: "Проверьте, что папка проекта находится по пути \(projectPath), или пересоберите приложение скриптом desktop/build_app.sh."
                ]
            )
        }

        let pythonPath = try resolvePythonExecutable()

        // 3. Prefer port 5000 if free (matches web app), otherwise pick an ephemeral local port.
        let chosenPort: Int
        if Self.isPortFree(AppConfig.defaultPort) {
            chosenPort = AppConfig.defaultPort
        } else {
            chosenPort = try Self.findFreePort()
        }

        // 4. Launch Flask app via werkzeug make_server without modifying app.py.
        // Mirrors app.py's __main__ block (init_db + google_calendar.monitor + threaded make_server).
        let bootstrapCode = """
import os, signal, sys, time
from threading import Event, Thread
from werkzeug.serving import make_server
src_dir = os.path.join(os.getcwd(), "src")
if os.path.isdir(src_dir) and src_dir not in sys.path:
    sys.path.insert(0, src_dir)
from fckall.web import app as sd_app
from fckall.core import google_calendar, models

port = int(sys.argv[1])
parent_pid = os.getppid()
models.init_db()
stop_calendar = Event()
server = make_server("127.0.0.1", port, sd_app.app, threaded=True)

def _trigger_shutdown():
    stop_calendar.set()
    Thread(target=server.shutdown, daemon=True).start()

def _handle_stop(_signum, _frame):
    _trigger_shutdown()

def _watch_parent():
    while not stop_calendar.is_set():
        if os.getppid() != parent_pid:
            _trigger_shutdown()
            return
        time.sleep(0.5)

signal.signal(signal.SIGTERM, _handle_stop)
signal.signal(signal.SIGINT, _handle_stop)

Thread(target=google_calendar.monitor, args=(stop_calendar,), daemon=True).start()
Thread(target=_watch_parent, daemon=True).start()
try:
    server.serve_forever()
finally:
    stop_calendar.set()
    server.server_close()
"""

        let proc = Process()
        proc.executableURL = URL(fileURLWithPath: pythonPath)
        proc.arguments = ["-u", "-c", bootstrapCode, String(chosenPort)]
        proc.currentDirectoryURL = URL(fileURLWithPath: projectPath)

        var env = ProcessInfo.processInfo.environment
        let extraPath = "/usr/local/bin:/opt/homebrew/bin:/usr/bin:/bin:/usr/sbin:/sbin"
        if let existing = env["PATH"], !existing.isEmpty {
            env["PATH"] = "\(extraPath):\(existing)"
        } else {
            env["PATH"] = extraPath
        }
        env["PYTHONUNBUFFERED"] = "1"
        env["PYTHONIOENCODING"] = "utf-8"
        proc.environment = env

        let pipe = Pipe()
        stderrBuffer.removeAll(keepingCapacity: false)
        pipe.fileHandleForReading.readabilityHandler = { [weak self] handle in
            let chunk = handle.availableData
            guard !chunk.isEmpty, let self = self else { return }
            self.stderrLock.lock()
            self.stderrBuffer.append(chunk)
            if self.stderrBuffer.count > 16384 {
                self.stderrBuffer.removeFirst(self.stderrBuffer.count - 16384)
            }
            self.stderrLock.unlock()
        }
        proc.standardError = pipe
        proc.standardOutput = FileHandle.nullDevice

        try proc.run()
        self.process = proc
        self.stderrPipe = pipe

        // 5. Wait until HTTP server is actually answering requests.
        let deadline = Date().addingTimeInterval(AppConfig.serverStartupTimeout)
        while Date() < deadline {
            if !proc.isRunning {
                let errText = recentErrorOutput()
                let details = errText.isEmpty ? "Код завершения: \(proc.terminationStatus)." : errText
                throw NSError(
                    domain: "SuperDisciplina",
                    code: 2,
                    userInfo: [
                        NSLocalizedDescriptionKey: "Локальный сервер остановился при запуске.",
                        NSLocalizedRecoverySuggestionErrorKey: details
                    ]
                )
            }
            if Self.isJournalResponding(on: chosenPort) {
                return ServerEndpoint(port: chosenPort, ownsProcess: true)
            }
            Thread.sleep(forTimeInterval: AppConfig.pollInterval)
        }

        stop()
        let errText = recentErrorOutput()
        throw NSError(
            domain: "SuperDisciplina",
            code: 3,
            userInfo: [
                NSLocalizedDescriptionKey: "Локальный сервер не ответил за \(Int(AppConfig.serverStartupTimeout)) с.",
                NSLocalizedRecoverySuggestionErrorKey: errText.isEmpty ? "Попробуйте запустить ./run.command в терминале для диагностики." : errText
            ]
        )
    }

    private func resolvePythonExecutable() throws -> String {
        let fm = FileManager.default
        let venvPython = (projectPath as NSString).appendingPathComponent(".venv/bin/python")
        if fm.isExecutableFile(atPath: venvPython) {
            return venvPython
        }
        let candidates = ["/usr/local/bin/python3", "/opt/homebrew/bin/python3", "/usr/bin/python3"]
        for path in candidates where fm.isExecutableFile(atPath: path) {
            return path
        }
        throw NSError(
            domain: "SuperDisciplina",
            code: 4,
            userInfo: [
                NSLocalizedDescriptionKey: "Не найден интерпретатор Python.",
                NSLocalizedRecoverySuggestionErrorKey: "Убедитесь, что в \(projectPath)/.venv установлено окружение (запустите ./run.command один раз)."
            ]
        )
    }

    private static func isPortFree(_ port: Int) -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { close(fd) }

        var opt: Int32 = 1
        setsockopt(fd, SOL_SOCKET, SO_REUSEADDR, &opt, socklen_t(MemoryLayout<Int32>.size))

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = in_port_t(port).bigEndian
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

        let result = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        return result == 0
    }

    private static func findFreePort() throws -> Int {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else {
            throw NSError(domain: "SuperDisciplina", code: 5, userInfo: [NSLocalizedDescriptionKey: "Не удалось создать сокет для выбора порта."])
        }
        defer { close(fd) }

        var addr = sockaddr_in()
        addr.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        addr.sin_family = sa_family_t(AF_INET)
        addr.sin_port = 0
        addr.sin_addr = in_addr(s_addr: inet_addr("127.0.0.1"))

        let bindResult = withUnsafePointer(to: &addr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                bind(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size))
            }
        }
        guard bindResult == 0 else {
            throw NSError(domain: "SuperDisciplina", code: 6, userInfo: [NSLocalizedDescriptionKey: "Не удалось подобрать свободный локальный порт."])
        }

        var boundAddr = sockaddr_in()
        var len = socklen_t(MemoryLayout<sockaddr_in>.size)
        let nameResult = withUnsafeMutablePointer(to: &boundAddr) {
            $0.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                getsockname(fd, $0, &len)
            }
        }
        guard nameResult == 0 else {
            throw NSError(domain: "SuperDisciplina", code: 7, userInfo: [NSLocalizedDescriptionKey: "Не удалось определить номер локального порта."])
        }
        return Int(UInt16(bigEndian: boundAddr.sin_port))
    }

    private static func isJournalResponding(on port: Int) -> Bool {
        guard let url = URL(string: "http://127.0.0.1:\(port)/") else { return false }
        var request = URLRequest(url: url)
        request.httpMethod = "GET"
        request.timeoutInterval = 0.6
        request.cachePolicy = .reloadIgnoringLocalAndRemoteCacheData

        let sem = DispatchSemaphore(value: 0)
        var ok = false
        let config = URLSessionConfiguration.ephemeral
        config.timeoutIntervalForRequest = 0.6
        config.timeoutIntervalForResource = 0.8
        let session = URLSession(configuration: config)
        let task = session.dataTask(with: request) { data, response, error in
            if error == nil,
               let http = response as? HTTPURLResponse,
               http.statusCode == 200,
               let body = data,
               let html = String(data: body, encoding: .utf8),
               (html.contains("fck-all-super-disciplina") || html.contains("F#CK ALL") || html.contains("Супер-дисциплина")) {
                ok = true
            }
            sem.signal()
        }
        task.resume()
        _ = sem.wait(timeout: .now() + 0.9)
        session.invalidateAndCancel()
        return ok
    }
}

private final class LoadingBackdropView: NSView {
    override func makeBackingLayer() -> CALayer {
        let layer = CAGradientLayer()
        layer.colors = [
            NSColor(calibratedRed: 0.071, green: 0.098, blue: 0.180, alpha: 1.0).cgColor,
            Palette.background.cgColor,
        ]
        layer.locations = [0, 1]
        layer.startPoint = CGPoint(x: 0.5, y: 1)
        layer.endPoint = CGPoint(x: 0.5, y: 0)
        return layer
    }
}

private final class AppDelegate: NSObject, NSApplicationDelegate, NSWindowDelegate, NSToolbarDelegate, WKNavigationDelegate, WKUIDelegate, WKDownloadDelegate {
    private var window: NSWindow!
    private var webView: WKWebView!
    private var loadingOverlay: NSView!
    private var spinner: NSProgressIndicator!
    private var loadingLabel: NSTextField!

    private let backend: BackendController
    private var baseURL: URL?
    private var activeDownloads: [ObjectIdentifier: URL] = [:]
    private var sigtermSource: DispatchSourceSignal?
    private var sigintSource: DispatchSourceSignal?

    override init() {
        let configuredPath = (Bundle.main.object(forInfoDictionaryKey: "SDProjectPath") as? String)
            .flatMap { $0.isEmpty ? nil : $0 }
            ?? ProcessInfo.processInfo.environment["SUPER_DISCIPLINA_DIR"]
            ?? AppConfig.defaultProjectPath
        self.backend = BackendController(projectPath: configuredPath)
        super.init()
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        installSignalHandlers()
        setupMainMenu()
        setupWindow()
        startBackendAndLoad()
    }

    private func installSignalHandlers() {
        signal(SIGTERM, SIG_IGN)
        let term = DispatchSource.makeSignalSource(signal: SIGTERM, queue: .main)
        term.setEventHandler {
            NSApp.terminate(nil)
        }
        term.resume()
        sigtermSource = term

        signal(SIGINT, SIG_IGN)
        let intr = DispatchSource.makeSignalSource(signal: SIGINT, queue: .main)
        intr.setEventHandler {
            NSApp.terminate(nil)
        }
        intr.resume()
        sigintSource = intr
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool {
        // Closing the window quits the app (and stops the owned local server cleanly).
        return true
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        if !flag {
            window.makeKeyAndOrderFront(nil)
        }
        return true
    }

    func applicationWillTerminate(_ notification: Notification) {
        backend.stop()
    }

    // MARK: - Window & UI Setup

    private func setupWindow() {
        let screenFrame = NSScreen.main?.visibleFrame ?? NSRect(x: 0, y: 0, width: 1280, height: 800)
        let defaultWidth = min(1240, max(960, screenFrame.width * 0.88))
        let defaultHeight = min(820, max(660, screenFrame.height * 0.88))
        let originX = screenFrame.midX - defaultWidth / 2
        let originY = screenFrame.midY - defaultHeight / 2
        let rect = NSRect(x: originX, y: originY, width: defaultWidth, height: defaultHeight)

        let style: NSWindow.StyleMask = [.titled, .closable, .miniaturizable, .resizable]
        window = NSWindow(contentRect: rect, styleMask: style, backing: .buffered, defer: false)
        window.title = AppConfig.bundleDisplayName
        window.minSize = NSSize(width: 760, height: 540)
        window.backgroundColor = Palette.background
        window.isReleasedWhenClosed = false
        window.delegate = self
        window.setFrameAutosaveName(AppConfig.windowAutosaveName)
        if #available(macOS 11.0, *) {
            window.titlebarSeparatorStyle = .none
            window.toolbarStyle = .unified
        }

        let toolbar = NSToolbar(identifier: "SuperDisciplinaMainToolbar")
        toolbar.delegate = self
        toolbar.displayMode = .iconOnly
        toolbar.allowsUserCustomization = false
        toolbar.autosavesConfiguration = false
        window.toolbar = toolbar

        let contentView = NSView(frame: window.contentRect(forFrameRect: rect))
        contentView.autoresizingMask = [.width, .height]
        contentView.wantsLayer = true
        contentView.layer?.backgroundColor = Palette.background.cgColor
        window.contentView = contentView

        let config = WKWebViewConfiguration()
        config.mediaTypesRequiringUserActionForPlayback = []
        config.websiteDataStore = .default()
        config.preferences.javaScriptCanOpenWindowsAutomatically = false
        if #available(macOS 11.0, *) {
            config.defaultWebpagePreferences.allowsContentJavaScript = true
        }

        webView = WKWebView(frame: contentView.bounds, configuration: config)
        webView.autoresizingMask = [.width, .height]
        webView.navigationDelegate = self
        webView.uiDelegate = self
        webView.allowsBackForwardNavigationGestures = true
        webView.setValue(false, forKey: "drawsBackground")
        if #available(macOS 12.0, *) {
            webView.underPageBackgroundColor = Palette.background
        }

        let savedZoom = UserDefaults.standard.double(forKey: AppConfig.zoomDefaultsKey)
        if savedZoom >= Double(ZoomLimits.min) && savedZoom <= Double(ZoomLimits.max) {
            webView.pageZoom = CGFloat(savedZoom)
        }

        contentView.addSubview(webView)
        buildLoadingOverlay(in: contentView)

        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    private func buildLoadingOverlay(in contentView: NSView) {
        loadingOverlay = LoadingBackdropView(frame: contentView.bounds)
        loadingOverlay.autoresizingMask = [.width, .height]
        loadingOverlay.wantsLayer = true

        let card = NSView()
        card.wantsLayer = true
        card.layer?.backgroundColor = Palette.panel.cgColor
        card.layer?.cornerRadius = 22
        card.layer?.borderWidth = 1
        card.layer?.borderColor = Palette.panelBorder.cgColor
        card.layer?.shadowColor = NSColor.black.cgColor
        card.layer?.shadowOpacity = 0.45
        card.layer?.shadowRadius = 30
        card.layer?.shadowOffset = CGSize(width: 0, height: -14)
        card.translatesAutoresizingMaskIntoConstraints = false

        let badge = NSView()
        badge.wantsLayer = true
        badge.layer?.backgroundColor = Palette.accent.withAlphaComponent(0.14).cgColor
        badge.layer?.cornerRadius = 15
        badge.layer?.borderWidth = 1
        badge.layer?.borderColor = Palette.accent.withAlphaComponent(0.35).cgColor
        badge.translatesAutoresizingMaskIntoConstraints = false

        let badgeGlyph = NSTextField(labelWithString: "✓")
        badgeGlyph.font = NSFont.systemFont(ofSize: 24, weight: .bold)
        badgeGlyph.textColor = Palette.accent
        badgeGlyph.alignment = .center
        badgeGlyph.translatesAutoresizingMaskIntoConstraints = false
        badge.addSubview(badgeGlyph)

        let titleLabel = NSTextField(labelWithString: AppConfig.bundleDisplayName)
        titleLabel.font = NSFont.systemFont(ofSize: 22, weight: .heavy)
        titleLabel.textColor = Palette.text
        titleLabel.translatesAutoresizingMaskIntoConstraints = false

        let subtitleLabel = NSTextField(labelWithString: "Локальный журнал · офлайн")
        subtitleLabel.font = NSFont.systemFont(ofSize: 12.5, weight: .medium)
        subtitleLabel.textColor = Palette.faint
        subtitleLabel.translatesAutoresizingMaskIntoConstraints = false

        spinner = NSProgressIndicator()
        spinner.style = .spinning
        spinner.controlSize = .small
        spinner.translatesAutoresizingMaskIntoConstraints = false
        spinner.startAnimation(nil)

        loadingLabel = NSTextField(labelWithString: "Запуск локального сервера…")
        loadingLabel.font = NSFont.systemFont(ofSize: 12.5, weight: .regular)
        loadingLabel.textColor = Palette.muted
        loadingLabel.translatesAutoresizingMaskIntoConstraints = false

        card.addSubview(badge)
        card.addSubview(titleLabel)
        card.addSubview(subtitleLabel)
        card.addSubview(spinner)
        card.addSubview(loadingLabel)
        loadingOverlay.addSubview(card)

        NSLayoutConstraint.activate([
            card.centerXAnchor.constraint(equalTo: loadingOverlay.centerXAnchor),
            card.centerYAnchor.constraint(equalTo: loadingOverlay.centerYAnchor),
            card.widthAnchor.constraint(equalToConstant: 340),

            badge.topAnchor.constraint(equalTo: card.topAnchor, constant: 28),
            badge.centerXAnchor.constraint(equalTo: card.centerXAnchor),
            badge.widthAnchor.constraint(equalToConstant: 52),
            badge.heightAnchor.constraint(equalToConstant: 52),
            badgeGlyph.centerXAnchor.constraint(equalTo: badge.centerXAnchor),
            badgeGlyph.centerYAnchor.constraint(equalTo: badge.centerYAnchor),

            titleLabel.topAnchor.constraint(equalTo: badge.bottomAnchor, constant: 14),
            titleLabel.centerXAnchor.constraint(equalTo: card.centerXAnchor),

            subtitleLabel.topAnchor.constraint(equalTo: titleLabel.bottomAnchor, constant: 3),
            subtitleLabel.centerXAnchor.constraint(equalTo: card.centerXAnchor),

            spinner.topAnchor.constraint(equalTo: subtitleLabel.bottomAnchor, constant: 24),
            spinner.centerXAnchor.constraint(equalTo: card.centerXAnchor),

            loadingLabel.topAnchor.constraint(equalTo: spinner.bottomAnchor, constant: 9),
            loadingLabel.centerXAnchor.constraint(equalTo: card.centerXAnchor),
            loadingLabel.bottomAnchor.constraint(equalTo: card.bottomAnchor, constant: -26),
        ])

        contentView.addSubview(loadingOverlay)
    }

    // MARK: - NSToolbarDelegate

    private func makeToolbarItem(_ identifier: NSToolbarItem.Identifier,
                                 label: String,
                                 symbol: String,
                                 tooltip: String,
                                 action: Selector) -> NSToolbarItem {
        let item = NSToolbarItem(itemIdentifier: identifier)
        item.label = label
        item.paletteLabel = label
        item.toolTip = tooltip
        item.image = NSImage(systemSymbolName: symbol, accessibilityDescription: label)
        item.isBordered = true
        item.target = self
        item.action = action
        return item
    }

    func toolbarAllowedItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
        [.back, .forward, .reload, .home, .flexibleSpace, .anki, .sleep]
    }

    func toolbarDefaultItemIdentifiers(_ toolbar: NSToolbar) -> [NSToolbarItem.Identifier] {
        [.back, .forward, .reload, .flexibleSpace, .home, .anki, .sleep]
    }

    func toolbar(_ toolbar: NSToolbar,
                 itemForItemIdentifier itemIdentifier: NSToolbarItem.Identifier,
                 willBeInsertedIntoToolbar flag: Bool) -> NSToolbarItem? {
        switch itemIdentifier {
        case .back:
            return makeToolbarItem(.back, label: "Назад", symbol: "chevron.left",
                                   tooltip: "Назад (⌘[)", action: #selector(goBack))
        case .forward:
            return makeToolbarItem(.forward, label: "Вперёд", symbol: "chevron.right",
                                   tooltip: "Вперёд (⌘])", action: #selector(goForward))
        case .reload:
            return makeToolbarItem(.reload, label: "Обновить", symbol: "arrow.clockwise",
                                   tooltip: "Обновить страницу (⌘R)", action: #selector(reloadPage))
        case .home:
            return makeToolbarItem(.home, label: "Сегодня", symbol: "sun.max",
                                   tooltip: "Сегодня (⌘1)", action: #selector(goHome))
        case .anki:
            return makeToolbarItem(.anki, label: "Карточки", symbol: "rectangle.stack",
                                   tooltip: "Карточки Anki (⌘4)", action: #selector(goAnki))
        case .sleep:
            return makeToolbarItem(.sleep, label: "Сон", symbol: "moon.stars",
                                   tooltip: "Режим сна (⌘7)", action: #selector(goSleep))
        default:
            return nil
        }
    }

    func validateToolbarItem(_ item: NSToolbarItem) -> Bool {
        switch item.itemIdentifier {
        case .back: return webView?.canGoBack ?? false
        case .forward: return webView?.canGoForward ?? false
        default: return true
        }
    }

    private func setupMainMenu() {
        let mainMenu = NSMenu()

        // App menu
        let appMenuItem = NSMenuItem()
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "О программе «\(AppConfig.bundleDisplayName)»", action: #selector(showAbout), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Скрыть \(AppConfig.bundleDisplayName)", action: #selector(NSApplication.hide(_:)), keyEquivalent: "h")
        let hideOthers = NSMenuItem(title: "Скрыть остальные", action: #selector(NSApplication.hideOtherApplications(_:)), keyEquivalent: "h")
        hideOthers.keyEquivalentModifierMask = [.command, .option]
        appMenu.addItem(hideOthers)
        appMenu.addItem(withTitle: "Показать все", action: #selector(NSApplication.unhideAllApplications(_:)), keyEquivalent: "")
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "Завершить \(AppConfig.bundleDisplayName)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appMenuItem.submenu = appMenu
        mainMenu.addItem(appMenuItem)

        // Edit menu (enables Cmd+C/V/X/A/Z in inputs & textareas)
        let editMenuItem = NSMenuItem()
        let editMenu = NSMenu(title: "Правка")
        editMenu.addItem(withTitle: "Отменить", action: Selector(("undo:")), keyEquivalent: "z")
        let redo = NSMenuItem(title: "Повторить", action: Selector(("redo:")), keyEquivalent: "Z")
        redo.keyEquivalentModifierMask = [.command, .shift]
        editMenu.addItem(redo)
        editMenu.addItem(.separator())
        editMenu.addItem(withTitle: "Вырезать", action: #selector(NSText.cut(_:)), keyEquivalent: "x")
        editMenu.addItem(withTitle: "Копировать", action: #selector(NSText.copy(_:)), keyEquivalent: "c")
        editMenu.addItem(withTitle: "Вставить", action: #selector(NSText.paste(_:)), keyEquivalent: "v")
        editMenu.addItem(withTitle: "Выбрать всё", action: #selector(NSText.selectAll(_:)), keyEquivalent: "a")
        editMenuItem.submenu = editMenu
        mainMenu.addItem(editMenuItem)

        // Navigation / View menu
        let viewMenuItem = NSMenuItem()
        let viewMenu = NSMenu(title: "Вид")
        viewMenu.addItem(withTitle: "Ритм дня", action: nil, keyEquivalent: "")
        viewMenu.addItem(withTitle: "Сегодня", action: #selector(goHome), keyEquivalent: "1")
        viewMenu.addItem(withTitle: "Привычки", action: #selector(goTracker), keyEquivalent: "2")
        viewMenu.addItem(withTitle: "Календарь", action: #selector(goCalendar), keyEquivalent: "3")
        viewMenu.addItem(withTitle: "Карточки Anki", action: #selector(goAnki), keyEquivalent: "4")
        viewMenu.addItem(withTitle: "Режим сна", action: #selector(goSleep), keyEquivalent: "7")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Рост и защита", action: nil, keyEquivalent: "")
        viewMenu.addItem(withTitle: "Недельный обзор", action: #selector(goWeeklyReview), keyEquivalent: "5")
        viewMenu.addItem(withTitle: "Цели", action: #selector(goGoals), keyEquivalent: "6")
        viewMenu.addItem(withTitle: "Защитный контур", action: #selector(goProtection), keyEquivalent: "")
        viewMenu.addItem(withTitle: "Протокол пропуска", action: #selector(goSkipProtocol), keyEquivalent: "")
        viewMenu.addItem(withTitle: "Маркеры восстановления", action: #selector(goMarkers), keyEquivalent: "")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Назад", action: #selector(goBack), keyEquivalent: "[")
        viewMenu.addItem(withTitle: "Вперёд", action: #selector(goForward), keyEquivalent: "]")
        viewMenu.addItem(withTitle: "Обновить страницу", action: #selector(reloadPage), keyEquivalent: "r")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Увеличить масштаб", action: #selector(zoomIn), keyEquivalent: "+")
        viewMenu.addItem(withTitle: "Уменьшить масштаб", action: #selector(zoomOut), keyEquivalent: "-")
        viewMenu.addItem(withTitle: "Обычный масштаб", action: #selector(zoomReset), keyEquivalent: "0")
        viewMenu.addItem(.separator())
        viewMenu.addItem(withTitle: "Открыть в браузере", action: #selector(openInBrowser), keyEquivalent: "o")
        let fullScreen = NSMenuItem(title: "Полноэкранный режим", action: #selector(NSWindow.toggleFullScreen(_:)), keyEquivalent: "f")
        fullScreen.keyEquivalentModifierMask = [.command, .control]
        viewMenu.addItem(fullScreen)
        viewMenuItem.submenu = viewMenu
        mainMenu.addItem(viewMenuItem)

        // Window menu
        let windowMenuItem = NSMenuItem()
        let windowMenu = NSMenu(title: "Окно")
        windowMenu.addItem(withTitle: "Свернуть", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "Изменить масштаб окна", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windowMenu.addItem(withTitle: "Закрыть окно", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        windowMenuItem.submenu = windowMenu
        mainMenu.addItem(windowMenuItem)

        NSApp.mainMenu = mainMenu
        NSApp.windowsMenu = windowMenu
    }

    // MARK: - Backend Launch

    private func startBackendAndLoad() {
        backend.startOrAttach { [weak self] result in
            guard let self = self else { return }
            switch result {
            case .success(let endpoint):
                self.baseURL = endpoint.baseURL
                let request = URLRequest(url: endpoint.baseURL, cachePolicy: .reloadIgnoringLocalCacheData)
                self.webView.load(request)
            case .failure(let error):
                self.spinner.stopAnimation(nil)
                self.loadingLabel.stringValue = "Не удалось запустить журнал"
                let alert = NSAlert()
                alert.alertStyle = .critical
                alert.messageText = error.localizedDescription
                alert.informativeText = (error as NSError).localizedRecoverySuggestion ?? ""
                alert.addButton(withTitle: "Закрыть")
                alert.beginSheetModal(for: self.window) { _ in
                    NSApp.terminate(nil)
                }
            }
        }
    }

    private func hideLoadingOverlay() {
        guard !loadingOverlay.isHidden else { return }
        spinner.stopAnimation(nil)
        loadingOverlay.isHidden = true
    }

    // MARK: - Menu Actions

    @objc private func showAbout() {
        let alert = NSAlert()
        alert.messageText = AppConfig.bundleDisplayName
        let portInfo = backend.endpoint.map { ep -> String in
            let mode = ep.ownsProcess ? "встроенный локальный сервер" : "подключено к уже запущенному серверу"
            return "Адрес: http://127.0.0.1:\(ep.port) (\(mode))"
        } ?? "Локальный журнал"
        alert.informativeText = "Десктопное приложение для локального журнала.\n\(portInfo)"
        alert.addButton(withTitle: "ОК")
        alert.beginSheetModal(for: window, completionHandler: nil)
    }

    @objc private func goHome() {
        navigate(to: "/")
    }

    @objc private func goTracker() {
        navigate(to: "/tracker")
    }

    @objc private func goCalendar() {
        navigate(to: "/calendar")
    }

    @objc private func goAnki() {
        navigate(to: "/anki")
    }

    @objc private func goWeeklyReview() {
        navigate(to: "/weekly-review")
    }

    @objc private func goGoals() {
        navigate(to: "/goals")
    }

    @objc private func goSleep() {
        navigate(to: "/sleep")
    }

    @objc private func goProtection() {
        navigate(to: "/protection")
    }

    @objc private func goSkipProtocol() {
        navigate(to: "/skip-protocol")
    }

    @objc private func goMarkers() {
        navigate(to: "/markers")
    }

    private func navigate(to path: String) {
        guard let base = baseURL,
              let target = URL(string: path, relativeTo: base)?.absoluteURL else { return }
        webView.load(URLRequest(url: target))
    }

    @objc private func goBack() {
        if webView.canGoBack { webView.goBack() }
    }

    @objc private func goForward() {
        if webView.canGoForward { webView.goForward() }
    }

    @objc private func reloadPage() {
        if webView.url != nil {
            webView.reload()
        } else if let url = baseURL {
            webView.load(URLRequest(url: url))
        }
    }

    @objc private func zoomIn() {
        setZoom(min(ZoomLimits.max, webView.pageZoom + ZoomLimits.step))
    }

    @objc private func zoomOut() {
        setZoom(max(ZoomLimits.min, webView.pageZoom - ZoomLimits.step))
    }

    @objc private func zoomReset() {
        setZoom(1.0)
    }

    private func setZoom(_ value: CGFloat) {
        let rounded = (value * 100).rounded() / 100
        webView.pageZoom = rounded
        UserDefaults.standard.set(Double(rounded), forKey: AppConfig.zoomDefaultsKey)
    }

    @objc private func openInBrowser() {
        if let url = webView.url ?? baseURL {
            NSWorkspace.shared.open(url)
        }
    }

    // MARK: - WKNavigationDelegate

    private func isLocalAppURL(_ url: URL) -> Bool {
        guard let host = url.host?.lowercased(),
              (host == "127.0.0.1" || host == "localhost"),
              let scheme = url.scheme?.lowercased(),
              scheme == "http" else {
            return false
        }
        if let expectedPort = backend.endpoint?.port {
            return (url.port ?? 80) == expectedPort
        }
        return true
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationAction: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        guard let url = navigationAction.request.url else {
            decisionHandler(.allow)
            return
        }

        if let scheme = url.scheme?.lowercased(), scheme == "http" || scheme == "https" {
            if !isLocalAppURL(url) {
                NSWorkspace.shared.open(url)
                decisionHandler(.cancel)
                return
            }
            // Links to /export.xlsx or /template.xlsx trigger attachment downloads via response policy below.
            if navigationAction.targetFrame == nil {
                webView.load(navigationAction.request)
                decisionHandler(.cancel)
                return
            }
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, decidePolicyFor navigationResponse: WKNavigationResponse, decisionHandler: @escaping (WKNavigationResponsePolicy) -> Void) {
        if let http = navigationResponse.response as? HTTPURLResponse {
            let disposition = (http.allHeaderFields["Content-Disposition"] as? String)
                ?? (http.allHeaderFields["content-disposition"] as? String)
                ?? ""
            if disposition.lowercased().contains("attachment") || !navigationResponse.canShowMIMEType {
                decisionHandler(.download)
                return
            }
        } else if !navigationResponse.canShowMIMEType {
            decisionHandler(.download)
            return
        }
        decisionHandler(.allow)
    }

    func webView(_ webView: WKWebView, navigationResponse: WKNavigationResponse, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, navigationAction: WKNavigationAction, didBecome download: WKDownload) {
        download.delegate = self
    }

    func webView(_ webView: WKWebView, didFinish navigation: WKNavigation!) {
        hideLoadingOverlay()
        if let title = webView.title, !title.isEmpty {
            window.title = title
        } else {
            window.title = AppConfig.bundleDisplayName
        }
    }

    func webView(_ webView: WKWebView, didFailProvisionalNavigation navigation: WKNavigation!, withError error: Error) {
        let nsError = error as NSError
        // Ignore cancelled navigations (e.g. converted to download or external link).
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        if nsError.domain == "WebKitErrorDomain" && (nsError.code == 102 || nsError.code == 204) { return }

        hideLoadingOverlay()
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Не удалось загрузить страницу"
        alert.informativeText = error.localizedDescription
        alert.addButton(withTitle: "Повторить")
        alert.addButton(withTitle: "Закрыть")
        alert.beginSheetModal(for: window) { response in
            if response == .alertFirstButtonReturn {
                self.reloadPage()
            }
        }
    }

    // MARK: - WKUIDelegate (alert / confirm / file upload / target=_blank)

    func webView(_ webView: WKWebView, createWebViewWith configuration: WKWebViewConfiguration, for navigationAction: WKNavigationAction, windowFeatures: WKWindowFeatures) -> WKWebView? {
        if let url = navigationAction.request.url {
            if isLocalAppURL(url) {
                webView.load(navigationAction.request)
            } else {
                NSWorkspace.shared.open(url)
            }
        }
        return nil
    }

    func webView(_ webView: WKWebView, runJavaScriptAlertPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping () -> Void) {
        let alert = NSAlert()
        alert.messageText = AppConfig.bundleDisplayName
        alert.informativeText = message
        alert.addButton(withTitle: "ОК")
        alert.beginSheetModal(for: window) { _ in
            completionHandler()
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptConfirmPanelWithMessage message: String, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (Bool) -> Void) {
        let alert = NSAlert()
        alert.messageText = message
        alert.addButton(withTitle: "Подтвердить")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn)
        }
    }

    func webView(_ webView: WKWebView, runJavaScriptTextInputPanelWithPrompt prompt: String, defaultText: String?, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping (String?) -> Void) {
        let alert = NSAlert()
        alert.messageText = prompt
        let input = NSTextField(frame: NSRect(x: 0, y: 0, width: 280, height: 24))
        input.stringValue = defaultText ?? ""
        alert.accessoryView = input
        alert.addButton(withTitle: "ОК")
        alert.addButton(withTitle: "Отмена")
        alert.beginSheetModal(for: window) { response in
            completionHandler(response == .alertFirstButtonReturn ? input.stringValue : nil)
        }
    }

    func webView(_ webView: WKWebView, runOpenPanelWith parameters: WKOpenPanelParameters, initiatedByFrame frame: WKFrameInfo, completionHandler: @escaping ([URL]?) -> Void) {
        let panel = NSOpenPanel()
        panel.canChooseFiles = true
        panel.canChooseDirectories = parameters.allowsDirectories
        panel.allowsMultipleSelection = parameters.allowsMultipleSelection
        panel.beginSheetModal(for: window) { response in
            completionHandler(response == .OK ? panel.urls : nil)
        }
    }

    // MARK: - WKDownloadDelegate (.xlsx exports & templates)

    func download(_ download: WKDownload, decideDestinationUsing response: URLResponse, suggestedFilename: String, completionHandler: @escaping (URL?) -> Void) {
        let panel = NSSavePanel()
        panel.nameFieldStringValue = suggestedFilename.isEmpty ? "export.xlsx" : suggestedFilename
        panel.canCreateDirectories = true
        if let downloadsDir = FileManager.default.urls(for: .downloadsDirectory, in: .userDomainMask).first {
            panel.directoryURL = downloadsDir
        }
        panel.beginSheetModal(for: window) { [weak self] result in
            guard result == .OK, let destURL = panel.url else {
                completionHandler(nil)
                return
            }
            // WKDownload refuses to overwrite an existing file; remove it first if user confirmed replacement.
            try? FileManager.default.removeItem(at: destURL)
            self?.activeDownloads[ObjectIdentifier(download)] = destURL
            completionHandler(destURL)
        }
    }

    func downloadDidFinish(_ download: WKDownload) {
        if let destURL = activeDownloads.removeValue(forKey: ObjectIdentifier(download)) {
            NSWorkspace.shared.activateFileViewerSelecting([destURL])
        }
    }

    func download(_ download: WKDownload, didFailWithError error: Error, resumeData: Data?) {
        activeDownloads.removeValue(forKey: ObjectIdentifier(download))
        let nsError = error as NSError
        if nsError.domain == NSURLErrorDomain && nsError.code == NSURLErrorCancelled { return }
        let alert = NSAlert()
        alert.alertStyle = .warning
        alert.messageText = "Не удалось сохранить файл"
        alert.informativeText = error.localizedDescription
        alert.addButton(withTitle: "ОК")
        alert.beginSheetModal(for: window, completionHandler: nil)
    }
}

// MARK: - Entry Point

private let app = NSApplication.shared
app.setActivationPolicy(.regular)
private let delegate = AppDelegate()
app.delegate = delegate
app.run()
