import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

/// No product app entry point, microphone, active agent or desktop adapter.
/// The test controls only the simulated PolicyBoard.
@main @MainActor struct VoiceProbe {
    static func main() async throws {
        let app = NSApplication.shared
        app.setActivationPolicy(.prohibited)
        guard #available(macOS 26, *) else { throw AssistantError("Requires macOS 26 or newer.") }
        let trials = try String(contentsOfFile: "trials.tsv", encoding: .utf8)
        for line in trials.split(separator: "\n") {
            let fields = line.split(separator: "\t").map(String.init)
            guard fields.count == 3 else { throw AssistantError("Malformed trial") }
            try await replay(id: fields[0], clip: fields[1], setup: fields[2])
            guard !app.windows.contains(where: { $0.isVisible }) else { throw AssistantError("Unexpected window") }
        }
    }

    @available(macOS 26, *)
    static func replay(id: String, clip: String, setup: String) async throws {
        print("prepare", id)
        let board: PolicyBoard
        switch setup {
        case "news":
            board = PolicyBoard(warmChecks: [false, false, false, true, false, false])
        case "checked":
            board = PolicyBoard()
            // Three setup hits rotate the six rows back to their original order.
            try await board.execute(.setChecked(["r6", "t3", "z9"], true))
        case "reports":
            board = PolicyBoard()
        default: throw AssistantError("Unknown board")
        }
        let ids = board.items.filter(\.enabled).map(\.id)
        guard let bindings = VoiceBindings(ids: ids, items: board.items) else {
            throw AssistantError("Cannot bind controls")
        }
        let files = try ["silence", clip, "silence"].map {
            try AVAudioFile(forReading: URL(fileURLWithPath: "clips/\($0).wav"))
        }
        var jobs = [Task<Void, Never>]()
        func mark(_ event: String, _ text: String = "") {
            print(event, CACurrentMediaTime(), text)
            fflush(nil)
        }
        func brake() { jobs.last?.cancel() }
        func state() -> String { board.checked.map { $0 ? "1" : "0" }.joined() }
        mark("begin", state())
        try await Dictation.replay(files: files, language: "zh-CN", advance: { _ in true },
            onActivity: { mark("onset"); brake() },
            onSpeechBegan: { mark("began"); brake() },
            onChange: { mark("partial", $0); brake() },
            onEarlierFinal: { mark("earlier", $0) },
            onStable: { text in
                mark("final", text)
                do {
                    guard VoiceAgent.canIndex(text, final: true),
                          let policy = try bindings.resolve(text, items: board.items) else {
                        mark("unmatched")
                        return
                    }
                    jobs.append(Task { @MainActor in
                        do {
                            try Task.checkCancellation()
                            try await board.execute(policy)
                            mark("verified")
                        } catch { mark("failed", error.localizedDescription) }
                    })
                } catch { mark("failed", error.localizedDescription) }
            },
            onStop: { mark("stop"); brake() })
        for job in jobs { await job.value }
        mark("end", state())
    }
}
