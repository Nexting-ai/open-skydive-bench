import AppKit

/// Optional manual target. No files, network, microphone, screen capture or automation.
@main @MainActor final class TryVoice: NSObject, NSApplicationDelegate {
    private let window = NSWindow(contentRect: NSRect(x: 0, y: 0, width: 480, height: 360),
        styleMask: [.titled, .closable, .miniaturizable], backing: .buffered, defer: false)
    private var options: [NSButton] = []
    private let feedback = NSTextField(labelWithString: "还没有勾选任何项目")

    static func main() {
        let app = NSApplication.shared
        let owner = TryVoice()
        app.delegate = owner
        app.setActivationPolicy(.regular)
        withExtendedLifetime(owner) { app.run() }
    }

    func applicationDidFinishLaunching(_ notification: Notification) {
        window.title = "OpenSkydive · 语音练习"
        window.isReleasedWhenClosed = false
        let title = NSTextField(labelWithString: "选择订阅内容")
        title.font = .systemFont(ofSize: 22, weight: .semibold)
        title.frame = NSRect(x: 28, y: 297, width: 414, height: 34)
        let tip = NSTextField(labelWithString: "仅供练习，勾选不会创建订阅。关闭窗口即可清空。")
        tip.textColor = .secondaryLabelColor
        tip.frame = NSRect(x: 28, y: 266, width: 425, height: 24)
        window.contentView?.addSubview(title)
        window.contentView?.addSubview(tip)
        for (i, name) in ["每日新闻", "天气预报", "体育新闻", "电影推荐", "日报", "月报"].enumerated() {
            let item = NSButton(checkboxWithTitle: name, target: self, action: #selector(update))
            item.controlSize = .large
            item.font = .systemFont(ofSize: 16, weight: .medium)
            item.setAccessibilityLabel(name)
            item.sizeToFit()
            item.setFrameOrigin(NSPoint(x: 28 + (i%2)*206, y: 216 - (i/2)*48))
            options.append(item)
            window.contentView?.addSubview(item)
        }
        feedback.font = .systemFont(ofSize: 14)
        feedback.frame = NSRect(x: 28, y: 65, width: 428, height: 30)
        window.contentView?.addSubview(feedback)
        let reset = NSButton(title: "清空", target: self, action: #selector(clear))
        reset.frame = NSRect(x: 364, y: 16, width: 88, height: 32)
        window.contentView?.addSubview(reset)
        window.center()
        window.makeKeyAndOrderFront(nil)
        NSApp.activate()
    }

    @objc private func update() {
        let names = options.filter { $0.state == .on }.map(\.title)
        feedback.stringValue = names.isEmpty ? "还没有勾选任何项目" : "已选 " + names.joined(separator: "、")
    }

    @objc private func clear() {
        options.forEach { $0.state = .off }
        update()
    }

    func applicationShouldTerminateAfterLastWindowClosed(_ sender: NSApplication) -> Bool { true }
}
