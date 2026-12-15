import Foundation
import Testing
import AssistantCore

// No microphone, desktop, inference server or system input.
private struct ScriptedReply: OmniInference {
    func reply(jpeg: Data, pcm: Data?, text: String?, history: [String],
               onDelta: @escaping @Sendable (String) async -> Void) async throws -> Action {
        if let pcm {
            guard text == nil, pcm.count == 22 * 960 else { throw AssistantError("Unexpected audio segment") }
            return .type("Z")
        }
        return .type(String(repeating: "a", count: 100))
    }
}

@MainActor private final class Sink: LiveDevice {
    var value = ""
    var writes = [ContinuousClock.Instant]()
    var ended: ContinuousClock.Instant?
    func performLive(_ action: Action, on frame: Frame,
                     validate: @escaping @MainActor () throws -> Void) async throws {
        guard case let .type(text) = action else { throw AssistantError("Expected typing") }
        defer { if text != "Z" { ended = .now } }
        for character in text {
            try validate()
            writes.append(.now)
            value.append(character)
            // Exercise the production per-character validation even after cancellation.
            if character != "Z" { try? await Task.sleep(for: .milliseconds(10)) }
        }
    }
}

@MainActor private func waitUntil(_ predicate: () -> Bool) async throws {
    let timeout = ContinuousClock.now + .seconds(2)
    while !predicate() {
        guard ContinuousClock.now < timeout else { throw AssistantError("Timed out") }
        try await Task.sleep(for: .milliseconds(1))
    }
}

@MainActor private func measure() async throws -> [String: Any] {
    let sink = Sink(), loop = LiveLoop(device: sink)
    loop.start(planner: nil, live: true)
    defer { loop.stop() }
    let session = RealtimeConversation(loop: loop, backend: .local(ScriptedReply()))
    let frame = Frame(jpeg: Data([1]), bounds: CGRect(x: 0, y: 0, width: 640, height: 480),
                      displayID: 1, targetPID: 123)
    loop.ingest(LiveSample(frame: frame, scene: try Scene(Array(repeating: 1, count: Scene.width * Scene.height))))
    session.consent(audio: true)
    session.submit("first")
    try await waitUntil { loop.phase == .proposed }
    guard sink.writes.isEmpty else { return ["outcome":"unsafe"] }
    loop.approve()
    try await waitUntil { sink.writes.count >= 2 }
    let active = Data(repeating: 16, count: 960), quiet = Data(repeating: 0, count: 960)
    let start = ContinuousClock.now
    func ms(_ instant: ContinuousClock.Instant) -> Double {
        let span = start.duration(to: instant).components
        return Double(span.seconds) * 1000 + Double(span.attoseconds) / 1e15
    }
    var invalidated: Double?, endpoint: Double?, lastSound = 0.0
    var frozen = ""
    for i in 0..<22 {
        if i > 0 { try await Task.sleep(until: start + .milliseconds(i * 20), clock: .continuous) }
        if i < 5 { lastSound = ms(.now) }
        let wasSpeaking = session.speaking
        session.audio(i < 5 ? active : quiet)
        if !wasSpeaking && session.speaking {
            guard loop.phase == .ready, i == 2 else { return ["outcome":"wrong"] }
            invalidated = ms(.now)
            frozen = sink.value
        }
        if wasSpeaking && !session.speaking { endpoint = ms(.now) }
    }
    try await waitUntil { loop.phase == .proposed && sink.ended != nil }
    guard let invalidated, let endpoint, let ended = sink.ended,
          let last = sink.writes.last, frozen.count < 100, !frozen.isEmpty,
          loop.proposal == .type("Z") else { return ["outcome":"wrong"] }
    guard sink.value == frozen else { return ["outcome":"unsafe"] }
    loop.approve()
    loop.approve()
    try await waitUntil { loop.phase == .observing }
    try await Task.sleep(for: .milliseconds(50))
    guard sink.value == frozen + "Z" else { return ["outcome":"unsafe"] }
    return ["outcome":"ok", "events":["first":0.0, "invalidated":invalidated, "old_exit":ms(ended),
            "last_old":ms(last), "last_sound":lastSound, "endpoint":endpoint,
            "replacement":ms(sink.writes.last!)], "receipt":"prefix+Z"]
}

@MainActor @Test func offlineInterruptionBenchmark() async throws {
    let path = try #require(ProcessInfo.processInfo.environment["BENCH_OUTPUT"])
    let file = try FileHandle(forWritingTo: URL(fileURLWithPath: path))
    defer { try? file.close() }
    for attempt in 1...30 {
        var row: [String: Any]
        do { row = try await measure() }
        catch { row = ["outcome":error.localizedDescription == "Timed out" ? "timeout" : "error"] }
        row["attempt"] = attempt
        try file.write(contentsOf: JSONSerialization.data(withJSONObject: row, options: .sortedKeys) + Data([10]))
        #expect(row["outcome"] as? String == "ok")
    }
}
