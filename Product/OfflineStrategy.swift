#if VOICE_STRATEGY
import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

/// Negative control. A fixed rule indexes every enabled checkbox without
/// consulting an agent, its history, or the expected sequence of answers.
@available(macOS 26, *)
@MainActor enum OfflineStrategy {
    static func run(folder: URL) async throws {
        let files = FileManager.default
        let paced = files.fileExists(atPath: folder.appendingPathComponent("paced").path)
        let delayText = try String(contentsOf: folder.appendingPathComponent("frame-ms"), encoding: .utf8)
        let board = PolicyBoard(warmChecks: try PolicyBoard.warmChecks(in: folder))
        let ids = board.items.filter(\.enabled).map(\.id)
        guard let delay = Int(delayText), [0, 60, 250].contains(delay),
              !board.checked.contains(true),
              let bindings = VoiceBindings(strategy: VoiceStrategy(check: ids, uncheck: ids), items: board.items)
        else { throw AssistantError("Expected a fresh offline checkbox fixture") }

        func mark(_ name: String) {
            print(name, CACurrentMediaTime())
            fflush(nil)
        }
        func verify() throws {
            guard !NSApp.windows.contains(where: { $0.isVisible }),
                  !files.fileExists(atPath: folder.appendingPathComponent("actions").path),
                  !files.fileExists(atPath: folder.appendingPathComponent("attached").path)
            else { throw AssistantError("Unexpected window or client activity during offline replay") }
        }
        try verify()
        let clips = try (0...4).map { try AVAudioFile(forReading: folder.appendingPathComponent("\($0).wav")) }
        var hints = VoicePreparation(board.items.compactMap(VoicePreparation.Hint.init))
        var firstCandidate = false
        var last = -1, turn = 0, completed = 0
        var deadline = ContinuousClock.now
        var pending: Task<Void, Never>?
        var failure: Error?
        defer { pending?.cancel() }
        mark("offline")
        try await Dictation.replay(files: clips, language: "zh-CN", fastCommand: { text in
            bindings.fastCommand(text)
        }, onFastBrake: { _ in pending?.cancel() }, advance: { index in
            try verify()
            if last != index {
                last = index
                mark("end\(index)")
                deadline = ContinuousClock.now + .seconds(55)
            }
            if let failure { throw failure }
            guard ContinuousClock.now < deadline else { throw AssistantError("Offline voice turn timed out") }
            if index == 0 { return true }
            if paced && (index == 2 || index == 3) {
                mark("advance\(index)")
                return true
            }
            guard completed == index, turn == index else { return false }
            mark("done\(index)")
            return true
        }, onActivity: {
            hints.brake()
            firstCandidate = false
            pending?.cancel()
        }, onChange: { text in
            if hints.update(text) != nil, !firstCandidate {
                firstCandidate = true
                mark("candidate\(turn + 1)")
            }
        }, onEarlierFinal: { _ in
            hints.brake()
            pending?.cancel()
            failure = AssistantError("Superseded transcript in offline replay")
        }, onStable: { text in
            guard failure == nil, completed == turn else {
                pending?.cancel()
                failure = AssistantError("Overlapping offline voice requests")
                return
            }
            turn += 1
            let current = turn
            mark("stable\(current)")
            print("transcript", current, text)
            fflush(nil)
            guard current <= 4, SessionAction(text) == nil, QuickLaunch.spoken(text) == nil,
                  VoiceAgent.needsScreen(text), bindings.recognizes(text) else {
                failure = AssistantError("Unrecognized offline voice instruction")
                return
            }
            let hint = hints.take(text)
            mark("local\(current)")
            pending = Task { @MainActor in
                do {
                    let fresh = PolicyBoard(warmChecks: try PolicyBoard.warmChecks(in: folder))
                    try await WarmGate.run(board: fresh, delay: delay, turn: current, text: text,
                                           bindings: bindings, hint: hint) {
                        try Task.checkCancellation()
                        try verify()
                        guard current == turn else { throw CancellationError() }
                    }
                    try Task.checkCancellation()
                    try verify()
                    try JSONEncoder().encode(fresh.checked).write(
                        to: folder.appendingPathComponent("checks.json"), options: .atomic)
                    print("state", current, fresh.checked.map { $0 ? "1" : "0" }.joined())
                    mark("localVerified\(current)")
                    completed = current
                    if paced && (current == 2 || current == 3) { mark("done\(current)") }
                } catch { failure = error }
            }
        }, onStop: {
            pending?.cancel()
            failure = CancellationError()
        })
        if let failure { throw failure }
        try verify()
        guard turn == 4, completed == 4 else { throw AssistantError("Incomplete offline replay") }
        mark("offlineComplete")
    }
}
#endif
