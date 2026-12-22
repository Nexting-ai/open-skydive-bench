import AssistantCore
import Foundation

/// Exercise the shared speech path with a synthetic stop. The host must brake
/// on activity, even if recognition fails later. All times share one clock.
@MainActor enum SpokenStop {
    static func run() async throws {
        #if compiler(>=6.2)
        guard #available(macOS 26, *), let locale = await LocalSpeechStream.installed("zh-CN")
        else { throw AssistantError("missing_local_chinese") }
        let pcm = try VoiceBoard.stopClip()
        let quiet = Data(count: 960)
        var onset: ContinuousClock.Instant?
        var failed = false, braking = false, stopped = false
        func send(_ event: String) {
            var row: [String: Any] = ["event": event]
            if let onset {
                let time = (ContinuousClock.now - onset).components
                row["ms"] = event == "onset" ? 0 : Double(time.seconds) * 1000 + Double(time.attoseconds) / 1e15
            }
            do {
                var line = try JSONSerialization.data(withJSONObject: row)
                line.append(10)
                try FileHandle.standardOutput.write(contentsOf: line)
            } catch { failed = true }
        }
        let turns = ContinuousTurns(requireFinal: true, onChange: { _ in },
            onStable: { _ in failed = true }, onStop: {
                guard braking else { failed = true; return }
                stopped = true
                send("recognized")
            })
        let speech = try await LocalSpeechStream(locale: locale, turns: turns,
            onActivity: {
                guard onset != nil else { failed = true; return }
                if !braking { braking = true; send("brake") }
            }, fastEnabled: { false }, fastCommand: nil, onFastBrake: { _ in },
            onPrepareFrame: {}, failed: { _ in failed = true })
        defer { turns.cancel(); speech.cancel() }
        var next = ContinuousClock.now
        func deliver(_ block: Data) async throws {
            next += .milliseconds(20)
            try await Task.sleep(until: next, clock: .continuous)
            guard ContinuousClock.now - next < .milliseconds(100) else { throw AssistantError("audio_overrun") }
            try speech.feed(block)
        }
        for _ in 0..<15 { try await deliver(quiet) }
        guard !failed else { throw AssistantError("voice_prewarm_failed") }
        send("ready")
        guard readLine() == "go" else { throw AssistantError("expected_go") }
        next = .now
        onset = next
        send("onset")
        for i in stride(from: 0, to: pcm.count, by: 960) {
            try await deliver(pcm.subdata(in: i..<(i + 960)))
            if stopped || failed { break }
        }
        for _ in 0..<125 {
            if stopped || failed { break }
            try await deliver(quiet)
        }
        guard braking && stopped && !failed else { throw AssistantError("stop_not_recognized") }
        #else
        throw AssistantError("unsupported_compiler")
        #endif
    }
}
