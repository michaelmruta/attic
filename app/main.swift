// The Attic window: starts the local engine and shows its page. All file work happens in engine/.
import Cocoa
import UserNotifications
import WebKit

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKDownloadDelegate, WKUIDelegate, WKScriptMessageHandler, UNUserNotificationCenterDelegate {
    // The page says which appearance was chosen, so the title bar matches it.
    func userContentController(_ c: WKUserContentController, didReceive message: WKScriptMessage) {
        let names: [String: NSAppearance.Name] = ["light": .aqua, "dark": .darkAqua]
        window.appearance = names[message.body as? String ?? ""].flatMap { NSAppearance(named: $0) }
    }

    var window: NSWindow!
    var web: WKWebView!
    let engine = Process()
    let input = Pipe()      // closing this tells the engine to finish up and quit
    var origin = ""
    var cookie = ""
    var stay = true          // keep running in the menu bar when the window is closed
    var told = ""            // the drive a notification was already shown for
    var status: NSStatusItem!
    let info = NSMenuItem(title: "Starting", action: nil, keyEquivalent: "")
    let session: URLSession = { let c = URLSessionConfiguration.ephemeral; c.httpShouldSetCookies = false; c.timeoutIntervalForRequest = 20; return URLSession(configuration: c) }()

    func applicationDidFinishLaunching(_ n: Notification) {
        web = WKWebView(frame: .zero)
        web.configuration.userContentController.add(self, name: "theme")
        web.navigationDelegate = self
        web.uiDelegate = self
        window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 1240, height: 820),
                          styleMask: [.titled, .closable, .miniaturizable, .resizable], backing: .buffered, defer: false)
        window.title = "Attic"
        window.contentView = web
        window.minSize = NSSize(width: 860, height: 560)
        window.center()
        window.setFrameAutosaveName("main")
        window.isReleasedWhenClosed = false
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
        makeStatus()
        start()
    }

    // ---- the menu bar icon: room left, what is running, and a way back in
    func makeStatus() {
        status = NSStatusBar.system.statusItem(withLength: NSStatusItem.variableLength)
        status.button?.image = NSImage(systemSymbolName: "archivebox", accessibilityDescription: "Attic")
        status.button?.imagePosition = .imageLeading
        let m = NSMenu()
        m.addItem(info)
        m.addItem(.separator())
        for (t, a) in [("Open Attic", #selector(showWindow)), ("Clean Up…", #selector(openClean)), ("Find…", #selector(openFind))] { m.addItem(withTitle: t, action: a, keyEquivalent: "").target = self }
        m.addItem(.separator())
        m.addItem(withTitle: "Quit Attic", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        status.menu = m
    }

    func refreshStatus() {
        guard let url = URL(string: origin + "api/brief") else { return }
        var r = URLRequest(url: url)
        r.setValue(cookie, forHTTPHeaderField: "Cookie")
        session.dataTask(with: r) { data, _, _ in
            let d = data.flatMap { try? JSONSerialization.jsonObject(with: $0) as? [String: Any] }
            DispatchQueue.main.async {
                if let d = d { self.show(d) }
                DispatchQueue.main.asyncAfter(deadline: .now() + (d?["job"] is String ? 2 : 10)) { self.refreshStatus() }
            }
        }.resume()
    }

    func show(_ d: [String: Any]) {
        let job = d["job"] as? String, free = d["free"] as? String ?? "", ready = d["ready"] as? Int ?? 0, drive = d["drive"] as? String ?? ""
        stay = d["stay"] as? Bool ?? true
        status.button?.title = job.map { " " + ($0.components(separatedBy: " ").last ?? "") } ?? ""
        info.title = job ?? (ready > 0 ? "\(ready) waiting for \(drive), now connected" : "\(free) free")
        if ready == 0 { told = "" } else if told != drive {
            told = drive
            if !NSApp.isActive { notify("\(drive) is connected", ready == 1 ? "1 item is waiting to move there." : "\(ready) items are waiting to move there.") }
        }
    }

    func notify(_ title: String, _ text: String) {
        let center = UNUserNotificationCenter.current()
        center.delegate = self
        center.requestAuthorization(options: [.alert]) { ok, _ in
            guard ok else { return }
            let c = UNMutableNotificationContent()
            c.title = title
            c.body = text
            center.add(UNNotificationRequest(identifier: "drive", content: c, trigger: nil))
        }
    }
    func userNotificationCenter(_ c: UNUserNotificationCenter, didReceive r: UNNotificationResponse, withCompletionHandler done: @escaping () -> Void) {
        DispatchQueue.main.async { self.showWindow() }
        done()
    }

    @objc func showWindow() {
        window.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }
    @objc func openClean() { showWindow(); web.evaluateJavaScript("document.querySelector('dialog[open]') || go('clean'); 0") }
    @objc func openFind() { showWindow(); web.evaluateJavaScript("openFind(); 0") }
    func applicationShouldHandleReopen(_ s: NSApplication, hasVisibleWindows: Bool) -> Bool { showWindow(); return true }

    func start() {
        let pythons = ["/usr/bin/python3", "/opt/homebrew/bin/python3", "/usr/local/bin/python3"]
        let hasTools = FileManager.default.fileExists(atPath: "/Library/Developer/CommandLineTools/usr/bin/python3")
            || FileManager.default.fileExists(atPath: "/Applications/Xcode.app/Contents/Developer/usr/bin/python3")
        guard let python = pythons.first(where: { FileManager.default.isExecutableFile(atPath: $0) && ($0 != "/usr/bin/python3" || hasTools) }) else {
            return fail("Attic needs Python 3", "Open Terminal, run  xcode-select --install  and then open Attic again.")
        }
        let out = Pipe()
        engine.executableURL = URL(fileURLWithPath: python)
        engine.arguments = [Bundle.main.resourcePath! + "/engine/server.py", "--with-parent"]
        engine.environment = ProcessInfo.processInfo.environment.merging(["PYTHONDONTWRITEBYTECODE": "1"]) { $1 }
        engine.standardOutput = out
        engine.standardInput = input
        engine.terminationHandler = { _ in DispatchQueue.main.async { self.fail("Attic's engine stopped", "Quit Attic and open it again. Your files are safe: originals only move after their copy is checked.") } }
        do { try engine.run() } catch { return fail("Attic could not start", error.localizedDescription) }
        var buffer = Data()
        out.fileHandleForReading.readabilityHandler = { h in
            buffer.append(h.availableData)
            guard let end = buffer.firstIndex(of: 10) else { return }
            h.readabilityHandler = nil
            guard let info = try? JSONSerialization.jsonObject(with: buffer[..<end]) as? [String: String], let url = URL(string: info["url"] ?? "") else { return }
            DispatchQueue.main.async {
                self.origin = "http://127.0.0.1:\(url.port ?? 0)/"
                self.cookie = "attic=" + (URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.first { $0.name == "t" }?.value ?? "")
                self.web.load(URLRequest(url: url))
                self.refreshStatus()
            }
        }
    }

    @objc func openSettings(_ s: Any?) { web.evaluateJavaScript("document.getElementById('prefs').open || document.getElementById('open-settings').click()") }

    func fail(_ title: String, _ text: String) {
        let a = NSAlert()
        a.messageText = title
        a.informativeText = text
        a.runModal()
        NSApp.terminate(nil)
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { !stay }

    func applicationWillTerminate(_ n: Notification) {
        engine.terminationHandler = nil
        try? input.fileHandleForWriting.close()
        if engine.isRunning { engine.waitUntilExit() }
    }

    // Only the engine's own pages may load in this window.
    func webView(_ w: WKWebView, decidePolicyFor a: WKNavigationAction, decisionHandler: @escaping (WKNavigationActionPolicy) -> Void) {
        let ok = a.request.url?.absoluteString.hasPrefix(origin) == true
        decisionHandler(!ok ? .cancel : a.shouldPerformDownload ? .download : .allow)
    }
    func webView(_ w: WKWebView, navigationAction a: WKNavigationAction, didBecome d: WKDownload) { d.delegate = self }
    func download(_ d: WKDownload, decideDestinationUsing r: URLResponse, suggestedFilename name: String, completionHandler: @escaping (URL?) -> Void) {
        let p = NSSavePanel()
        p.nameFieldStringValue = name
        completionHandler(p.runModal() == .OK ? { if let u = p.url { try? FileManager.default.removeItem(at: u) }; return p.url }() : nil)
    }
}

let app = NSApplication.shared
app.setActivationPolicy(.regular)
let menu = NSMenu()
func add(_ title: String, _ entries: [(String, String, String)]) {
    let item = NSMenuItem(), sub = NSMenu(title: title)
    for (t, action, key) in entries { sub.addItem(withTitle: t, action: Selector((action)), keyEquivalent: key) }
    item.submenu = sub
    menu.addItem(item)
}
add("Attic", [("Settings…", "openSettings:", ","), ("Hide Attic", "hide:", "h"), ("Quit Attic", "terminate:", "q")])
add("Go", [("Find…", "openFind", "k"), ("Clean Up", "openClean", "")])
add("Edit", [("Undo", "undo:", "z"), ("Redo", "redo:", "Z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")])
add("Window", [("Minimize", "performMiniaturize:", "m"), ("Close", "performClose:", "w")])
app.mainMenu = menu
let delegate = App()
app.delegate = delegate
app.run()
