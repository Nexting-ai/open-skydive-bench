#if WARM_BENCH
import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

/// Four independent spoken requests followed by three text controls on the same live connection.
@available(macOS 26, *)
@MainActor enum WarmTurns {
    static func run(_ talk: VoiceAgent, session: LocalSession, folder: URL, rulers: Bool) async throws {
        let pid = talk.benchPID, owner = talk.owner
        var turn = 0, localCount = 0
        #if WARM_BINDINGS
        let comparison = FileManager.default.fileExists(atPath: folder.appendingPathComponent("comparison").path)
        #if !VOICE_STRATEGY
        guard !comparison else { throw AssistantError("Rebuild with voice strategy support") }
        #endif
        let continuation = FileManager.default.fileExists(atPath: folder.appendingPathComponent("continuation").path)
        var bindings: VoiceBindings?
        var observedItems: [WindowItem] = []
        var localTask: Task<Void, Never>?
        var localError: Error?
        defer { localTask?.cancel() }
        let gateFile = folder.appendingPathComponent("frame-ms")
        #if WARM_GATE
        let paced = FileManager.default.fileExists(atPath: folder.appendingPathComponent("paced").path)
        guard !paced || continuation && FileManager.default.fileExists(atPath: gateFile.path) else {
            throw AssistantError("Paced mode needs continuation and a frame delay.")
        }
        var draft: VoicePreparation?
        var firstCandidate = false
        let overlap = FileManager.default.fileExists(atPath: folder.appendingPathComponent("overlap").path)
        var speculative: WarmGate.Acquisition?
        #if VOICE_PREFETCH
        defer { speculative?.discard() }
        #else
        guard !overlap else { throw AssistantError("Rebuild with voice frame preparation") }
        #endif
        var delay: Int?
        if FileManager.default.fileExists(atPath: gateFile.path) {
            guard let ms = Int(try String(contentsOf: gateFile, encoding: .utf8)), [0, 60, 250].contains(ms)
            else { throw AssistantError("Invalid simulated frame time") }
            delay = ms
        }
        #else
        guard !FileManager.default.fileExists(atPath: gateFile.path) else { throw AssistantError("Rebuild for VoiceDesktopTurn") }
        #endif
        #endif
        func mark(_ name: String) {
            print(name, CACurrentMediaTime())
            fflush(nil)
        }
        func verify() throws {
            guard pid > 1, talk.benchPID == pid, owner == talk.owner, talk.active, talk.ready,
                  !talk.desktopAllowed, talk.selectedSession == session, talk.interrupts == 0,
                  !NSApp.windows.contains(where: { $0.isVisible }) else {
                throw AssistantError("Unexpected session change")
            }
        }
        try verify()
        talk.virtualFrame = {
            try verify()
            let checks = try PolicyBoard.warmChecks(in: folder)
            let original = PolicyBoard(warmChecks: checks).items
            var items = original
            #if VOICE_STRATEGY
            if comparison {
                // Only now, after the utterance, assign unpredictable handles.
                // A preceding model turn cannot have provided this action.
                var mapping = [String: String]()
                items = original.map { item in
                    let id = String(UUID().uuidString.prefix(8))
                    mapping[id] = item.id
                    return WindowItem(id: id, role: item.role, label: item.label, checked: item.checked,
                                      enabled: item.enabled, bounds: item.bounds)
                }
                guard mapping.count == original.count else { throw CancellationError() }
                try JSONEncoder().encode(mapping).write(to: folder.appendingPathComponent("handles-\(turn).json"),
                                                       options: .withoutOverwriting)
            }
            #endif
            #if WARM_BINDINGS
            observedItems = original
            #endif
            let bits = checks.enumerated().reduce(0) { $0 | ($1.element ? 1 << $1.offset : 0) }
            let path = folder.appendingPathComponent("first-\(bits).png")
            guard let image = CGImageSourceCreateWithURL(path as CFURL, nil),
                  let pixels = CGImageSourceCreateImageAtIndex(image, 0, nil) else {
                throw AssistantError("Missing picture")
            }
            let raw = try CaptureEncoder.encode(pixels).0
            let guided = rulers ? VisualGuide.render(raw) : nil
            let id = UUID()
            let seed = "\(id.uuidString) \(turn) \(CACurrentMediaTime())"
            try seed.write(to: folder.appendingPathComponent("attached"), atomically: true, encoding: .utf8)
            mark("attached")
            #if VERIFIED_JOBS
            if FileManager.default.fileExists(atPath: folder.appendingPathComponent("background").path) {
                let exercise = " Exercise the pending receipt protocol on this virtual board: use background:true for this set_checked request. Wait with opensky_status(job_id) and report only after verification.\n"
                return LiveFrame(id: id, jpeg: guided ?? raw, rulers: guided != nil,
                                 controls: exercise + WindowItem.context(items), supportsJobs: true)
            }
            #endif
            return LiveFrame(id: id, jpeg: guided ?? raw, rulers: guided != nil,
                             controls: WindowItem.context(items))
        }
        let clips = try (0...4).map { try AVAudioFile(forReading: folder.appendingPathComponent("\($0).wav")) }
        let actions = folder.appendingPathComponent("actions")
        var last = -1
        var deadline = ContinuousClock.now
        let advance: @MainActor (Int) throws -> Bool = { index in
            try verify()
            if last != index {
                last = index
                mark("end\(index)")
                deadline = ContinuousClock.now + .seconds(55)
            }
            if index == 0 { return true }
            guard ContinuousClock.now < deadline else { throw AssistantError("Voice turn timed out") }
            #if WARM_BINDINGS
            if let localError { throw localError }
            #endif
            #if WARM_GATE
            // Only the first, preparatory model decision is a barrier. Keep
            // feeding the last three clips regardless of pending callbacks.
            if paced && (index == 2 || index == 3) {
                mark("advance\(index)")
                return true
            }
            #endif
            if turn == index, !talk.inFlight, talk.completed + localCount == turn {
                let log = try String(contentsOf: actions, encoding: .utf8)
                guard !log.contains("rejected "), log.components(separatedBy: "verified ").count == talk.completed + 1 else {
                    throw AssistantError("Unverified voice turn")
                }
                #if WARM_BINDINGS
                let path = folder.appendingPathComponent("bindings-\(turn).json")
                if continuation, FileManager.default.fileExists(atPath: path.path) {
                    let ids = try JSONDecoder().decode([String].self, from: Data(contentsOf: path))
                    // Age from the actual tool request, including the model's wait after the action.
                    guard let token = log.split(separator: "\n").last(where: { $0.hasPrefix("opensky_act ") })?.split(separator: " ").last,
                          let start = Double(token), start.isFinite, start <= CACurrentMediaTime() else {
                        throw AssistantError("Missing tool time")
                    }
                    let origin = ContinuousClock.now - .seconds(CACurrentMediaTime() - start)
                    #if VOICE_STRATEGY
                    if comparison {
                        let data = try Data(contentsOf: folder.appendingPathComponent("strategy-\(turn).json"))
                        let plan = try VoiceStrategy.parse(JSONSerialization.jsonObject(with: data))
                        guard turn == 1, Set(ids) == plan.ids, ids.count == plan.ids.count,
                              let installed = VoiceBindings(strategy: plan, items: observedItems, now: origin)
                        else { throw AssistantError("Missing verified first-turn strategy") }
                        bindings = installed
                    } else {
                        bindings = VoiceBindings(ids: ids, items: observedItems, now: origin)
                    }
                    #else
                    bindings = VoiceBindings(ids: ids, items: observedItems, now: origin)
                    #endif
                    #if WARM_GATE
                    draft = VoicePreparation(observedItems.compactMap(VoicePreparation.Hint.init), now: origin)
                    #endif
                }
                #endif
                mark("done\(turn)")
                return true
            }
            return false
        }
        let activity: @MainActor () -> Void = {
            #if VOICE_PREFETCH
            speculative?.discard()
            speculative = nil
            #endif
            #if WARM_GATE
            if delay != nil {
                draft?.brake()
                localTask?.cancel()
                firstCandidate = false
            }
            #endif
            talk.voiceActivity()
        }
        let change: @MainActor (String) -> Void = { text in
            #if WARM_GATE
            if delay != nil, draft?.update(text) != nil, !firstCandidate {
                firstCandidate = true
                mark("candidate\(turn + 1)")
            }
            #endif
            talk.change(text)
        }
        let superseded: @MainActor (String) -> Void = { _ in
            // A superseded instruction is never an actionable final.
            #if WARM_GATE
            draft?.brake()
            localTask?.cancel()
            localError = AssistantError("Superseded transcript in warm replay")
            #endif
        }
        let stable: @MainActor (String) -> Void = { text in
            turn += 1
            mark("stable\(turn)")
            print("transcript", turn, text)
            fflush(nil)
            guard turn <= 4, SessionAction(text) == nil, QuickLaunch.spoken(text) == nil,
                  VoiceAgent.needsScreen(text) else {
                // Never give a misheard nonvisual utterance a frame that the product would withhold.
                print("ineligible", turn)
                fflush(nil)
                talk.stop()
                return
            }
            #if WARM_BINDINGS
            #if WARM_GATE
            if let delay {
                let current = turn
                let match = bindings.flatMap { $0.recognizes(text) ? $0 : nil }
                if (paced || (comparison && continuation)) && current > 1 && match == nil {
                    localError = AssistantError("Paced local group unavailable or misrecognized")
                    return
                }
                let hint = draft?.take(text)
                let acquisition = speculative
                speculative = nil
                #if VOICE_PREFETCH
                defer { if match == nil { acquisition?.discard() } }
                #endif
                if match == nil { bindings = nil; observedItems = []; draft = nil }
                else { mark("local\(current)") }
                localTask = Task { @MainActor in
                    do {
                        let board = PolicyBoard(warmChecks: try PolicyBoard.warmChecks(in: folder))
                        try await WarmGate.run(board: board, delay: delay, turn: current, text: text,
                                               bindings: match, hint: hint, acquisition: match == nil ? nil : acquisition) {
                            try Task.checkCancellation()
                            try verify()
                            guard current == turn else { throw CancellationError() }
                        }
                        try Task.checkCancellation()
                        try verify()
                        if match != nil {
                            try JSONEncoder().encode(board.checked).write(
                                to: folder.appendingPathComponent("checks.json"), options: .atomic)
                            mark("localVerified\(current)")
                            localCount += 1
                            if paced && current < 4 { mark("done\(current)") }
                        } else {
                            talk.stable(text, clip: nil, final: true)
                        }
                    } catch { localError = error }
                }
                return
            }
            #endif
            if let bindings {
                do {
                    let board = PolicyBoard(warmChecks: try PolicyBoard.warmChecks(in: folder))
                    if let policy = try bindings.resolve(text, items: board.items) {
                        guard case .setChecked = policy else { throw AssistantError("Unexpected policy") }
                        let current = turn
                        mark("local\(current)")
                        localTask = Task { @MainActor in
                            do {
                                try verify()
                                try await board.execute(policy)
                                try verify()
                                try JSONEncoder().encode(board.checked).write(
                                    to: folder.appendingPathComponent("checks.json"), options: .atomic)
                                mark("localVerified\(current)")
                                localCount += 1
                            } catch { localError = error }
                        }
                        return
                    }
                } catch { localError = error; return }
            }
            // A miss or expiry starts a new model turn. Only a fresh proposal can bind future turns.
            bindings = nil
            observedItems = []
            #endif
            #if WARM_BINDINGS
            talk.stable(text, clip: nil, final: true)
            #else
            talk.stable(text)
            #endif
        }
        #if VOICE_PREFETCH
        try await Dictation.replay(files: clips, language: "zh-CN",
            fastEnabled: { comparison && bindings?.endpoint != nil },
            fastCommand: { comparison && bindings?.fastCommand($0) == true },
            onFastBrake: { _ in localTask?.cancel() },
            onPrepareFrame: {
                guard overlap, comparison, continuation, let delay, delay == 60,
                      turn >= 1, turn < 4, bindings?.endpoint != nil else { return }
                do {
                    try verify()
                    speculative?.discard()
                    let board = PolicyBoard(warmChecks: try PolicyBoard.warmChecks(in: folder))
                    speculative = WarmGate.Acquisition(board: board, delay: delay)
                } catch { localError = error }
            },
            advance: advance, onActivity: activity, onSpeechBegan: { talk.speechBegan() },
            onChange: change, onEarlierFinal: superseded, onStable: stable, onStop: { talk.stop() })
        #elseif VOICE_STRATEGY
        try await Dictation.replay(files: clips, language: "zh-CN",
            fastEnabled: { comparison && bindings?.endpoint != nil },
            fastCommand: { comparison && bindings?.fastCommand($0) == true },
            onFastBrake: { _ in localTask?.cancel() },
            advance: advance, onActivity: activity, onSpeechBegan: { talk.speechBegan() },
            onChange: change, onEarlierFinal: superseded, onStable: stable, onStop: { talk.stop() })
        #else
        try await Dictation.replay(files: clips, language: "zh-CN", advance: advance,
            onActivity: activity, onSpeechBegan: { talk.speechBegan() }, onChange: change,
            onEarlierFinal: superseded, onStable: stable, onStop: { talk.stop() })
        #endif
        try verify()
        guard turn == 4, talk.submitted + localCount == 4, talk.completed + localCount == 4 else {
            throw AssistantError("Invalid turn count")
        }
        talk.virtualFrame = nil
        for number in [31, 42, 57] {
            try verify()
            turn += 1
            mark("text\(turn)")
            talk.stable("请只回答数字\(number)，不需要操作电脑或调用工具。")
            let end = ContinuousClock.now + .seconds(55)
            while talk.inFlight {
                guard ContinuousClock.now < end else { throw AssistantError("Text turn timed out") }
                try await Task.sleep(for: .milliseconds(10))
            }
            try verify()
            mark("done\(turn)")
            let correct = talk.answer.trimmingCharacters(in: .whitespacesAndNewlines) == String(number)
            print("textOK", turn, correct)
            guard talk.completed + localCount == turn, correct else { throw AssistantError("Missing or incorrect reply") }
        }
        print("sameProcess", talk.benchPID == pid, talk.submitted, talk.interrupts)
    }
}
#endif
