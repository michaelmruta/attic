// The Attic window: starts the local engine and shows its page. All file work happens in engine/.
import Cocoa
import WebKit

final class App: NSObject, NSApplicationDelegate, WKNavigationDelegate, WKDownloadDelegate, WKUIDelegate, WKScriptMessageHandler {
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
        start()
    }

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
                self.web.load(URLRequest(url: url))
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

    func applicationShouldTerminateAfterLastWindowClosed(_ s: NSApplication) -> Bool { true }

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
add("Edit", [("Undo", "undo:", "z"), ("Cut", "cut:", "x"), ("Copy", "copy:", "c"), ("Paste", "paste:", "v"), ("Select All", "selectAll:", "a")])
add("Window", [("Minimize", "performMiniaturize:", "m"), ("Close", "performClose:", "w")])
app.mainMenu = menu
let delegate = App()
app.delegate = delegate
app.run()
