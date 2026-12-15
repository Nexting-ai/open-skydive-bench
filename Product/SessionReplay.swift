import AppKit
import AssistantCore
import AVFoundation

/// Exercise the shipping speech front end and local executor against an
/// isolated application. The target reports actual mouse-down time.
@available(macOS 26, *)
@MainActor final class SessionReplay {
    private var hits: [(String,Double)] = []
    private var error: String?
    private var work: Task<Void,Never>?
    private var executor: SessionExecutor?
    private var second = false
    private var finished = false

    private func record(_ key: String, _ time: Double = CACurrentMediaTime()) {
        print(key, time)
        fflush(nil)
    }

    private func cancel() {
        work?.cancel()
        executor?.stop()
        executor = nil
    }

    private func fixture(_ engine: LocalSession.Engine, _ root: URL) throws -> LocalSession {
        let id = UUID()
        let file = root.appendingPathComponent(engine == .cc ? "projects/sample/\(id).jsonl" :
                                               "sessions/2026/12/15/rollout-test-\(id).jsonl")
        try FileManager.default.createDirectory(at: file.deletingLastPathComponent(), withIntermediateDirectories: true)
        let data = engine == .cc
            ? #"{"type":"assistant","sessionId":"\#(id)","cwd":"\#(root.path)","message":{"stop_reason":"end_turn"}}"#
            : #"{"type":"session_meta","payload":{"id":"\#(id)","cwd":"\#(root.path)"}}"#
        try Data(data.utf8).write(to: file)
        let catalog = SessionCatalog(codex: root, claude: root)
        guard let selected = try catalog.recent(engine, matching: id).first,
              let client = InstalledAgent.known.first(where: { $0.executable == engine.executable }) else {
            throw AssistantError("No matching local session")
        }
        let bar = BarController(desktop: MacDesktop())
        bar.choosingAgent = true
        bar.selectVoice(.managed(client, session: selected))
        guard case .managed(_, let row?) = bar.voiceRoute, row == selected,
              !bar.talk.active, !bar.listening, !bar.talk.desktopAllowed else { throw AssistantError("Session mismatch") }
        try row.validate(for: client.executable, catalog: catalog)
        return row
    }

