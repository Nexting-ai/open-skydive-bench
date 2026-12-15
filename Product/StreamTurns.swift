#if WARM_BENCH && STREAM_TURNS
import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

/// Synthetic audio in a resumed chat, with or without an inert tool call.
/// The timing hooks emit categories, never private message contents or IDs.
@MainActor enum StreamTurns {
    private static var enabled = false
    private static var natural = false
    private static var lastSubmitted = 0
    private static var lastCompleted = 0
    private static var userIDs = Set<String>()
    private static var pending = [Int: String]()
    private static var activeTurn = ""
    private static var lastRendered = ""

    private static func mark(_ name: String, _ fields: String = "") {
        print(name, CACurrentMediaTime(), fields)
        fflush(nil)
    }

    private static func compact(_ value: String) -> String {
        value.components(separatedBy: .whitespacesAndNewlines.union(
            CharacterSet(charactersIn: "、。.,，；;!！·*-"))).joined()
    }

    private static func labels(_ value: String) -> String {
        let s = compact(value)
        if s == "每日新闻电影推荐" || s == "电影推荐每日新闻" { return "correct" }
        if s.contains("天气预报") { return "weather" }
        if s == "每日新闻" { return "initial" }
        return "other"
    }

    private static func input(_ value: String) -> String {
        let s = compact(value)
        if s.contains("电影推荐") { return "revision" }
        if s.contains("天气预报") { return "addition" }
        if s.contains("每日新闻") { return "initial" }
        return "other"
    }

    static func packet(_ object: VoiceJSON, submitted: Int) -> String? {
        guard enabled else { return nil }
        func classify(_ payload: String) -> String {
            guard natural else { return payload }
            defer { lastSubmitted = submitted }
            return payload + (submitted == lastSubmitted ? " update" : " start")
        }
        if object["type"] as? String == "user", let message = object["message"] as? VoiceJSON,
           let text = message["content"] as? String, let id = object["uuid"] as? String {
            guard userIDs.insert(id).inserted else { mark("invalid"); return nil }
            return classify("user " + input(text))
        }
        guard let method = object["method"] as? String, ["turn/start", "turn/steer"].contains(method),
              let id = object["id"] as? Int, let params = object["params"] as? VoiceJSON,
              let parts = params["input"] as? [VoiceJSON] else { return nil }
        if method == "turn/steer", activeTurn.isEmpty || params["expectedTurnId"] as? String != activeTurn {
            mark("invalid")
        }
        pending[id] = method
        return classify(method + " " + input(parts.compactMap { $0["text"] as? String }.joined()))
    }

    static func received(_ obj: VoiceJSON) {
        guard enabled else { return }
        if let number = obj["id"] as? Int, obj["method"] == nil,
           let method = pending.removeValue(forKey: number) {
            guard let result = obj["result"] as? VoiceJSON, obj["error"] == nil else { mark("invalid"); return }
            if method == "turn/start", let turn = result["turn"] as? VoiceJSON, let id = turn["id"] as? String {
                activeTurn = id
                if natural { mark("started") }
            } else if method == "turn/steer", result["turnId"] as? String == activeTurn {
                mark("steered")
            } else { mark("invalid") }
        }
        if obj["method"] as? String == "item/completed", let params = obj["params"] as? VoiceJSON,
           params["turnId"] as? String == activeTurn, let item = params["item"] as? VoiceJSON,
           item["type"] as? String == "agentMessage", let text = item["text"] as? String {
            mark("model", labels(text))
        }
        guard let type = obj["type"] as? String else { return }
        if type == "user" || type == "result" {
            let keys = ["uuid", "user_message_uuid", "user_message_uuids", "isReplay", "is_replay",
                        "session_id", "parent_tool_use_id", "result", "message", "subtype"]
            let fields = keys.filter { obj[$0] != nil }.joined(separator: ",")
            var ids = Set(obj["user_message_uuids"] as? [String] ?? [])
            if let id = obj["user_message_uuid"] as? String { ids.insert(id) }
            if type == "user", let id = obj["uuid"] as? String { ids.insert(id) }
            mark("metadata", "\(type) \(userIDs.count) \(ids.count) \(ids.intersection(userIDs).count) \(fields)")
        }
        if type == "result", let text = obj["result"] as? String {
            mark("model", labels(text))
        } else if type == "assistant", let message = obj["message"] as? VoiceJSON,
                  let parts = message["content"] as? [VoiceJSON] {
            let text = parts.compactMap { $0["text"] as? String }.joined()
            if !text.isEmpty { mark("model", labels(text)) }
        }
    }

