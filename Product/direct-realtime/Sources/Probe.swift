import AssistantCore
import Foundation

private typealias Object = [String: Any]

@MainActor private final class Trace: LiveDevice {
    // Model the fixed settling period, without activating any application.
    let clickPreparationTime = Duration.milliseconds(30)
    private let start = ContinuousClock.now
    private let duration: Duration
    private var deadline: ContinuousClock.Instant?
    private var id = 0
    private var previous: String?
    private var stage = "start"
    var done: Bool { deadline.map { .now >= $0 } ?? false }
    var readyForTarget: Bool { stage == "hit" || stage == "start" }
    var timedOut: Bool { deadline == nil && .now - start > .seconds(50) }

    init(window: Int, provider: String?) throws {
        duration = .milliseconds(window)
        try write(["at": 0, "event": "start", "source": provider == nil ? "loopback" : "provider",
                   "model": provider ?? "jpeg-centroid-no-model", "syntheticFocusMS": 30])
    }

    private func write(_ row: Object) throws {
        var line = try JSONSerialization.data(withJSONObject: row, options: [.sortedKeys])
        line.append(10)
        try FileHandle.standardOutput.write(contentsOf: line)
    }

    func record(_ name: String, _ fields: Object = [:]) throws {
        let now = ContinuousClock.now
        if let deadline, now >= deadline, name != "end" { throw CancellationError() }
        let parts = (now - start).components
        let at = Double(parts.seconds) * 1000 + Double(parts.attoseconds) / 1e15
        var row: Object = ["event": name, "at": at]
        if name != "end" { row["id"] = id }
        try write(row.merging(fields) { a, _ in a })
        if name == "hit", deadline == nil { deadline = now + duration }
        stage = name
    }

    func next() throws -> LiveSample {
        guard readyForTarget else { throw AssistantError("Previous goal is still active") }
        id += 1
        let key = Board.next(excluding: previous)
        previous = key
        try record("target", ["expected": key])
        return try Board.sample(key)
    }

    func request() throws {
        guard stage == "target" else { throw AssistantError("Unexpected request") }
        try record("request")
    }

    func decision(_ text: String) throws {
        guard stage == "request" else { throw AssistantError("Unexpected response") }
        try match(Action.parse(text), event: "decision")
    }

    private func match(_ action: Action, event: String) throws {
        guard case .click(let point) = action else { throw AssistantError("Expected a click") }
        let key = Board.key(x: point.x, y: point.y) ?? "miss"
        try record(event, ["key": key])
        guard key == previous else { throw AssistantError("Wrong target") }
    }

    func performLive(_ action: Action, on frame: Frame,
                     validate: @escaping @MainActor () throws -> Void) async throws {
        guard stage == "decision", frame.targetPID == getpid() else { throw AssistantError("Unbound action") }
        try validate()
        try await Task.sleep(for: clickPreparationTime)
        try validate()
        try match(action, event: "hit")
    }
}

/// Only the loopback transport can see the JPEG decoder. With --provider the
/// socket receives the exact serialized production messages and nothing else.
@MainActor private final class Link: RealtimeTransport {
    private let trace: Trace
    private let provider: RealtimeSocket?
    private var image: Data?
    private var emit: (@MainActor (RealtimeEvent) -> Void)?
    private var fail: (@MainActor (String) -> Void)?

    init(_ trace: Trace, _ provider: RealtimeSocket?) {
        self.trace = trace
        self.provider = provider
    }

    func open(onEvent: @escaping @MainActor (RealtimeEvent) -> Void,
              onFailure: @escaping @MainActor (String) -> Void) throws {
        fail = onFailure
        emit = { [trace] event in
            guard !trace.done else { return }
            if case .done(_, let text) = event {
                do { try trace.decision(text) }
                catch { onFailure("Invalid decision"); return }
            }
            onEvent(event)
        }
        try provider?.open(onEvent: { [weak self] in self?.emit?($0) }, onFailure: onFailure)
    }

    func close() {
        provider?.close()
        emit = nil
        fail = nil
        image = nil
    }

