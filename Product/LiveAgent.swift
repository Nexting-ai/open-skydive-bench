import AppKit
import AVFoundation
import AssistantCore

/// Real client and model, synthetic voice, virtual MCP device. Never install
/// a screen driver, grant input or route a command to the frontmost app.
@available(macOS 26, *)
@MainActor enum LiveAgent {
    static func run(_ args: [String], local: Bool) async throws {
        guard args.count == 6,
              let agent = InstalledAgent.known.first(where: { $0.executable == args[0] }),
              ["codex","claude","gemini","opencode","cursor-agent"].contains(agent.executable),
              let server = Bundle.main.executableURL?.deletingLastPathComponent().appendingPathComponent("virtual-board"),
              FileManager.default.isExecutableFile(atPath: server.path) else { throw AssistantError("Invalid fixture") }
        let folder = URL(fileURLWithPath: args[2])
        let bridge = folder.appendingPathComponent("virtual-board")
        guard try Data(contentsOf: bridge) == Data(contentsOf: server) else { throw AssistantError("Board mismatch") }
        let log = folder.appendingPathComponent("actions")
        guard !FileManager.default.fileExists(atPath: log.path) else { throw AssistantError("Reused output") }
        let files = try args.suffix(3).map { try AVAudioFile(forReading: URL(fileURLWithPath: $0)) }
        let bar = BarController(desktop: MacDesktop())
        var row: LocalSession?
        if let engine = LocalSession.Engine(executable: agent.executable) {
            guard let id = UUID(uuidString: args[1]),
                  let selected = try SessionCatalog.local.recent(engine, matching: id).first,
                  selected.project == folder.deletingLastPathComponent().path else {
                throw AssistantError("Only a dedicated benchmark session in this project can be resumed")
            }
            row = selected
        }
        let route = VoiceRoute.managed(agent, session: row)
        bar.choosingAgent = true
        bar.selectVoice(route)
        guard bar.voiceRoute == route else { throw AssistantError("Selection mismatch") }
        let talk = bar.talk
        var error = ""
        talk.onFailure = { error = $0 }
        func mark(_ name: String) {
            print(name, CACurrentMediaTime())
            fflush(nil)
        }
        mark("connect")
        talk.connect(route, directory: bar.settings.directory, bridge: bridge.path)
        defer { talk.stop() }
        let limit = ContinuousClock.now + .seconds(40)
        while talk.active && !talk.ready && ContinuousClock.now < limit { try await Task.sleep(for: .milliseconds(10)) }
        guard talk.ready, talk.selectedSession == row, !talk.desktopAllowed else {
            throw AssistantError("Connection failed " + error)
        }
        mark("ready")
        let owner = talk.owner
        if local {
            guard let row else { throw AssistantError("A resumed session is required") }
            try await SessionReplay().runLocal(row, files: files)
            guard talk.ready, talk.active, talk.submitted == 0, talk.owner == owner, !talk.desktopAllowed,
                  !FileManager.default.fileExists(atPath: log.path) else { throw AssistantError("Unexpected agent activity") }
            mark("done")
            return
        }
        var start = CACurrentMediaTime(), count = 0
        var interrupted = false, acknowledged = false
        func checkInterrupt() {
            if !interrupted && talk.interrupts > 0 { mark("cancel"); interrupted = true }
            if interrupted && !acknowledged && !talk.interrupting && talk.active {
                mark("ack"); acknowledged = true
            }
        }
        try await Dictation.replay(files: files, language:"zh-CN", advance: { index in
            guard talk.active, owner == talk.owner, !talk.desktopAllowed else { throw AssistantError("Stopped " + error) }
            if index == 0 { start = CACurrentMediaTime(); mark("start"); return true }
            checkInterrupt()
            let calls = (try? String(contentsOf: log, encoding: .utf8)) ?? ""
            if index == 1, calls.contains("blue ") {
                mark(talk.inFlight ? "activeAtRevision" : "idleAtRevision")
                start = CACurrentMediaTime()
                mark("revision")
                return true
            }
            if index == 2, calls.contains("red "), !talk.inFlight, count == 2 { return true }
            if CACurrentMediaTime() - start > 55 || (count >= index && !talk.inFlight && !talk.interrupting && talk.completed >= index) {
                throw AssistantError("Missing target or deadline exceeded")
            }
            return false
        }, onActivity: {
            mark("activity")
            talk.voiceActivity()
            checkInterrupt()
        }, onSpeechBegan: {
            mark("partial")
            talk.speechBegan()
            checkInterrupt()
        }, onChange: { text in
            talk.change(text)
            checkInterrupt()
        }, onStable: { text in
            count += 1
            mark("stable")
            checkInterrupt()
            // This prefix exercises the model route even when a resumed
            // session would normally resolve the exact command on-device.
            let scope = count == 1 ? "新测试板，旧画面已失效。先调用 opensky_start，模式 control。" : "立即改口，停止之前的任务。"
            talk.stable(scope + "仅用 opensky 工具操作虚拟测试板。按最新画面用归一化坐标调用 opensky_act，连续点击最多五次，单击只点一次。指令：" + text)
        }, onStop: { talk.stop() })
        checkInterrupt()
        guard talk.active, count == 2, talk.submitted == 2, !talk.desktopAllowed,
              !NSApp.windows.contains(where: { $0.isVisible }) else { throw AssistantError("Incomplete test") }
        mark("done")
    }
}