    static func rendered(_ text: String, completed: Int) {
        guard enabled else { return }
        let value = labels(text)
        if natural, completed != lastCompleted {
            mark("complete", "\(completed) \(value)")
            lastCompleted = completed
        }
        if value != lastRendered { mark("host", value); lastRendered = value }
    }

    @available(macOS 26, *)
    static func run(_ talk: VoiceAgent, session: LocalSession, folder: URL) async throws {
        let pid = talk.benchPID, owner = talk.owner
        func verify() throws {
            guard talk.active, talk.ready, !talk.desktopAllowed, talk.virtualFrame == nil,
                  talk.selectedSession == session, talk.owner == owner, pid > 1, talk.benchPID == pid,
                  !NSApp.windows.contains(where: { $0.isVisible }) else {
                throw AssistantError("Voice session changed")
            }
        }
        try verify()
        natural = FileManager.default.fileExists(atPath: folder.appendingPathComponent("no-tools").path)
        enabled = true
        defer { enabled = false }
        try await replay(talk, folder: folder, natural: natural)
        let deadline = ContinuousClock.now + .seconds(75)
        while talk.inFlight && .now < deadline {
            try verify()
            try await Task.sleep(for: .milliseconds(20))
        }
        try verify()
        guard !talk.inFlight, pending.isEmpty else { throw AssistantError("Missing voice completion") }
        mark("answer", labels(talk.answer))
        // Detect a second result arriving shortly after a nominal completion.
        try await Task.sleep(for: .seconds(1))
        try verify()
        guard !talk.inFlight else { throw AssistantError("Unexpected additional turn") }
        mark("finished", "\(talk.interrupts) \(labels(talk.answer))")
    }

    @available(macOS 26, *)
    static func replay(_ talk: VoiceAgent?, folder: URL, natural: Bool = false) async throws {
        var names = ["silence", "initial", "addition", "gap", "revision", "silence"]
        if natural { names.insert("gap", at: 2) }
        let files = try names.map {
            try AVAudioFile(forReading: folder.appendingPathComponent($0 + ".wav"))
        }
        let actions = folder.appendingPathComponent("actions")
        let intro = natural
            ? "按每次语音更新模拟清单，始终仅回答当前所有选中项目，不要调用工具或实际操作电脑。初始要求是："
            : "在专用模拟测试中，请先调用一次 opensky_status 等待语音输入，然后只回答最后选中的所有项目名称。不要使用其他工具，不要实际操作电脑。初始要求是："
        var prior = -1, count = 0, stopped = false
        @MainActor func submit(_ text: String, newer: Bool) {
            count += 1
            let phrase = compact(text)
            if newer { mark("lateFinal") }
            mark("stable", phrase)
            guard let talk else { return }
            guard count <= 3, SessionAction(text) == nil, QuickLaunch.spoken(text) == nil,
                  !talk.desktopAllowed, talk.virtualFrame == nil else { talk.stop(); return }
            talk.stable(count == 1 ? intro + text : text, clip: nil, final: true, newerActivity: newer)
        }
        try await Dictation.replay(files: files, language: "zh-CN", advance: { index in
            if prior != index { mark("end\(index)"); prior = index }
            guard let talk else { return true }
            guard talk.active, !talk.desktopAllowed else { throw AssistantError("Voice unavailable") }
            if index == 1 && !natural {
                if count > 0 && !talk.inFlight { throw AssistantError("No active wait tool") }
                let log = (try? String(contentsOf: actions, encoding: .utf8)) ?? ""
                return log.contains("waitBegin ")
            }
            return true
        }, onActivity: {
            mark("activity")
            talk?.voiceActivity()
        }, onSpeechBegan: {
            mark("began")
            talk?.speechBegan()
        }, onChange: {
            mark("partial")
            talk?.change($0)
        }, onEarlierFinal: { submit($0, newer: true) },
           onStable: { submit($0, newer: false) }, onStop: { stopped = true; talk?.stop() })
        if stopped { throw AssistantError("Unexpected stop") }
    }
}
#endif
