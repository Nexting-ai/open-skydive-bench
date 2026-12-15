import AppKit
import AssistantCore


@MainActor final class NextingLive {
    var status = ""
    private var active = false
    private var speech: NextingSpeech?
    private var target: NextingPipe?
    private var device: NextingWindowDevice?
    private var conversation: RealtimeConversation?
    private var watchdog: Task<Void,Never>?
    private var run = UUID()
    private var pending = Data()
    private var history = Data()
    private var firstSound: Double?
    private var lastSound: Double?
    private var lastPost: Double?
    private var clicks: [(String, Double)] = []
    private var changes: [Double] = []
    private var lease: Int32 = -1
    private var until = 0.0
    var info: String { conversation?.status ?? "" }

    func stop(_ reason: String = "已停止。") {
        guard active else { return }
        active = false
        run = UUID()
        watchdog?.cancel()
        let loop = conversation?.loop
        conversation = nil
        loop?.stop(reason)
        device?.close()
        target?.close()
        speech?.worker.close()
        if lease >= 0 { close(lease); lease = -1 }
        speech = nil
        target = nil
        device = nil
        pending.removeAll()
        history.removeAll()
        status = reason
    }

    private func record(_ event: String, _ value: Double) {
        print(event, value)
        fflush(nil)
    }

    private func received(_ reply: NextingPipe.Reply, session: UUID) throws {
        guard session == run, let color = reply.hit, let now = reply.time,
              color == "red" || color == "blue", let post = lastPost, now >= post - 0.002 else {
            throw AssistantError("测试窗口没有收到预期点击，已停止。")
        }
        record(color, now)
        clicks.append((color,now))
    }

    private func consume(_ data: Data) throws {
        guard active, let conversation, let speech else { throw CancellationError() }
        pending.append(data)
        while pending.count >= 960 {
            let chunk = Data(pending.prefix(960))
            pending.removeFirst(960)
            let now = CACurrentMediaTime()
            let loud = chunk.withUnsafeBytes { ptr in
                ptr.bindMemory(to: Int16.self).contains { abs(Int($0)) > 800 }
            }
            let was = conversation.speaking
            if loud {
                if firstSound == nil || (!was && now - (lastSound ?? 0) > 0.2) { firstSound = now - 0.020 }
                lastSound = now
            }
            history.append(chunk)
            if history.count > 13 * 960 { history.removeFirst(960) }
            conversation.audio(chunk)
            if !was && conversation.speaking {
                let at = CACurrentMediaTime()
                let begin = firstSound ?? (now - 0.06)
                record("onset",begin)
                record("interrupt",at)
                changes.append(at)
                try speech.push(history, start: true)
            } else if was {
                try speech.push(chunk, start: false)
                if !conversation.speaking {
                    record("end", lastSound ?? now)
                    record("gate",now)
                    firstSound = nil
                    history.removeAll()
                }
            }
        }
    }