    func send(_ line: String) throws {
        guard let event = try JSONSerialization.jsonObject(with: Data(line.utf8)) as? Object,
              let type = event["type"] as? String else { throw AssistantError("Invalid event") }
        if type == "response.create" { try trace.request() }
        if let provider { return try provider.send(line) }

        switch type {
        case "session.update":
            try enqueue(["type": "session.updated", "session": event["session"] as Any])
        case "conversation.item.create":
            if let item = event["item"] as? Object, let content = item["content"] as? [Object],
               let url = content.first?["image_url"] as? String, let base64 = url.split(separator: ",").last {
                image = Data(base64Encoded: String(base64))
            }
        case "response.create":
            guard let image, let response = event["response"] as? Object,
                  let metadata = response["metadata"] as? Object else { throw AssistantError("Missing observation") }
            self.image = nil
            let point = try Board.decode(image)
            let action: Object = ["action": "click", "x": point.x, "y": point.y]
            let text = String(decoding: try JSONSerialization.data(withJSONObject: action), as: UTF8.self)
            let id = UUID().uuidString
            let message: Object = ["type": "message", "role": "assistant",
                                   "content": [["type": "output_text", "text": text]]]
            let created: Object = ["id": id, "metadata": metadata]
            let done: Object = ["id": id, "status": "completed", "output": [message]]
            try enqueue(["type": "response.created", "response": created],
                        ["type": "response.done", "response": done])
        default: throw AssistantError("Unexpected loopback message")
        }
    }

    private func enqueue(_ messages: Object...) throws {
        let lines = try messages.map { String(decoding: try JSONSerialization.data(withJSONObject: $0), as: UTF8.self) }
        Task { @MainActor [weak self] in
            do {
                for line in lines { self?.emit?(try RealtimeWire.parse(line)) }
            } catch { self?.fail?("Invalid loopback event") }
        }
    }
}

@main private struct Probe {
    @MainActor static func main() async {
        do {
            var args = Array(CommandLine.arguments.dropFirst())
            if args == ["--voice-stop"] {
                try await SpokenStop.run()
                return
            }
            if args == ["--interaction-codex"] {
                try await InteractionCodex.run()
                return
            }
            let voice = args.first == "--voice"
            if voice { args.removeFirst() }
            if voice, args.count == 3, args.first == "--claude" {
                let turns = try ClaudeTurns(cli: args[1], model: args[2])
                do {
                    try await VoiceProbe.run(model: args[2], client: "claude-asr", agent: { text, jpeg in
                        try await turns.decide(text: text, jpeg: jpeg)
                    })
                } catch {
                    await turns.close()
                    throw error
                }
                await turns.close()
                return
            }
            if voice && args == ["--codex"] {
                let turns = try CodexTurns()
                defer { turns.close() }
                let model = try await turns.start()
                try await VoiceProbe.run(model: model, client: "codex-asr", agent: { text, jpeg in
                    try await turns.decide(text: text, jpeg: jpeg)
                })
                return
            }
            var provider: String?
            var window = 60_000
            while !args.isEmpty {
                guard args.count >= 2 else { throw AssistantError("Expected --provider MODEL or --window-ms 1..60000") }
                let option = args.removeFirst(), value = args.removeFirst()
                if option == "--provider", !value.isEmpty { provider = value }
                else if !voice, option == "--window-ms", let ms = Int(value), (1...60_000).contains(ms) { window = ms }
                else { throw AssistantError("Invalid argument") }
            }
            let socket = try provider.map { model in
                guard let key = ProcessInfo.processInfo.environment["OPENAI_API_KEY"], !key.isEmpty else {
                    throw AssistantError("--provider needs OPENAI_API_KEY. No fallback to loopback.")
                }
                return try RealtimeSocket(endpoint: "wss://api.openai.com/v1/realtime", model: model, bearer: key)
            }
            if voice {
                try await VoiceProbe.run(model: provider ?? "macOS-SpeechTranscriber-fixed-grammar", socket: socket)
                return
            }
            if socket == nil {
                for key in ["left", "right", "up", "down"] {
                    let point = try Board.decode(Board.sample(key).frame.jpeg)
                    guard Board.key(x: point.x, y: point.y) == key else { throw AssistantError("Invalid board orientation") }
                }
            }
            let trace = try Trace(window: window, provider: provider)
            let loop = LiveLoop(device: trace)
            loop.start(planner: nil, live: true, automatic: true)
            defer { loop.stop() }
            let session = RealtimeConversation(loop: loop, backend: .socket(Link(trace, socket)))
            loop.ingest(try trace.next())
            session.consent(audio: false, continuousClicks: true)
            var submitted = false
            while !trace.done {
                guard loop.active, !trace.timedOut else { throw AssistantError("Session ended early or first hit timed out") }
                if session.state == .connected, !submitted {
                    submitted = true
                    session.submit("Click the center of the only red circle. After each change click the new red circle. Keep going until the host stops.")
                }
                if loop.phase == .observing && trace.readyForTarget {
                    do { loop.ingest(try trace.next()) } catch is CancellationError where trace.done { break }
                    session.observe()
                }
                guard !submitted || loop.phase != .ready || trace.done else { throw AssistantError("Control stalled") }
                try await Task.sleep(for: .milliseconds(1))
            }
            loop.stop()
            try trace.record("end")
        } catch {
            FileHandle.standardError.write(Data((error.localizedDescription + "\n").utf8))
            exit(1)
        }
    }
}
