import AppKit
import AssistantCore
import QuartzCore

/// Ask both sessions the same questions. Never interpret titles or transcripts to compute an answer.
@main @MainActor struct HiddenProbe {
    static let names = ["青藤", "红叶", "白云", "松树", "海风", "金鱼", "银杏", "山峰"]
    static func main() {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        Task {
            do { try await run(); exit(0) }
            catch { print("Hidden session probe failed."); exit(1) }
        }
        app.run()
    }

    static func mark(_ event: String, _ fields: [String: Any] = [:]) throws {
        var object = fields
        object["event"] = event
        object["at"] = CACurrentMediaTime()
        let data = try JSONSerialization.data(withJSONObject: object, options: .sortedKeys)
        print("hidden", String(decoding: data, as: UTF8.self))
        fflush(nil)
    }

    static func run() async throws {
        let args = Array(CommandLine.arguments.dropFirst())
        guard args.count == 2, args[0] == "--use-account",
              let engine = LocalSession.Engine(executable: args[1]),
              let agent = InstalledAgent.known.first(where: { $0.executable == args[1] }),
              let input = readLine(), let ids = try? JSONDecoder().decode([UUID].self, from: Data(input.utf8)),
              ids.count == 2, ids[0] != ids[1],
              let binary = Bundle.main.executableURL else { throw AssistantError("Missing pair") }
        let root = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let bridge = binary.deletingLastPathComponent().appendingPathComponent("virtual-board")
        let sessions = try ids.enumerated().map { i, key -> LocalSession in
            let project = root.appendingPathComponent(String(i))
            guard let row = try SessionCatalog.local.recent(engine, matching: key).first,
                  row.sessionID == key, row.project == project.path else { throw AssistantError("Wrong project") }
            return row
        }
        let agents = [VoiceAgent(), VoiceAgent()]
        let directories = [AgentDirectory(), AgentDirectory()]
        let boards = agents.indices.map { root.appendingPathComponent("\($0)/inert") }
        defer { for talk in agents { talk.stop() } }
        try mark("connect")
        for (i, talk) in agents.enumerated() {
            let board = boards[i]
            let copy = board.appendingPathComponent("virtual-board")
            guard try Data(contentsOf: copy) == Data(contentsOf: bridge),
                  ["stream-turns", "no-tools"].allSatisfy({
                      FileManager.default.fileExists(atPath: board.appendingPathComponent($0).path)
                  }) else { throw AssistantError("Missing inert MCP fixture") }
            talk.launchApplication = { _ in throw AssistantError("Launch not allowed") }
            talk.onFailure = { _ in try? mark("clientFailed", ["lane": i]) }
            talk.connect(.managed(agent, session: sessions[i]), directory: directories[i], bridge: copy.path, quick: true)
        }
        let owners = agents.map { $0.owner }
        func check() throws {
            guard !NSApp.windows.contains(where: { $0.isVisible }) else { throw AssistantError("Unexpected window") }
            for (i, talk) in agents.enumerated() {
                guard talk.owner == owners[i], talk.selectedSession == sessions[i], talk.active,
                      !talk.desktopAllowed, !talk.desktopPending, !talk.desktopSharing,
                      talk.virtualFrame == nil, talk.interrupts == 0, !talk.sentClip,
                      !FileManager.default.fileExists(atPath: boards[i].appendingPathComponent("actions").path)
                else { throw AssistantError("Unexpected client or desktop activity") }
            }
        }
        let deadline = ContinuousClock.now + .seconds(40)
        while agents.contains(where: { !$0.ready }) {
            try check()
            guard ContinuousClock.now < deadline else { throw AssistantError("Not ready") }
            try await Task.sleep(for: .milliseconds(10))
        }
        try check()
        try mark("ready")
        var codes = [String]()
        for number in 1...4 {
            var labels = [Int]()
            var word = "", revision = ""
            let prompt: String
            if number == 1 {
                prompt = "继续本会话的文字测试。保留之前的私有码表。请只回复 READY，不调用任何工具。"
            } else {
                // The new labels and questions cannot be predicted during seeding or warm-up.
                if number == 2 { codes = names.shuffled() }
                while labels.count < 8 {
                    let id = Int.random(in: 1000...9999)
                    if !labels.contains(id) { labels.append(id) }
                }
                word = codes.removeLast()
                if number == 4 { revision = codes.removeLast() }
                let list = labels.enumerated().map { "第\($0.offset + 1)位=\($0.element)" }.joined(separator: "，")
                prompt = "纯文字查表，不调用工具。本轮的新清单为\(list)。按本会话之前的私有码表，\(word)对应本轮哪个编号？只输出该四位数字。"
            }
            try mark("board", ["turn": number, "labels": labels, "word": word, "revision": revision])
            func submit(_ text: String, correcting: Bool) throws {
                guard QuickLaunch.spoken(text) == nil, SessionAction(text) == nil else {
                    throw AssistantError("Not a text question")
                }
                for (i, talk) in agents.enumerated() {
                    try check()
                    let tick = CACurrentMediaTime()
                    talk.stable(text, clip: nil, final: true)
                    try mark(correcting ? "update" : "submit", ["lane": i, "turn": number, "start": tick])
                }
            }
            try submit(prompt, correcting: false)
            if number == 4 {
                try await Task.sleep(for: .milliseconds(250))
                for (i, talk) in agents.enumerated() {
                    try check()
                    try mark("correction", ["lane": i, "inFlight": talk.inFlight])
                    talk.voiceActivity()
                    talk.speechBegan()
                    talk.change("不对")
                }
                try await Task.sleep(for: .milliseconds(300))
                try submit("不对，改查\(revision)。仍用刚才的新清单和本会话原有私有码表，只回答最新代号的四位编号，不使用工具。", correcting: true)
            }
            let end = ContinuousClock.now + .seconds(85)
            var pending = Set(agents.indices)
            while !pending.isEmpty {
                try check()
                guard ContinuousClock.now < end else { throw AssistantError("Turn timeout") }
                for (i, talk) in agents.enumerated() where pending.contains(i) && !talk.inFlight {
                    guard talk.ready, talk.submitted + talk.speechUpdates == number + (number == 4 ? 1 : 0),
                          talk.completed == talk.submitted else { throw AssistantError("Unconfirmed submission") }
                    let answer = talk.answer.trimmingCharacters(in: .whitespacesAndNewlines)
                    if number == 1 && answer != "READY" && answer != "<failover>READY</failover>" {
                        throw AssistantError("Missing warm acknowledgement")
                    }
                    let safe = answer.range(of: #"^(READY|[0-9]{4}|<failover>(READY|[0-9]{4})</failover>)$"#,
                                            options: .regularExpression) != nil
                    try mark("answer", ["lane": i, "turn": number, "value": safe ? answer : "other",
                                        "completed": talk.completed, "updates": talk.speechUpdates])
                    pending.remove(i)
                }
                if !pending.isEmpty { try await Task.sleep(for: .milliseconds(5)) }
            }
        }
        try await Task.sleep(for: .seconds(1))
        try check()
        guard agents.allSatisfy({ $0.ready && !$0.inFlight }) else { throw AssistantError("Unexpected turn") }
        try mark("finished")
        withExtendedLifetime(directories) {}
    }
}
