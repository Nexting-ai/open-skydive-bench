import AppKit
import AVFoundation
import AssistantCore

/// Real client and model, synthetic voice, virtual MCP device. Never install
/// a screen driver, grant input or route a command to the frontmost app.
@available(macOS 26, *)
@MainActor enum LiveAgent {
    static func run(_ args: [String], local: Bool, grid: Bool = false, warm: Bool = false,
                    stream: Bool = false) async throws {
        guard args.count == (grid ? 3 : 6),
              let agent = InstalledAgent.known.first(where: { $0.executable == args[0] }),
              ["codex","claude","gemini","opencode","cursor-agent"].contains(agent.executable),
              let server = Bundle.main.executableURL?.deletingLastPathComponent().appendingPathComponent("virtual-board"),
              FileManager.default.isExecutableFile(atPath: server.path) else { throw AssistantError("Invalid fixture") }
        let folder = URL(fileURLWithPath: args[2])
        let bridge = folder.appendingPathComponent("virtual-board")
        guard try Data(contentsOf: bridge) == Data(contentsOf: server) else { throw AssistantError("Board mismatch") }
        let log = folder.appendingPathComponent("actions")
        guard !FileManager.default.fileExists(atPath: log.path) else { throw AssistantError("Reused output") }
        let files = try args.suffix(grid ? 0 : 3).map { try AVAudioFile(forReading: URL(fileURLWithPath: $0)) }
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
        let quick = ProcessInfo.processInfo.environment["OPENSKY_BENCH_QUICK"] == "1"
        let natural = FileManager.default.fileExists(atPath: folder.appendingPathComponent("natural").path)
        if stream {
            guard grid, !warm, !local, quick, !natural, row != nil, ["codex","claude"].contains(agent.executable),
                  FileManager.default.fileExists(atPath: folder.appendingPathComponent("stream-turns").path)
            else { throw AssistantError("Expected an isolated voice-only fixture") }
        }
        if warm {
            #if !WARM_BINDINGS
            guard !FileManager.default.fileExists(atPath: folder.appendingPathComponent("continuation").path)
            else { throw AssistantError("Product does not provide VoiceBindings") }
            #endif
            guard grid, !local, quick, natural, row != nil, ["codex","claude"].contains(agent.executable),
                  ["warm-turns", "policy"].allSatisfy({ FileManager.default.fileExists(atPath: folder.appendingPathComponent($0).path) }),
                  ProcessInfo.processInfo.environment["OPENSKY_BENCH_FIRST"] == "1" else {
                throw AssistantError("Expected a dedicated warm-turn fixture")
            }
        }
        if natural {
            let schema = try JSONSerialization.data(withJSONObject: AgentServer.managedTools(live: true))
            try schema.write(to: folder.appendingPathComponent("tools.json"), options: .withoutOverwriting)
        }
        talk.connect(route, directory: bar.settings.directory, bridge: bridge.path, quick: quick)
        defer { talk.stop() }
        let limit = ContinuousClock.now + .seconds(40)
        while talk.active && !talk.ready && ContinuousClock.now < limit { try await Task.sleep(for: .milliseconds(10)) }
        guard talk.ready, talk.selectedSession == row, !talk.desktopAllowed else {
            throw AssistantError("Connection failed " + error)
        }
        mark("ready")
        #if WARM_BENCH
        #if STREAM_TURNS
        if stream, let row {
            try await StreamTurns.run(talk, session: row, folder: folder)
            return
        }
        #endif
        if warm, let row {
            try await WarmTurns.run(talk, session: row, folder: folder, rulers: agent.executable == "codex")
            return
        }
        #endif
        let owner = talk.owner
        let attach = quick && !local && ProcessInfo.processInfo.environment["OPENSKY_BENCH_FIRST"] == "1"
        let policy = FileManager.default.fileExists(atPath: folder.appendingPathComponent("policy").path)
        let redirect = FileManager.default.fileExists(atPath: folder.appendingPathComponent("redirect").path)
        if attach {
            guard row != nil else { throw AssistantError("Missing dedicated session") }
            var attachment = 0
            talk.virtualFrame = {
                let cell: Int
                if grid {
                    let order = try String(contentsOf: folder.appendingPathComponent("sequence"), encoding: .utf8)
                    guard attachment == 0 || (redirect && attachment == 1),
                          let first = order.split(separator: "\n").dropFirst(attachment).first, let value = Int(first)
                    else { throw AssistantError("Bad initial cell") }
                    cell = value
                } else {
                    cell = attachment
                }
                let path = folder.appendingPathComponent("first-\(cell).png")
                guard let image = CGImageSourceCreateWithURL(path as CFURL, nil),
                      let pixels = CGImageSourceCreateImageAtIndex(image, 0, nil) else { throw AssistantError("Missing picture") }
                let raw = try CaptureEncoder.encode(pixels).0
                let guided = agent.executable == "codex" ? VisualGuide.render(raw) : nil
                let id = UUID(), began = CACurrentMediaTime()
                let seed = "\(id.uuidString) \(cell) \(began)"
                try seed.write(to: folder.appendingPathComponent("attached"), atomically: true, encoding: .utf8)
                if grid && attachment == 0 {
                    try "display \(began)\n".write(to: log, atomically: true, encoding: .utf8)
                }
                mark("attached")
                attachment += 1
                return LiveFrame(id: id, jpeg: guided ?? raw, rulers: guided != nil,
                                 controls: policy ? WindowItem.context(PolicyBoard().items) : "")
            }
        }
        if grid {
            guard row != nil, FileManager.default.fileExists(atPath: folder.appendingPathComponent("sequence").path)
            else { throw AssistantError("Missing grid or session") }
            let symbols = FileManager.default.fileExists(atPath: folder.appendingPathComponent("symbols").path)
            let subject = symbols ? "一个白底黑色加号按钮和其他干扰项。只点击白底黑色加号按钮" : "一个蓝色方块"
            let opening = attach ? "当前虚拟测试板已附在此消息中。" : "用 opensky_start 以 control 模式打开虚拟测试板。"
            mark("prompt")
            if policy {
                guard attach else { throw AssistantError("Missing policy attachment") }
                talk.stable(natural ? "勾选日报、周报、月报和年报。其他选项不要动。" : "勾选日报、周报、月报、年报。列表会重排。使用本次附图的控件编号和 frame_id，只调用一次 opensky_act，action 为 set_checked，指定目标状态。不要操作其他选项，完成或拒绝均停止。")
            } else if redirect {
                guard attach && agent.executable == "codex" else { throw AssistantError("Missing Codex frame") }
                talk.stable("等待浅灰色背景的新图片，旧的深色图片不要点。新图到达后，只点击一次白色加号。用最新 frame_id 和归一化坐标调用 opensky_act。不要调用其他工具或重试。")
                try await Task.sleep(for: .seconds(1))
                guard talk.active, talk.inFlight, !talk.desktopAllowed, owner == talk.owner,
                      let newer = try talk.virtualFrame?(), talk.updateFrame(newer) else { throw AssistantError("Update unavailable") }
                mark("steer")
            } else if FileManager.default.fileExists(atPath: folder.appendingPathComponent("plan").path) {
                guard attach else { throw AssistantError("Missing plan attachment") }
                talk.stable("只根据当前附图，依次点击加号、减号、乘号。忽略蓝块。这三个按钮独立可见且不会移动。只调用一次 opensky_act，传入最新 frame_id，action 为 click，x 和 y 表示第一个中心，then_clicks 数组中包含后两个中心的 x 和 y。坐标均为归一化小数。完成或拒绝均停止。")
            } else {
                talk.stable("新的纯视觉测试。只用这次的 opensky 工具。\(opening)每幅图有\(subject)。按当前图片找中心，用归一化坐标和最新 frame_id 调用 opensky_act 点击一次，每次都会返回下一张新图片。持续重复，直至工具提示结束或拒绝。不要靠旧图或猜测，不要使用其他工具。")
            }
            let start = CACurrentMediaTime()
            while talk.active && talk.inFlight {
                guard owner == talk.owner, !talk.desktopAllowed else { throw AssistantError("Session changed") }
                let trace = (try? String(contentsOf: log, encoding: .utf8)) ?? ""
                let now = CACurrentMediaTime()
                if let line = trace.split(separator: "\n").first(where: { $0.hasPrefix("display ") }),
                   let raw = line.split(separator: " ").last, let began = Double(raw) {
                    if now - began >= 60 { mark("deadline"); break }
                } else if now - start >= 55 { throw AssistantError("Missing first image") }
                try await Task.sleep(for: .milliseconds(20))
            }
            guard talk.active, talk.submitted == 1, !talk.desktopAllowed,
                  !NSApp.windows.contains(where: { $0.isVisible }) else { throw AssistantError("Incomplete test") }
            if attach && !FileManager.default.fileExists(atPath: folder.appendingPathComponent("attached").path) {
                throw AssistantError("Image input unsupported")
            }
            if redirect, talk.acknowledgedFrames == 1 { mark("steerAccepted") }
            mark("done")
            return
        }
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
            let scope = count == 1 ? (attach ? "新测试板已附图，旧画面已失效。" : "新测试板，旧画面已失效。先调用 opensky_start，模式 control。") : "立即改口，停止之前的任务。"
            talk.stable(scope + "仅用 opensky 工具操作虚拟测试板。按最新画面用归一化坐标调用 opensky_act，连续点击最多五次，单击只点一次。指令：" + text)
        }, onStop: { talk.stop() })
        checkInterrupt()
        guard talk.active, count == 2, talk.submitted == 2, !talk.desktopAllowed,
              !NSApp.windows.contains(where: { $0.isVisible }) else { throw AssistantError("Incomplete test") }
        mark("done")
    }
}