    /// Measure each target from generation, including the wait for the
    /// product to request a new frame. The board alone knows the sequence.
    func runGrid() async throws {
        let row = try fixture(.codex, FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString))
        let device = SimulatedBoard(grid: true)
        guard let command = SessionAction("Keep clicking the blue square") else { throw AssistantError("Unknown command") }
        var failed = false
        device.onHit = { result in if result != "blue" { failed = true } }
        defer { cancel() }
        while !device.expired {
            let loop = LiveLoop(device: device)
            loop.start(planner: nil, live: true, automatic: true)
            loop.targetAvailable = { true }
            loop.refreshAfterInput = { [weak loop] in loop?.ingest(try device.sample()) }
            let runner = SessionExecutor(session: row, loop: loop, pid: getpid())
            executor = runner
            device.startBurst()
            loop.ingest(try device.sample())
            let count = try await runner.execute(command, in: row)
            cancel()
            guard !failed, count > 0 else { throw AssistantError("Miss or stalled grid") }
        }
        print("PASS")
    }

    func runLocal(_ row: LocalSession, files: [AVAudioFile]) async throws {
        let device = SimulatedBoard()
        device.onHit = { [weak self] color in
            self?.record("posted")
            let time = CACurrentMediaTime()
            self?.hits.append((color, time))
            self?.record(color, time)
        }
        defer { cancel() }
        try await replay(row, files, device, pid: getpid(), available: { true }, sample: { try device.sample() })
    }

    func run(_ args: [String], simulated: Bool = false) async throws {
        let grid = args.count == 1
        guard grid || args.count == 4, let engine = LocalSession.Engine(rawValue: args[0]),
              let exe = Bundle.main.executablePath else { throw AssistantError("Missing test dependency") }
        let lease = open(exe, O_RDONLY | O_CLOEXEC)
        guard lease >= 0 else { throw AssistantError("Cannot open test executable") }
        defer { close(lease) }
        guard flock(lease, LOCK_EX | LOCK_NB) == 0 else { throw AssistantError("Another session is active") }
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        let row = try fixture(engine, root)
        let files = try args.dropFirst().map { try AVAudioFile(forReading: URL(fileURLWithPath: $0)) }
        if simulated { return try await runLocal(row, files: files) }
        guard let rt = ProcessInfo.processInfo.environment["OPENSKY_NEXTING"] else { throw AssistantError("Missing window driver") }
        let board = try NextingPipe(exe, [grid ? "--session-grid-board" : "--nexting-board"])
        defer { board.close() }
        let ready = try await board.request()
        guard let pid = ready.pid, pid == board.child.processIdentifier, let window = ready.window else {
            throw AssistantError("Target mismatch")
        }
        let device = try NextingWindowDevice(path: rt, pid: pid, window: window) { board.child.isRunning }
        defer { cancel(); device.close() }
        try await device.open()
        if grid { try await Task.sleep(for: .milliseconds(300)) }
        device.sameTarget = { point, old, fresh in
            for color in [NextingCommand.Color.blue, .red] {
                let a = try NextingColorPlanner.locate(color, in: old)
                let b = try NextingColorPlanner.locate(color, in: fresh)
                if hypot(a.x-point.x,a.y-point.y) < 0.01 && a == b { return true }
            }
            return false
        }
        device.onPost = { [weak self] in self?.record("posted", $0) }
        device.receipt = { [weak self] in
            let result = try await board.request(timeout: 1)
            guard let hit = result.hit, let time = result.time else { throw AssistantError("Missing click") }
            if grid {
                guard let start = result.submitted, let cell = result.cell, start > 0, start < time, hit == "blue" else {
                    throw AssistantError("Wrong or unmeasured grid click")
                }
                print("grid", cell, (time-start)*1000)
            }
            self?.hits.append((hit,time))
            self?.record(hit,time)
        }
        if grid {
            guard let command = SessionAction("Keep clicking the blue square") else { throw AssistantError("Unrecognized command") }
            for _ in 0..<5 {
                let loop = LiveLoop(device: device)
                loop.start(planner: nil, live: true, automatic: true)
                loop.targetAvailable = { board.child.isRunning }
                loop.refreshAfterInput = { [weak loop] in loop?.ingest(try await device.sample()) }
                let runner = SessionExecutor(session: row, loop: loop, pid: pid)
                executor = runner
                loop.ingest(try await device.sample())
                guard try await runner.execute(command, in: row) == 5 else { throw AssistantError("Short grid run") }
                cancel()
            }
            guard hits.count == 25 else { throw AssistantError("Incorrect total") }
            print("PASS")
            return
        }
        try await replay(row, files, device, pid: pid, available: { board.child.isRunning },
                         sample: { try await device.sample() })
    }

    private func replay(_ row: LocalSession, _ files: [AVAudioFile], _ device: any LiveDevice,
                        pid: Int32, available: @escaping @MainActor () -> Bool,
                        sample: @escaping @MainActor () async throws -> LiveSample) async throws {
        var turn = 0
        try await Dictation.replay(files: files, language: "zh-CN", advance: { [self] index in
            if let error { throw AssistantError(error) }
            if index == 0 { record("start"); return true }
            if index == 1 {
                guard !hits.isEmpty else { return false }
                second = true
                record("revision")
            }
            return true
        }, onActivity: { [self] in
            record("activity")
            if second { cancel() }
        }, onSpeechBegan: { [self] in
            record("partial")
        }, onChange: { _ in }, onStable: { [self] text in
            record("stable")
            guard let command = SessionAction(text) else { error = "No local command: " + text; return }
            turn += 1
            let current = turn
            cancel()
            let loop = LiveLoop(device: device)
            loop.start(planner: nil, live: true, automatic: true)
            loop.targetAvailable = available
            loop.refreshAfterInput = { [weak loop] in loop?.ingest(try await sample()) }
            let runner = SessionExecutor(session: row, loop: loop, pid: pid)
            executor = runner
            work = Task { [self] in
                do {
                    loop.ingest(try await sample())
                    _ = try await runner.execute(command, in: row)
                    if current == 2 { finished = true }
                } catch {
                    if !Task.isCancelled { self.error = error.localizedDescription }
                }
            }
        }, onStop: { [self] in cancel() })
        if let error { throw AssistantError(error) }
        guard finished, turn == 2, hits.map({$0.0}) == ["blue","red"] else {
            throw AssistantError("Unexpected actions or incomplete turn")
        }
        print("PASS")
    }
}

