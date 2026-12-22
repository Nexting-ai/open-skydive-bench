#if WARM_GATE
import Foundation
import AssistantCore
import QuartzCore

/// No desktop, window, or system grant. Inject only frame delivery and focus
/// into the production first-frame gate. Local follow-ups also use the
/// production final resolution, observation, dispatch and receipt checks.
@MainActor enum WarmGate {
    #if VOICE_PREFETCH
    @MainActor final class Acquisition {
        let started = CACurrentMediaTime()
        private let capture: VoiceFramePreparation<(LiveSample, Double)>
        init(board: PolicyBoard, delay: Int) {
            capture = VoiceFramePreparation(load: {
                try await Task.sleep(for: .milliseconds(delay))
                try Task.checkCancellation()
                return (try board.sample(), CACurrentMediaTime())
            }, release: { _ in })
        }
        func discard() { capture.discard() }
        func deliver(_ turn: Int) async throws -> LiveSample {
            let (sample, ready) = try await capture.take()
            // Report the actual acquisition times even if the frame arrived
            // before dictation. There is no input until the gate opens.
            print("prefetch" + String(turn), started)
            print("frame" + String(turn), ready)
            fflush(nil)
            return sample
        }
    }
    #else
    typealias Acquisition = Never
    #endif

    static func run(board: PolicyBoard, delay: Int, turn: Int, text: String,
                    bindings: VoiceBindings?, hint: String?, acquisition: Acquisition? = nil,
                    validate: @escaping @MainActor () throws -> Void) async throws {
        guard [0, 60, 250].contains(delay) else { throw CancellationError() }
        func mark(_ key: String) {
            print(key + String(turn), CACurrentMediaTime())
            fflush(nil)
        }
        let loop = LiveLoop(device: board)
        board.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        let access = AgentAccess(loop: loop)
        try validate()
        mark("opening")
        let frame = Task { @MainActor in
            #if VOICE_PREFETCH
            if let acquisition {
                let sample = try await acquisition.deliver(turn)
                try Task.checkCancellation()
                try validate()
                loop.ingest(sample)
                return
            }
            #endif
            if delay > 0 { try await Task.sleep(for: .milliseconds(delay)) }
            try Task.checkCancellation()
            try validate()
            loop.ingest(try board.sample())
            mark("frame")
        }
        defer { frame.cancel(); loop.stop() }
        var snapshot: [WindowItem]?
        var prepare: (() throws -> Void)?
        if let hint, let bindings, bindings.recognizes(text),
           let names = VoiceBindings.spokenTargets(text, checked: true),
           names.count == 1, bindings.nominated[names[0]] == hint {
            prepare = {
                snapshot = board.items
                mark("prescan")
            }
        }
        let granted = try await VoiceDesktopTurn.open(loop: loop, target: 42, validate: validate,
                                                       prepare: prepare, grant: {
            try access.grant()
            mark("granted")
            return access
        })
        try await frame.value
        try validate()
        guard let bindings else { return }
        let receipt = try await VoiceDesktopTurn.perform(text, bindings: bindings, rows: snapshot ?? board.items,
                                                        access: granted, source: board) {
            try validate()
            try bindings.validate(text, items: board.items)
        }
        guard receipt?.before == [false], receipt?.state == true else {
            throw AssistantError("Missing fresh verified transition")
        }
    }
}
#endif