    func start(replayFiles: [String]) async throws {
        guard !active, let binary = Bundle.main.executablePath else { throw AssistantError("启动失败。") }
        active = true
        let session = UUID()
        run = session
        firstSound = nil
        lastSound = nil
        lastPost = nil
        status = "正在启动本机语音识别和独立窗口…"
        func check() throws {
            guard run == session, active else { throw CancellationError() }
        }
        let env = ProcessInfo.processInfo.environment
        guard let rt = env["OPENSKY_NEXTING"], let python = env["OPENSKY_ASR_PYTHON"],
              let root = env["OPENSKY_ASR_MODEL"], let script = env["OPENSKY_ASR_SCRIPT"] else {
            throw AssistantError("未配置 Nexting 或本机语音，请使用专用启动脚本。")
        }
        lease = open(binary, O_RDONLY | O_CLOEXEC)
        guard lease >= 0, flock(lease, LOCK_EX | LOCK_NB) == 0 else { throw AssistantError("另一个会话正在控制电脑。") }
        let asr = try NextingSpeech(python: python, script: script, model: root)
        speech = asr
        try await asr.open()
        try check()
        let board = try NextingPipe(binary, ["--nexting-board"])
        target = board
        let ready = try await board.request()
        try check()
        guard let pid = ready.pid, pid == board.child.processIdentifier, let window = ready.window else {
            throw AssistantError("无法确认测试窗口。")
        }
        try await Task.sleep(for: .milliseconds(300))
        try check()
        let device = try NextingWindowDevice(path: rt, pid: pid, window: window) { [weak self] in
            self?.run == session && board.child.isRunning
        }
        self.device = device
        try await device.open()
        try check()
        let loop = LiveLoop(device: device)
        loop.start(planner: nil, live: true, automatic: true)
        let voice = RealtimeConversation(loop: loop, backend: .local(NextingColorPlanner()), transcriber: asr)
        conversation = voice
        loop.onEnd = { [weak self, weak loop] in
            guard self?.run == session else { return }
            self?.stop(loop?.message ?? "会话已结束。")
        }
        loop.targetAvailable = { board.child.isRunning }
        loop.refreshAfterInput = { [weak loop, weak device] in
            guard let loop, let device else { throw CancellationError() }
            loop.ingest(try await device.sample())
        }
        // Window decorations and JPEG noise may change. Independently locate the
        // same unique color at the exact requested point in both observations.
        device.sameTarget = { point, old, current in
            for color in [NextingCommand.Color.blue, .red] {
                if try NextingColorPlanner.locate(color, in: old) == point {
                    return try NextingColorPlanner.locate(color, in: current) == point
                }
            }
            return false
        }
        device.onPost = { [weak self] t in self?.lastPost = t; self?.record("posted", t) }
        device.receipt = { [weak self] in
            let reply = try await board.request(timeout: 1)
            try self?.received(reply, session: session)
        }
        loop.ingest(try await device.sample())
        try check()
        voice.consent(audio: true)
        voice.calibrateMicrophone()
        until = CACurrentMediaTime() + 90
        watchdog = Task { [weak self, weak loop] in
            while let self, self.run == session, let loop {
                do { try await Task.sleep(for: .milliseconds(200)) } catch { return }
                guard self.run == session else { return }
                guard CACurrentMediaTime() < self.until, board.child.isRunning,
                      asr.worker.child.isRunning else { self.stop("已到时或本机服务已退出。"); return }
                if loop.phase == .ready, let t = loop.latest?.frame.capturedAt, t.duration(to: .now) > .seconds(8) {
                    do { loop.ingest(try await device.sample()) }
                    catch { if self.run == session { self.stop(error.localizedDescription) }; return }
                }
            }
        }
        try await verify(replayFiles)
    }

    private func verify(_ files: [String]) async throws {
        guard files.count == 2 else { throw AssistantError("需要两段测试语音。") }
        var filter = MicrophoneFilter()
        for (i,path) in files.enumerated() {
            var pcm = try Data(contentsOf: URL(fileURLWithPath: path))
            guard !pcm.isEmpty, pcm.count.isMultiple(of: 2), pcm.count <= 480000 else { throw AssistantError("测试音频无效。") }
            pcm.append(Data(repeating: 0, count: 19200))
            let start = ContinuousClock.now
            for pos in stride(from: 0, to: pcm.count-959, by: 960) {
                try await Task.sleep(until: start + .milliseconds((pos + 960) / 48), clock: .continuous)
                var chunk = Data(pcm[pos..<(pos+960)])
                filter.process(&chunk)
                try consume(chunk)
            }
            let end = ContinuousClock.now + .seconds(3)
            while clicks.count <= i && active && ContinuousClock.now < end {
                try await Task.sleep(for: .milliseconds(5))
            }
            guard active, clicks.count == i+1 else { throw AssistantError("没有收到预期的分步点击。\(status) \(info)") }
            if i == 0 {
                try await Task.sleep(for: .milliseconds(140))
                guard conversation?.loop.phase == .streaming else { throw AssistantError("旧任务未处于后续动作准备阶段。") }
                record("pending",CACurrentMediaTime())
            }
        }
        try await Task.sleep(for: .milliseconds(700))
        guard active, clicks.map({$0.0}) == ["blue","red"], changes.count == 2,
              clicks[0].1 < changes[1], changes[1] < clicks[1].1 else {
            throw AssistantError("改口后存在额外、错误或缺失的点击。")
        }
        print("PASS")
    }
}