/// No windows, capture or system events. Render a different image after each
/// hit. Approximate the Mac device's 30 ms focus settling time.
@MainActor private final class SimulatedBoard: LiveDevice {
    var onHit: ((String) -> Void)?
    private var blue = 0
    private let grid: Bool
    private var side: Int { grid ? 512 : 320 }
    private var seed: UInt64 = 14723
    private var origin = 0.0, generated = 0.0
    private var burst = true
    var expired: Bool { origin > 0 && CACurrentMediaTime() - origin >= 60 }

    init(grid: Bool = false) {
        self.grid = grid
        if grid { blue = -1; advance() }
    }

    func startBurst() {
        burst = true
        if origin == 0 {
            origin = CACurrentMediaTime()
            generated = origin
        }
    }

    private func advance() {
        let previous = blue
        repeat {
            seed = seed &* 6364136223846793005 &+ 1442695040888963407
            blue = Int(seed >> 32) % 256
        } while blue == previous
    }

    private func rect(_ index: Int) -> CGRect {
        if grid { return CGRect(x: (index%16)*32+2, y: (15-index/16)*32, width: 30, height: 30) }
        return CGRect(x: index%4*80+14, y: index/4*80+14, width: 52, height: 52)
    }

    func sample() throws -> LiveSample {
        guard let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8,
                                      bytesPerRow: side*4, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue) else {
            throw AssistantError("No bitmap")
        }
        let bounds = CGRect(x:0,y:0,width:side,height:side)
        context.setFillColor(gray:0.1,alpha:1)
        context.fill(bounds)
        context.setFillColor(red:0.1,green:0.5,blue:1,alpha:1)
        context.fill(rect(blue))
        if !grid {
            context.setFillColor(red:1,green:0.2,blue:0.2,alpha:1)
            context.fill(rect(15))
        }
        guard let image = context.makeImage() else { throw AssistantError("No image") }
        let (jpeg, scene) = try CaptureEncoder.encode(image)
        return LiveSample(frame: Frame(jpeg:jpeg,bounds:bounds,targetPID:getpid()),scene:scene)
    }

    func performLive(_ action: Action, on frame: Frame, validate: @escaping @MainActor () throws -> Void) async throws {
        guard case .click(let position) = action else { throw AssistantError("Unexpected input") }
        try validate()
        try await Task.sleep(for:.milliseconds(30))
        try validate()
        let p = CGPoint(x:position.x*Double(side),y:(1-position.y)*Double(side))
        if rect(blue).contains(p) {
            if grid {
                let hit = CACurrentMediaTime()
                if hit - origin <= 60 {
                    print("target", blue, (generated-origin)*1000, (hit-origin)*1000, burst ? 1 : 0)
                }
                burst = false
                advance()
                generated = hit
            } else { blue = (blue+1)%15 }
            onHit?("blue")
        } else { onHit?(rect(15).contains(p) ? "red" : "miss") }
    }
}
