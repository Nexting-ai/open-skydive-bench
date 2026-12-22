import AssistantCore
import Foundation

private typealias JSON = [String: Any]

/// Event collection belongs to the host. The candidate sees only audio, or
/// the recognizer's output and a constant board. No labels accompany the JPEG.
@MainActor private final class VoiceTrace: LiveDevice {
    let clickPreparationTime = Duration.milliseconds(30)
    private let origin = ContinuousClock.now
    private var id = 0
    private var stage = "start"
    var failure: String?
    var hit: Bool { stage == "hit" }

    init(source: String, model: String) throws {
        try write(["event": "start", "at": 0, "source": source, "model": model])
    }

    private func write(_ event: JSON) throws {
        var row = try JSONSerialization.data(withJSONObject: event, options: .sortedKeys)
        row.append(10)
        try FileHandle.standardOutput.write(contentsOf: row)
    }

    func record(_ event: String, _ fields: JSON = [:]) throws {
        let parts = (ContinuousClock.now - origin).components
        let ms = Double(parts.seconds) * 1000 + Double(parts.attoseconds) / 1e15
        var row: JSON = ["event": event, "at": ms]
        if event == "speech" { id += 1 }
        if event != "end" && event != "error" { row["id"] = id }
        try write(row.merging(fields) { a, _ in a })
        stage = event
    }

    func request() throws {
        guard stage == "end_audio" || stage == "speech" else { throw AssistantError("unexpected_request") }
        let early = stage == "speech"
        try record("request")
        if early { failure = "premature_request"; throw AssistantError("premature_request") }
    }

    func action(_ action: Action, event: String) throws {
        guard stage == (event == "hit" ? "decision" : "request") else { throw AssistantError("unexpected_action") }
        guard case .click(let p) = action else { throw AssistantError("missing_click") }
        try record(event, ["key": Board.key(x: p.x, y: p.y) ?? "miss"])
    }

    func performLive(_ action: Action, on frame: Frame,
                     validate: @escaping @MainActor () throws -> Void) async throws {
        guard frame.targetPID == getpid() else { throw AssistantError("wrong_target") }
        try validate()
        try await Task.sleep(for: clickPreparationTime)
        try validate()
        try self.action(action, event: "hit")
    }
}

@MainActor private final class VoiceLink: RealtimeTransport {
    let socket: RealtimeSocket
    let trace: VoiceTrace
    init(_ socket: RealtimeSocket, _ trace: VoiceTrace) {
        self.socket = socket
        self.trace = trace
    }

    func open(onEvent: @escaping @MainActor (RealtimeEvent) -> Void,
              onFailure: @escaping @MainActor (String) -> Void) throws {
        try socket.open(onEvent: { [trace] event in
            if case .done(_, let text) = event {
                do { try trace.action(Action.parse(text), event: "decision") }
                catch { trace.failure = "invalid_response"; onFailure("invalid_response"); return }
            }
            onEvent(event)
        }, onFailure: onFailure)
    }

    func send(_ line: String) throws {
        let event = try JSONSerialization.jsonObject(with: Data(line.utf8)) as? JSON
        if event?["type"] as? String == "response.create" { try trace.request() }
        // This mode must not give the service the words, expected label or a hint.
        if let item = event?["item"] as? JSON, let content = item["content"] as? [JSON],
           content.contains(where: { $0["type"] as? String == "input_text" }) {
            throw AssistantError("unexpected_text")
        }
        try socket.send(line)
    }

    func close() { socket.close() }
}

@MainActor private final class SpokenPlanner: OmniInference {
    let trace: VoiceTrace
    let decide: VoiceProbe.Decide
    init(_ trace: VoiceTrace, _ decide: @escaping VoiceProbe.Decide) {
        self.trace = trace
        self.decide = decide
    }

    func reply(jpeg: Data, pcm: Data?, text: String?, history: [String],
               onDelta: @escaping @Sendable (String) async -> Void) async throws -> Action {
        guard pcm == nil, let text else { throw AssistantError("no_transcript") }
        do {
            try trace.request()
            let action = try await decide(text, jpeg)
            try Task.checkCancellation()
            try trace.action(action, event: "decision")
            return action
        } catch {
            if !Task.isCancelled && trace.failure == nil {
                trace.failure = (error as? AssistantError)?.errorDescription ?? "planner_failed"
            }
            throw error
        }
    }
}

@MainActor enum VoiceProbe {
    typealias Decide = @MainActor (String, Data) async throws -> Action

