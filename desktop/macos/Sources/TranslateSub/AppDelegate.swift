import AppKit
import SwiftUI
import DesktopCore

@MainActor
final class AppDelegate: NSObject, NSApplicationDelegate {
    private var window: NSWindow!
    private var statusItem: NSStatusItem!
    private let appName = AppIdentity.displayName(info: Bundle.main.infoDictionary ?? [:])
    private let runtime = DesktopRuntime()
    private let exporter = ExportController()
    private let store = StudioStore()
    private var quitPending = false
    private var terminating = false

    func applicationDidFinishLaunching(_ notification: Notification) {
        installMenus()
        window = NSWindow(
            contentRect: NSRect(x: 0, y: 0, width: 1130, height: 750),
            styleMask: [.titled, .closable, .miniaturizable, .resizable],
            backing: .buffered, defer: false
        )
        window.title = appName
        window.appearance = NSAppearance(named: .darkAqua)
        window.titleVisibility = .hidden
        window.titlebarAppearsTransparent = true
        window.toolbarStyle = .unified
        window.backgroundColor = NSColor(red: 17 / 255.0, green: 17 / 255.0, blue: 20 / 255.0, alpha: 1)
        window.minSize = NSSize(width: 920, height: 620)
        window.isReleasedWhenClosed = false
        let hosting = NSHostingController(rootView: StudioView(store: store))
        hosting.sceneBridgingOptions = [.toolbars]
        window.contentViewController = hosting
        window.setContentSize(NSSize(width: 1130, height: 750))
        window.center()
        store.onExport = { [weak self] id, kind, options in
            guard let self, let client = self.store.client, !self.terminating else { return }
            self.exporter.export(taskID: id, kind: kind, subtitle: options,
                                 client: client, window: self.window)
        }
        runtime.onReady = { [weak self] client, _ in
            guard let self, !self.terminating else { return }
            self.store.connect(client)
        }
        runtime.onError = { [weak self] error in
            self?.store.fail(error.localizedDescription)
        }
        reopen()
        do {
            try runtime.start()
        } catch {
            store.fail(error.localizedDescription)
        }
    }

    private func installMenus() {
        let main = NSMenu()
        let appItem = NSMenuItem()
        main.addItem(appItem)
        let appMenu = NSMenu()
        appMenu.addItem(withTitle: "显示 \(appName)", action: #selector(reopen), keyEquivalent: "0").target = self
        appMenu.addItem(.separator())
        appMenu.addItem(withTitle: "退出 \(appName)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "q")
        appItem.submenu = appMenu

        let fileItem = NSMenuItem(title: "文件", action: nil, keyEquivalent: "")
        let file = NSMenu(title: "文件")
        file.addItem(withTitle: "新建任务", action: #selector(newTask), keyEquivalent: "n").target = self
        file.addItem(withTitle: "导入文件…", action: #selector(openFile), keyEquivalent: "o").target = self
        file.addItem(.separator())
        file.addItem(withTitle: "关闭窗口", action: #selector(NSWindow.performClose(_:)), keyEquivalent: "w")
        fileItem.submenu = file
        main.addItem(fileItem)

        let editItem = NSMenuItem(title: "编辑", action: nil, keyEquivalent: "")
        let edit = NSMenu(title: "编辑")
        for (title, selector, key) in [("撤销", "undo:", "z"), ("剪切", "cut:", "x"),
                                      ("复制", "copy:", "c"), ("粘贴", "paste:", "v"), ("全选", "selectAll:", "a")] {
            edit.addItem(withTitle: title, action: Selector(selector), keyEquivalent: key)
        }
        editItem.submenu = edit
        main.addItem(editItem)

        let settingsItem = NSMenuItem(title: "本地模型与更新", action: #selector(showModels), keyEquivalent: ",")
        settingsItem.target = self
        appMenu.insertItem(settingsItem, at: 1)

        let windowItem = NSMenuItem(title: "窗口", action: nil, keyEquivalent: "")
        let windowMenu = NSMenu(title: "窗口")
        windowMenu.addItem(withTitle: "最小化", action: #selector(NSWindow.performMiniaturize(_:)), keyEquivalent: "m")
        windowMenu.addItem(withTitle: "缩放", action: #selector(NSWindow.performZoom(_:)), keyEquivalent: "")
        windowItem.submenu = windowMenu
        main.addItem(windowItem)
        NSApp.mainMenu = main
        NSApp.windowsMenu = windowMenu

        statusItem = NSStatusBar.system.statusItem(withLength: NSStatusItem.squareLength)
        statusItem.button?.image = NSImage(systemSymbolName: "captions.bubble", accessibilityDescription: appName)
        statusItem.button?.toolTip = appName
        let statusMenu = NSMenu()
        statusMenu.addItem(withTitle: "打开 \(appName)", action: #selector(reopen), keyEquivalent: "").target = self
        statusMenu.addItem(withTitle: "新建任务", action: #selector(newTask), keyEquivalent: "").target = self
        statusMenu.addItem(.separator())
        statusMenu.addItem(withTitle: "退出 \(appName)", action: #selector(NSApplication.terminate(_:)), keyEquivalent: "")
        statusItem.menu = statusMenu
    }

    @objc private func reopen() {
        window?.makeKeyAndOrderFront(nil)
        NSApp.activate(ignoringOtherApps: true)
    }

    @objc private func newTask() {
        reopen()
        store.newTask()
    }

    @objc private func openFile() {
        reopen()
        store.openFile()
    }

    @objc private func showModels() {
        reopen()
        store.section = .models
    }

    func applicationShouldHandleReopen(_ sender: NSApplication, hasVisibleWindows flag: Bool) -> Bool {
        reopen()
        return true
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { false }

    func applicationShouldTerminate(_ sender: NSApplication) -> NSApplication.TerminateReply {
        if terminating || quitPending { return .terminateLater }
        quitPending = true
        Task {
            var count: Int?
            if let client = store.client, let body = try? await client.json("api/desktop/tasks/active"),
               let number = body["count"] as? NSNumber,
               CFGetTypeID(number) != CFBooleanGetTypeID(), number.doubleValue >= 0,
               number.doubleValue.rounded() == number.doubleValue, number.doubleValue < Double(Int.max) {
                count = number.intValue
            }
            if (count ?? 1) > 0 && runtime.process.pid > 0 {
                reopen()
                let alert = NSAlert()
                alert.messageText = "退出 \(appName)？"
                alert.informativeText = count.map { "还有 \($0) 个任务正在运行。退出会停止处理，已完成结果和任务记录会保留。" }
                    ?? "暂时无法确认任务状态。退出会停止本地服务及正在进行的处理，任务记录会保留。"
                alert.addButton(withTitle: "继续运行")
                alert.addButton(withTitle: "停止并退出")
                guard alert.runModal() == .alertSecondButtonReturn else {
                    quitPending = false
                    sender.reply(toApplicationShouldTerminate: false)
                    return
                }
            }
            terminating = true
            exporter.cancelExport()
            store.stop()
            runtime.shutdown { sender.reply(toApplicationShouldTerminate: true) }
        }
        return .terminateLater
    }
}
