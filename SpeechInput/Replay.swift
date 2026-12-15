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
        for (key, source, gain, addNoise) in [
            ("noise", "browser", Float(0), true), ("noisy-command", "browser", 1, true),
            ("quiet-chat", "ambient", 0.06, true), ("quiet-browser", "browser", 0.07, false),
            ("quiet-other", "other", 0.05, true), ("softer-command", "browser", 0.45, true)
        ] {
            let sample = try AVAudioFile(forReading: folder.appendingPathComponent(source + ".aiff"))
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
                    let voice = gain * channels[c][i]
                    channels[c][i] = voice + (addNoise ? fan + noise * (burst ? 0.15 : 0.012) : 0)
                }
            }
            let output = try AVAudioFile(forWriting: folder.appendingPathComponent(key + ".aiff"),
                                         settings: sample.fileFormat.settings)
            try output.write(from: buffer)
        }
        var failures = [String]()
        for (name, expected) in [
            ("ambient", "question"), ("quiet-chat", "ignore"),
            ("other", "launch"), ("quiet-other", "ignore"),
            ("browser", "launch"), ("quiet-browser", "ignore"),
            ("noise", "ignore"), ("noisy-command", "launch"),
            ("softer-command", "launch"), ("question", "question"),
            ("correction", "correction"), ("stop", "stop")
        ] {
            var sent = [String](), changes = 0, stops = 0, onsets = 0
            let file = try AVAudioFile(forReading: folder.appendingPathComponent(name + ".aiff"))
            try await Dictation.replay(files: [file], language: "zh-CN", advance: { _ in true },
                onSpeechBegan: { onsets += 1 }, onChange: { _ in changes += 1 },
                onStable: { sent.append($0) }, onStop: { stops += 1 })
            let single = sent.count == 1 && stops == 0 && onsets == 1
            let ok: Bool
            switch expected {
            case "ignore": ok = sent.isEmpty && changes == 0 && onsets == 0 && stops == 0
            case "stop": ok = sent.isEmpty && stops == 1
            case "launch": ok = single && QuickLaunch.parse(sent[0]) == .browser
            case "correction": ok = single && sent[0].contains("备忘录")
            case "question": ok = single && sent[0].contains(name == "ambient" ? "吃" : "项目")
            default: throw AssistantError("Unknown expectation")
            }
            print(ok ? "PASS" : "FAIL", name, expected, "onsets", onsets, "changes", changes, "sent", sent, "stops", stops)
            if !ok { failures.append(name) }
        }
        // Keep one recognizer alive across the gaps. A silent clip must
        // never inherit evidence of speech from a previous command.
        let sequence = try ["browser", "noise", "quiet-other", "correction", "noise"].map {
            try AVAudioFile(forReading: folder.appendingPathComponent($0 + ".aiff"))
        }
        var commands = [String](), beginnings = 0, ended = 0
        try await Dictation.replay(files: sequence, language: "zh-CN", advance: { _ in true },
            onSpeechBegan: { beginnings += 1 }, onChange: { _ in },
            onStable: { commands.append($0) }, onStop: { ended += 1 })
        let clean = commands.count == 2 && beginnings == 2 && ended == 0 &&
            QuickLaunch.parse(commands[0]) == .browser && commands[1].contains("备忘录")
        print(clean ? "PASS" : "FAIL", "continuous", "onsets", beginnings, "sent", commands, "stops", ended)
        if !clean { failures.append("continuous") }
        if !failures.isEmpty { throw AssistantError(failures.joined(separator: ", ")) }
    }
    #endif
}