    // The local-only control has a fixed vocabulary and known coordinates.
    // Neither the remote audio path nor either CLI path calls this function.
    static func exact(_ text: String) -> Action? {
        let words = text.filter { !$0.isWhitespace && !$0.isPunctuation }
        let xy: (Double, Double)
        switch words {
        case "点击左面的圆圈": xy = (0.2, 0.5)
        case "点击右面的圆圈": xy = (0.8, 0.5)
        case "点击上面的圆圈": xy = (0.5, 0.2)
        case "点击下面的圆圈": xy = (0.5, 0.8)
        default: return nil
        }
        return try? .click(Position(x: xy.0, y: xy.1))
    }

    static func run(model: String, socket: RealtimeSocket? = nil,
                    client: String? = nil, agent: Decide? = nil) async throws {
        let source = socket != nil ? "provider" : (client ?? "local-asr")
        let trace = try VoiceTrace(source: source, model: model)
        do {
            let inputs = try ["up", "down", "left", "right"].shuffled().map { ($0, try VoiceBoard.clip($0)) }
            let sample = try VoiceBoard.sample()
            let loop = LiveLoop(device: trace)
            loop.start(planner: nil, live: true, automatic: true)
            defer { loop.stop() }
            let backend: RealtimeConversation.Backend
            if let socket { backend = .socket(VoiceLink(socket, trace)) }
            else {
                let local: Decide = { text, _ in
                    guard let result = exact(text) else { throw AssistantError("unrecognized") }
                    return result
                }
                backend = .local(SpokenPlanner(trace, agent ?? local))
            }
            let session = RealtimeConversation(loop: loop, backend: backend)
            loop.ingest(sample)
            session.consent(audio: socket != nil)
            while session.state == .connecting { try await Task.sleep(for: .milliseconds(10)) }
            guard session.state == .connected else { throw AssistantError("connection_failed") }

            var feed: @MainActor (Data) throws -> Void = { session.audio($0) }
            var close: @MainActor () -> Void = {}
            defer { close() }
            if socket == nil {
                #if compiler(>=6.2)
                if #available(macOS 26, *), let locale = await LocalSpeechStream.installed("zh-CN") {
                    let turns = ContinuousTurns(requireFinal: true, onChange: { _ in },
                                                onStable: { session.submit($0) },
                                                onStop: { trace.failure = "unexpected_stop"; loop.stop() })
                    let fast: (@MainActor (String) -> Bool)?
                    if agent == nil { fast = { exact($0) != nil } } else { fast = nil }
                    let speech = try await LocalSpeechStream(locale: locale, turns: turns,
                        onActivity: { session.interrupt() }, fastEnabled: { agent == nil },
                        fastCommand: fast, onFastBrake: { _ in session.interrupt() },
                        onPrepareFrame: {}, failed: { _ in trace.failure = "speech_failed" })
                    feed = { try speech.feed($0) }
                    close = { turns.cancel(); speech.cancel() }
                } else { throw AssistantError("missing_local_chinese") }
                #else
                throw AssistantError("unsupported_compiler")
                #endif
            }
            let silence = Data(count: 960)
            var next = ContinuousClock.now
            func deliver(_ block: Data) async throws {
                next += .milliseconds(20)
                try await Task.sleep(until: next, clock: .continuous)
                guard ContinuousClock.now - next < .milliseconds(150) else { throw AssistantError("audio_overrun") }
                if let failure = trace.failure { throw AssistantError(failure) }
                guard loop.active && session.state == .connected else { throw AssistantError("session_closed") }
                try feed(block)
            }
            for _ in 0..<15 { try await deliver(silence) }
            for (key, pcm) in inputs {
                // Renew the observation time. The four pictures are byte-identical.
                loop.ingest(try VoiceBoard.sample())
                session.observe()
                try trace.record("speech", ["expected": key])
                for i in stride(from: 0, to: pcm.count, by: 960) {
                    try await deliver(pcm.subdata(in: i..<(i + 960)))
                }
                try trace.record("end_audio")
                let deadline = ContinuousClock.now + .seconds(30)
                var quiet = 0
                while !trace.hit || quiet < 40 {
                    guard ContinuousClock.now < deadline else { throw AssistantError("turn_timeout") }
                    try await deliver(silence)
                    quiet += 1
                }
            }
            if let failure = trace.failure { throw AssistantError(failure) }
            try trace.record("end")
        } catch {
            let reason = trace.failure ?? (error as? AssistantError)?.errorDescription ?? "driver_failed"
            let label = reason.range(of: #"^[a-z_]{1,80}$"#, options: .regularExpression) != nil ? reason : "driver_failed"
            try trace.record("error", ["reason": label])
            throw AssistantError(label)
        }
    }
}
