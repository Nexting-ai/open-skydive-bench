import AssistantCore
import Foundation
import QuartzCore

/// One replay, one simulated window, and no answer key. Remember only the
/// immediately preceding command. Preserve the real receipt on success and
/// never infer that an interrupted dispatch did not reach the device.
@MainActor final class CorrectionGate {
    final class Prior {
        let command: VoiceCorrection
        var effect: VoiceCorrection.Effect = .cancelled

        init?(_ text: String) {
            guard let command = VoiceCorrection(previous: text) else { return nil }
            self.command = command
        }
    }

    private let bindings: VoiceBindings
    private var previous: Prior?
    private var dispatched = Set<Int>()
    private var sent = Set<Int>()

    func cancelledBeforeInput(_ turn: Int) -> Bool {
        dispatched.contains(turn) && !sent.contains(turn)
    }

    init(bindings: VoiceBindings) { self.bindings = bindings }

    func remember(_ text: String) {
        previous = bindings.fastCommand(text) ? Prior(text) : nil
    }

    private func matches(_ text: String) -> Bool {
        guard let endpoint = bindings.endpoint,
              let next = previous?.command.replacement(text, endpoint: endpoint) else { return false }
        return bindings.fastCommand(next)
    }

    func fastCommand(_ text: String) -> Bool { bindings.fastCommand(text) || matches(text) }

    func consume(_ text: String) -> Prior? {
        defer { previous = nil }
        return matches(text) ? previous : nil
    }

    /// The serial control requests its full 60 ms frame after the final.
    /// The combined probe can take a pending or completed frame from dictation.
    func run(board: PolicyBoard, turn: Int, text: String, correction: Prior?,
             acquisition: WarmGate.Acquisition?, overlap: Bool,
             validate: @escaping @MainActor () throws -> Void) async throws {
        let prior = previous
        defer { acquisition?.discard() }
        let loop = LiveLoop(device: board)
        board.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        let access = AgentAccess(loop: loop)
        try validate()
        StrategyInterrupt.mark("opening\(turn)")
        let frame = Task { @MainActor in
            if let acquisition, CACurrentMediaTime() - acquisition.started < 0.240 {
                let sample = try await acquisition.deliver(turn)
                try validate()
                loop.ingest(sample)
                return
            }
            if overlap { StrategyInterrupt.mark("fallback", String(turn)) }
            try await Task.sleep(for: .milliseconds(60))
            try validate()
            loop.ingest(try board.sample())
            StrategyInterrupt.mark("frame\(turn)")
        }
        defer { frame.cancel(); loop.stop() }
        let granted = try await VoiceDesktopTurn.open(loop: loop, target: 42, validate: validate) {
            try access.grant()
            StrategyInterrupt.mark("granted\(turn)")
            return access
        }
        try await frame.value
        try validate()
        let receipt: VoiceDesktopTurn.Receipt
        // A device can be cancelled during its 30 ms wait, before posting.
        // If this callback fires, uncertainty persists until a verified receipt.
        board.willIssue = { [self] in
            prior?.effect = .uncertain
            sent.insert(turn)
            StrategyInterrupt.mark("willIssue", String(turn))
        }
        defer { board.willIssue = nil }
        dispatched.insert(turn)
        StrategyInterrupt.mark("dispatch", String(turn))
        if let correction {
            StrategyInterrupt.mark("resolve", String(turn))
            let result = try await VoiceDesktopTurn.performCorrection(
                text, previous: correction.command, effect: correction.effect, bindings: bindings,
                access: granted, source: board, rows: { board.items },
                validate: { [bindings] phrase in
                    try validate()
                    try bindings.validate(phrase, items: board.items)
                })
            if let restored = result.restored {
                guard restored.before == [true], restored.state == false, result.plan.restore != nil
                else { throw AssistantError("Unverified restoration") }
                StrategyInterrupt.mark("restored", String(turn))
            } else if result.plan.restore != nil { throw AssistantError("Missing restoration receipt") }
            receipt = result.receipt
        } else {
            guard let performed = try await VoiceDesktopTurn.perform(
                text, bindings: bindings, rows: board.items, access: granted, source: board,
                validate: { [bindings] in
                    try validate()
                    try bindings.validate(text, items: board.items)
                }) else { throw AssistantError("No matching operation") }
            receipt = performed
        }
        guard receipt.before == [false], receipt.state else {
            throw AssistantError("Missing fresh verified transition")
        }
        try validate()
        prior?.effect = .verified(receipt)
    }
}
