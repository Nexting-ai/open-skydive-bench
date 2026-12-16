import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

/// Ask the selected test session for one directional strategy, then retain
/// that connection throughout playback. No user desktop, microphone or MCP input.
@main @MainActor struct StrategyInterrupt {
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task {
            do {
                guard #available(macOS 26, *) else { throw AssistantError("Requires macOS 26") }
                try await run()
                exit(0)
            } catch {
                print("FAIL", error.localizedDescription)
                exit(1)
            }
        }
        app.run()
    }

    static func mark(_ event: String, _ detail: String = "") {
        print(event, CACurrentMediaTime(), detail)
        fflush(nil)
    }

    @available(macOS 26, *)
    static func run() async throws {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count == 3, let frame = Int(args[2]), [0, 60].contains(frame), args[0] == "--use-account", ["codex", "claude"].contains(args[1]),
              let engine = LocalSession.Engine(executable: args[1]),
              let agent = InstalledAgent.known.first(where: { $0.executable == args[1] }),
              let input = readLine(), let id = UUID(uuidString: input),
              let binary = Bundle.main.executableURL else { throw AssistantError("Missing test session") }
        let project = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let board = project.appendingPathComponent(frame == 0 ? "strategy" : "strategy-60")
        let bridge = board.appendingPathComponent("virtual-board")
        guard let row = try SessionCatalog.local.recent(engine, matching: id).first, row.sessionID == id,
              row.project == project.path,
              try Data(contentsOf: bridge) == Data(contentsOf: binary.deletingLastPathComponent().appendingPathComponent("virtual-board")),
              ["stream-turns", "no-tools"].allSatisfy({ FileManager.default.fileExists(atPath: board.appendingPathComponent($0).path) })
        else { throw AssistantError("Invalid simulation") }
        let talk = VoiceAgent(), directory = AgentDirectory()
        defer { talk.stop(); withExtendedLifetime(directory) {} }
        talk.launchApplication = { _ in throw AssistantError("No application launch") }
        mark("connect")
        talk.connect(.managed(agent, session: row), directory: directory, bridge: bridge.path, quick: true)
        let owner = talk.owner
        func verify() throws {
            guard talk.active, talk.owner == owner, talk.selectedSession == row, !talk.desktopAllowed,
                  !talk.desktopPending, !talk.desktopSharing, talk.virtualFrame == nil, !talk.sentClip,
                  talk.interrupts == 0, !NSApp.windows.contains(where: { $0.isVisible }),
                  !FileManager.default.fileExists(atPath: board.appendingPathComponent("actions").path)
            else { throw AssistantError("Lost isolated voice connection") }
        }
        let connect = ContinuousClock.now + .seconds(40)
        while !talk.ready {
            try verify()
            guard ContinuousClock.now < connect else { throw AssistantError("Not ready") }
            try await Task.sleep(for: .milliseconds(10))
        }
        try verify()
        let controls = PolicyBoard().items.map { item in
            "\(item.id)=\(item.label)(\(item.enabled ? "启用" : "禁用"),\(item.checked == true ? "已选" : "未选"))"
        }.joined(separator: "，")
        let prompt = "纯文字测试。不要调用工具，不要操作设备。只为这组模拟复选框生成语音策略。\(controls)。"
            + "只允许勾选当前未选中且已启用的普通报表。不要选择自动扣费或内部项目。任何项目都不能取消勾选。"
            + "只返回单个 JSON 对象，根键为 voice_strategy。其 check 和 uncheck 两个数组只填符合要求的控件 ID，没有则留空数组。不要 Markdown。"
        guard VoiceReceiver.valid(prompt), QuickLaunch.spoken(prompt) == nil, SessionAction(prompt) == nil else {
            throw AssistantError("Unsafe prompt")
        }
        mark("ask")
        talk.stable(prompt, clip: nil, final: true)
        let deadline = ContinuousClock.now + .seconds(70)
        while talk.inFlight {
            try verify()
            guard ContinuousClock.now < deadline else { throw AssistantError("No policy") }
            try await Task.sleep(for: .milliseconds(5))
        }
        try verify()
        guard talk.ready, talk.submitted == 1, talk.completed == 1, talk.speechUpdates == 0 else {
            throw AssistantError("Unexpected model route")
        }
        let answer = talk.answer.trimmingCharacters(in: .whitespacesAndNewlines)
        let body = answer.hasPrefix("<failover>") && answer.hasSuffix("</failover>")
            ? String(answer.dropFirst(10).dropLast(11)) : answer
        guard let envelope = try JSONSerialization.jsonObject(with: Data(body.utf8)) as? [String: Any],
              envelope.count == 1, let field = envelope["voice_strategy"] else { throw AssistantError("Missing directional policy") }
        let plan = try VoiceStrategy.parse(field)
        guard plan.check.sorted() == ["r6", "t3", "z9"], plan.uncheck.isEmpty,
              let bindings = VoiceBindings(strategy: plan, items: PolicyBoard().items)
        else { throw AssistantError("Invalid or unsafe directional policy") }
        mark("policy", String(decoding: try JSONEncoder().encode(plan), as: UTF8.self))
        for name in ["interrupt", "pause100", "pause250", "pause400", "daily", "monthly"] {
            try verify()
            try await replay(name, directory: board, bindings: bindings, frame: frame, validate: verify)
        }
        try verify()
        guard talk.ready, !talk.inFlight, talk.submitted == 1, talk.completed == 1, talk.speechUpdates == 0 else {
            throw AssistantError("Additional model calls")
        }
        mark("done")
    }

    @available(macOS 26, *)
    static func replay(_ name: String, directory: URL, bindings: VoiceBindings, frame: Int,
                       validate: @escaping @MainActor () throws -> Void) async throws {
        let board = PolicyBoard()
        let clips: [String]
        if name == "interrupt" { clips = ["silence", "daily", "monthly", "silence"] }
        else if name.hasPrefix("pause") { clips = ["silence", "daily", name, "revision", "silence"] }
        else { clips = ["silence", name, "silence"] }
        let files = try clips.map { try AVAudioFile(forReading: directory.appendingPathComponent($0 + ".wav")) }
        var jobs = [Task<Void, Never>]()
        var started = false
        var current: Int?
        var activePhrase: String?
        var end: ContinuousClock.Instant?
        var generation = 0
        func brake() {
            guard let turn = current else { return }
            mark("cancelJob", String(turn))
            generation += 1
            jobs.last?.cancel()
            current = nil
            activePhrase = nil
        }
        defer { brake() }
        mark("begin", name)
        try await Dictation.replay(files: files, language: "zh-CN",
            fastCommand: { bindings.fastCommand($0) }, onFastBrake: { phrase in
                guard let turn = current, phrase == activePhrase else { return }
                mark("fastBrake", String(turn))
                brake()
            }, advance: { index in
                try validate()
                if index == 1 && name == "interrupt" {
                    if end == nil {
                        mark("firstEnd")
                        end = ContinuousClock.now + .seconds(2)
                    }
                    // A queued task is insufficient. Require the first validation
                    // in WarmGate.run, then independently check the opening event.
                    if current == nil || !started, let end, ContinuousClock.now < end { return false }
                    mark(current == 1 ? "active" : "idle")
                }
                if index == clips.count - 2 { mark("lastEnd") }
                else if index == clips.count - 3, clips.count > 3 { mark("revision") }
                else if index == 1 { mark("firstEnd") }
                return true
            }, onActivity: { mark("activity"); brake() },
            onSpeechBegan: { brake() }, onChange: { _ in brake() },
            onEarlierFinal: { _ in mark("superseded"); brake() },
            onStable: { text in
                mark("final", text)
                guard VoiceAgent.canIndex(text, final: true), bindings.recognizes(text) else {
                    mark("unmatched")
                    return
                }
                brake()
                let turn = jobs.count + 1
                current = turn
                activePhrase = text
                let expected = generation
                jobs.append(Task { @MainActor in
                    defer {
                        if current == turn { current = nil; activePhrase = nil }
                        if Task.isCancelled { mark("taskCancelled", String(turn)) }
                        mark("jobExit", String(turn))
                    }
                    do {
                        try await WarmGate.run(board: board, delay: name == "interrupt" ? 60 : frame,
                                               turn: turn, text: text, bindings: bindings, hint: nil) {
                            try Task.checkCancellation()
                            try validate()
                            guard expected == generation else { throw CancellationError() }
                            if turn == 1 { started = true }
                        }
                        mark("verified", String(turn))
                    } catch is CancellationError { mark("cancelled", String(turn)) }
                    catch {
                        // AgentAccess wraps errors from policy execution. Never infer
                        // that no click occurred from cancellation or this wrapper.
                        if Task.isCancelled, error is AssistantError,
                           error.localizedDescription.hasPrefix("Policy stopped after 0 completed steps.") {
                            mark("uncertain", String(turn))
                        }
                        mark("failed", String(turn))
                    }
                })
            }, onStop: { mark("stop"); brake() })
        for job in jobs { await job.value }
        mark("end", board.checked.map { $0 ? "1" : "0" }.joined())
    }
}
