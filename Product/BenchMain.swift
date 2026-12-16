import AppKit
import AssistantCore
import SwiftUI

/// Compiled only by Support/check-benchmark. No production entry point, no visible panel.
@main @MainActor struct BenchMain {
    struct Client: Decodable {
        let pid: Int32
        let expected, code: String
    }

    static func main() {
        let args = Array(CommandLine.arguments.dropFirst())
        if args == ["--track-icons"] {
            do { try TrackingProbe.run() }
            catch { print("FAIL", error.localizedDescription); exit(1) }
            return
        }
        if args == ["--guide-frames"] {
            while let line = readLine() {
                guard let data = Data(base64Encoded: line), let guided = VisualGuide.render(data) else { exit(1) }
                print(guided.base64EncodedString())
                fflush(nil)
            }
            return
        }
        if args == ["--session-grid-board"] { NextingBoard.run(grid: true); return }
        if args == ["--nexting-board"] { NextingBoard.run(); return }
        let app = NSApplication.shared
        app.setActivationPolicy(.accessory)
        Task {
            do {
                #if WARM_BENCH
                #if VOICE_STRATEGY
                if #available(macOS 26, *), args.count == 2, args.first == "--offline-strategy" {
                    try await OfflineStrategy.run(folder: URL(fileURLWithPath: args[1]))
                    exit(0)
                }
                #endif
                #if VERIFIED_JOBS
                if args == ["--replay-job"] {
                    try await PolicyBoard.replay(warm: true, background: true)
                    exit(0)
                }
                #endif
                #if STREAM_TURNS
                if #available(macOS 26, *), args.first == "--stream-turns" {
                    try await LiveAgent.run(Array(args.dropFirst()), local: false, grid: true, stream: true)
                    exit(0)
                }
                if #available(macOS 26, *), args.count == 2, ["--stream-audio", "--natural-audio"].contains(args[0]) {
                    try await StreamTurns.replay(nil, folder: URL(fileURLWithPath: args[1]),
                                                 natural: args[0] == "--natural-audio")
                    exit(0)
                }
                #endif
                if #available(macOS 26, *), args.first == "--warm-turns" {
                    try await LiveAgent.run(Array(args.dropFirst()), local: false, grid: true, warm: true)
                    exit(0)
                }
                #endif
                if args == ["--replay-warm"] {
                    try await PolicyBoard.replay(warm: true)
                } else if args == ["--replay-policy"] {
                    try await PolicyBoard.replay()
                } else if args == ["--replay-plan"] {
                    try await PlanBoard.replay()
                } else if #available(macOS 26, *), args.first == "--model-grid" {
                    try await LiveAgent.run(Array(args.dropFirst()), local: false, grid: true)
                } else if #available(macOS 26, *), args == ["--simulate-grid"] {
                    try await SessionReplay().runGrid()
                } else if #available(macOS 26, *), ["--real-agent","--connected-local"].contains(args.first ?? "") {
                    try await LiveAgent.run(Array(args.dropFirst()), local: args.first == "--connected-local")
                } else if #available(macOS 26, *), ["--session-replay","--simulate-session"].contains(args.first ?? "") {
                    try await SessionReplay().run(Array(args.dropFirst()), simulated: args.first == "--simulate-session")
                } else if args.count == 3 && args[0] == "--voice" {
                    let replay = NextingLive()
                    defer { replay.stop() }
                    try await replay.start(replayFiles: Array(args.dropFirst()))
                } else if args == ["--bar"] {
                    try checkBar()
                } else { throw AssistantError("Unsupported test mode") }
                exit(0)
            } catch {
                print("FAIL", error.localizedDescription)
                exit(1)
            }
        }
        app.run()
    }

    static func checkBar() throws {
        let clients = try JSONDecoder().decode([Client].self, from: FileHandle.standardInput.readDataToEndOfFile())
        func check(_ key: String, _ ok: Bool) throws {
            guard ok else { throw AssistantError("Failed: " + key) }
            print("PASS", key)
        }
        try check("commands", NextingCommand("连续点击蓝色方块。") == .click(.blue, repeatClicks: true)
            && NextingCommand("点击红色方块") == .click(.red, repeatClicks: false)
            && NextingCommand("停止") == .stop)
        try check("ambiguous-commands", ["不要点击蓝色方块", "点红色", "连续点击蓝色方块然后点击红色方块", "", "点击红色方块不对"]
            .allSatisfy { NextingCommand($0) == nil })
        if let mark = NSImage(contentsOfFile: "Assets/OpenSkydive.png") { mark.setName("Mark") }
        if let logo = NSImage(contentsOfFile: "Assets/Claude.svg") { logo.setName("Claude") }
        let bar = BarController(desktop: MacDesktop())
        let directory = bar.settings.directory
        func render(_ name: String) throws {
            let host = NSHostingView(rootView: BarSurface(bar: bar, configure: {}, dismiss: {}, resize: { _ in }).environment(\.colorScheme, .light).background(Color.white))
            host.layoutSubtreeIfNeeded()
            let size = host.fittingSize
            try check("layout-" + name, size.width == Studio.width && size.height == Studio.height)
            host.frame = CGRect(origin: .zero, size: size)
            host.layoutSubtreeIfNeeded()
            if let folder = ProcessInfo.processInfo.environment["BENCH_OUT"],
               let bitmap = host.bitmapImageRepForCachingDisplay(in:host.bounds) {
                host.cacheDisplay(in: host.bounds, to: bitmap)
                guard let png = bitmap.representation(using:.png, properties:[:]) else { throw AssistantError("render") }
                try png.write(to: URL(fileURLWithPath:folder).appendingPathComponent(name + ".png"))
            }
        }
        try check("idle", bar.settings.brain == .agent && directory.focus == nil && !bar.listening && !bar.settings.live)
        let required: Set<String> = ["Codex","Claude Code","Gemini CLI","Cursor Agent","OpenCode","其他 Agent"]
        try check("agent-picker", required.isSubset(of: Set(directory.targets.map(\.name))))
        try render("idle")
        if let output = ProcessInfo.processInfo.environment["BENCH_OUT"] {
            let root = URL(fileURLWithPath: output)
            let linkID = UUID()
            let row = Data(#"{"engine":"codex","sourceDeviceId":"here","sessionId":"\#(linkID)"}"#.utf8)
            let selection = try NextingSelection(localDeviceID: "here", row: row)
            try check("refuse-other-device", (try? NextingSelection(localDeviceID: "other", row: row)) == nil)
            let dir = root.appendingPathComponent("sessions/2026/12/15")
            try FileManager.default.createDirectory(at: dir, withIntermediateDirectories: true)
            let file = dir.appendingPathComponent("rollout-example-\(linkID).jsonl")
            let meta = #"{"type":"session_meta","payload":{"id":"\#(linkID)","cwd":"\#(root.path)"}}"#
            try Data(meta.utf8).write(to: file)
            let local = SessionCatalog(codex: root, claude: root)
            guard let selected = try local.recent(selection.engine, matching: selection.sessionID).first,
                  let codex = InstalledAgent.known.first(where: { $0.executable == selection.engine.executable })
            else { throw AssistantError("No matching session") }
            bar.settings.voiceRoute = .managed(codex, session: selected)
            try check("session-selected-without-recording", bar.voiceRoute?.label.contains(selected.code) == true
                && !bar.talk.active && !bar.listening && !bar.talk.desktopAllowed)
            try render("selected")
            try FileManager.default.removeItem(at: file)
            try check("no-fallback-after-removal", (try? selected.validate(for: codex.executable, catalog: local)) == nil)
            bar.settings.voiceRoute = nil
        }
        bar.edit("输入 Sky42")
        bar.submit()
        bar.openDraft()
        try check("draft-does-not-open-mic", bar.drafting && !bar.listening && bar.session.conversation == nil)
        bar.stop()
        bar.edit("")
        var peers = [AgentPeer]()
        for (i, c) in clients.enumerated() {
            guard let peer = AgentDirectory.request(c.pid) else { throw AssistantError("No status for test process \(i)") }
            try check("identity-\(i)", peer.name == c.expected && peer.code == c.code)
            try check("unauthorized-\(i)", !peer.busy && !peer.control && !peer.shared)
            peers.append(peer)
        }
        guard peers.count >= 3 else { throw AssistantError("missing test peers") }
        try check("distinct-connections", Set(peers.map(\.connectionKey)).count == peers.count)
        directory.sync(peers)
        for (index, peer) in peers.enumerated() {
            directory.pin(peer)
            directory.sync(Array(peers.reversed()))
            try check("pinned-\(index)", directory.focus?.pid == peer.pid && directory.focus?.code == peer.code)
        }
        let first = peers[0], other = peers[1]
        directory.pin(first)
        try render("connected")
        let pending = AgentPeer(pid: other.pid, id: UUID(), connectionID: other.connectionID,
                                client: other.client, identity: other.identity, phase: "待授权",
                                busy: true, shared: false, control: false, activity: "请求访问", seconds: 0)
        directory.sync([first,pending])
        try check("pending-has-priority", directory.focus?.code == other.code && directory.focus?.control == false)
        try render("pending")
        directory.sync(peers)
        try check("return-to-pinned", directory.focus?.pid == first.pid)
        directory.sync([other])
        try check("drop-disconnected", directory.pinned == nil && directory.focus?.pid == other.pid)
        var legacy = try JSONSerialization.jsonObject(with: JSONEncoder().encode(first)) as! [String:Any]
        legacy.removeValue(forKey:"connectionID")
        let old = try JSONDecoder().decode(AgentPeer.self, from: JSONSerialization.data(withJSONObject: legacy))
        try check("legacy-pid", old.code.contains(String(old.pid)) && !old.code.contains("#"))
        directory.sync([])
        try check("empty-after-eof", directory.focus == nil && directory.busy.isEmpty)
        try check("no-visible-window", !NSApp.windows.contains { $0.isVisible })
        bar.stop()
    }
}
