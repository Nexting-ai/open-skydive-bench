import AVFoundation
import AssistantCore
import AppKit

@main @MainActor struct Replay {
    static func main() async {
        _ = NSApplication.shared
        do {
            #if compiler(>=6.2)
            if #available(macOS 26, *) {
                try await run()
                return
            }
            #endif
            throw AssistantError("Need macOS 26, Swift 6.2 and on-device Mandarin recognition.")
        } catch {
            print("FAIL", error.localizedDescription)
            exit(1)
        }
    }

    #if compiler(>=6.2)
    @available(macOS 26, *)
    static func run() async throws {
        let folder = URL(fileURLWithPath: CommandLine.arguments[1])
        // A low fan-like tone, broadband noise and short mechanical bursts.
        // This is a deterministic input stress test, not an acoustic echo measurement.
        for key in ["noise", "noisy-command"] {
            let sample = try AVAudioFile(forReading: folder.appendingPathComponent("addressed.aiff"))
            let format = sample.processingFormat
            guard let buffer = AVAudioPCMBuffer(pcmFormat: format, frameCapacity: AVAudioFrameCount(sample.length)),
                  let channels = buffer.floatChannelData else { throw AssistantError("Missing sample buffer") }
            try sample.read(into: buffer)
            var seed: UInt32 = 12513
            for i in 0..<Int(buffer.frameLength) {
                seed = seed &* 1664525 &+ 1013904223
                let noise = Float(seed) / Float(UInt32.max) - 0.5
                let t = Double(i) / format.sampleRate
                let fan = 0.016 * Float(sin(2 * Double.pi * 92 * t))
                let burst = t.truncatingRemainder(dividingBy: 0.48) < 0.008
                for c in 0..<Int(format.channelCount) {
                    let voice: Float = key == "noise" ? 0 : channels[c][i]
                    channels[c][i] = voice + fan + noise * (burst ? 0.15 : 0.012)
                }
            }
            let output = try AVAudioFile(forWriting: folder.appendingPathComponent(key + ".aiff"),
                                         settings: sample.fileFormat.settings)
            try output.write(from: buffer)
        }
        var failures = [String]()
        for (name, mode, expected) in [
            ("ambient", VoiceInputMode.direct, "heard"), ("ambient", .wake, "ignore"),
            ("other", .direct, "launch"), ("other", .wake, "ignore"),
            ("noise", .wake, "ignore"), ("noisy-command", .wake, "launch"),
            ("browser", .direct, "launch"), ("browser", .wake, "ignore"),
            ("addressed", .wake, "launch"), ("browser", .review, "review"),
            ("stop", .wake, "stop"), ("stop", .review, "stop")
        ] {
            var drafts = [String](), sent = [String](), changes = 0, stops = 0, onsets = 0
            let file = try AVAudioFile(forReading: folder.appendingPathComponent(name + ".aiff"))
            try await Dictation.replay(files: [file], language: "zh-CN", mode: mode,
                onReview: { drafts.append($0) }, advance: { _ in true },
                onSpeechBegan: { onsets += 1 }, onChange: { _ in changes += 1 },
                onStable: { sent.append($0) }, onStop: { stops += 1 })
            let quiet = changes == 0 && onsets == 0
            let ok: Bool
            switch expected {
            case "ignore": ok = sent.isEmpty && drafts.isEmpty && quiet && stops == 0
            case "stop": ok = sent.isEmpty && drafts.isEmpty && stops == 1
            case "review": ok = sent.isEmpty && quiet && drafts.count == 1 && QuickLaunch.parse(drafts[0]) == .browser
            case "launch": ok = sent.count == 1 && QuickLaunch.parse(sent[0]) == .browser && drafts.isEmpty && stops == 0
            default: ok = !sent.isEmpty
            }
            print(ok ? "PASS" : "FAIL", name, mode.rawValue, expected, "onsets", onsets, "changes", changes, "sent", sent, "drafts", drafts, "stops", stops)
            if !ok { failures.append(name + "-" + mode.rawValue) }
        }
        if !failures.isEmpty { throw AssistantError(failures.joined(separator: ", ")) }
    }
    #endif
}
