import AssistantCore
import AppKit
import Darwin

/// One line per response. Only the serial I/O queue reads the pipe or touches buffered bytes.
final class NextingPipe: @unchecked Sendable {
    struct Reply: Decodable, Sendable {
        let ready, posted: Bool?
        let width, height, window: Int?
        let pid: Int32?
        let frameID, error, text, hit: String?
        let jpeg: Data?
        let time, submitted: Double?
        let cell: Int?
    }
    let child = Process()
    private let queue = DispatchQueue(label: "org.openskydive.nexting.io", qos: .userInitiated)
    private let input = Pipe(), output = Pipe()
    private var buffered = Data()

    init(_ exe: String, _ args: [String]) throws {
        guard exe.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: exe) else {
            throw AssistantError("找不到本机执行程序，请检查配置。")
        }
        child.executableURL = URL(fileURLWithPath: exe)
        child.arguments = args
        child.environment = ProcessInfo.processInfo.environment.filter {
            ["HOME", "LANG", "PATH", "TMPDIR", "__CF_USER_TEXT_ENCODING"].contains($0.key)
        }
        child.standardInput = input
        child.standardOutput = output
        try child.run()
        _ = fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1)
    }

    func close() {
        if child.isRunning { child.terminate() }
    }

    deinit { close() }

    private func readReply(timeout: Double) throws -> Reply {
        let end = CACurrentMediaTime() + timeout
        while true {
            if let n = buffered.firstIndex(of: 10) {
                let line = buffered[..<n]
                buffered.removeSubrange(...n)
                let reply = try JSONDecoder().decode(Reply.self, from: line)
                if let reason = reply.error { throw AssistantError("Nexting 已停止（\(reason)）。请检查接管或窗口变化。") }
                return reply
            }
            var fd = pollfd(fd: output.fileHandleForReading.fileDescriptor, events: Int16(POLLIN), revents: 0)
            let ms = Int32(max(0, end - CACurrentMediaTime()) * 1000)
            guard ms > 0, poll(&fd, 1, ms) > 0 else {
                throw AssistantError("本机服务超时。")
            }
            // FileHandle.read(upToCount:) may wait for the entire buffer on macOS pipes.
            var bytes = [UInt8](repeating: 0, count: 65536)
            let count = Darwin.read(fd.fd, &bytes, bytes.count)
            guard count > 0, buffered.count + count <= 16_777_216 else {
                throw AssistantError("本机服务超时或已停止。")
            }
            buffered.append(contentsOf: bytes.prefix(count))
        }
    }

    func request(_ bytes: Data = Data(), timeout: Double = 4) async throws -> Reply {
        try Task.checkCancellation()
        return try await withCheckedThrowingContinuation { continuation in
            queue.async { [self] in
                do {
                    if !bytes.isEmpty { try input.fileHandleForWriting.write(contentsOf: bytes) }
                    continuation.resume(returning: try readReply(timeout: timeout))
                } catch {
                    close()
                    continuation.resume(throwing: error)
                }
            }
        }
    }

    // Commit a small click message synchronously on the same actor as the final authorization check.
    @MainActor func commit(_ bytes: Data) throws {
        try Task.checkCancellation()
        guard child.isRunning, bytes.count < 512 else { throw AssistantError("执行服务不可用。") }
        try input.fileHandleForWriting.write(contentsOf: bytes)
    }

    private let slots = DispatchSemaphore(value: 20)
    func sendAudio(_ bytes: Data) throws {
        guard child.isRunning, slots.wait(timeout: .now()) == .success else {
            throw AssistantError("语音识别积压或已退出，已停止。")
        }
        queue.async { [self] in
            defer { slots.signal() }
            do { try input.fileHandleForWriting.write(contentsOf: bytes) }
            catch { close() }
        }
    }
}

/// Window-only fast path. Never falls back to a global click. Bind to a trusted target.
@MainActor final class NextingWindowDevice: LiveDevice {
    private let bridge: NextingPipe
    private let pid: Int32
    private let window: Int
    private let valid: () -> Bool
    private var busy = false
    var onPost: ((Double) -> Void)?
    var sameTarget: ((Position, Data, Data) throws -> Bool)?
    var receipt: (() async throws -> Void)?

    init(path: String, pid: Int32, window: Int, valid: @escaping () -> Bool) throws {
        guard pid > 0, window > 0, valid() else { throw AssistantError("未绑定窗口。") }
        self.pid = pid
        self.window = window
        self.valid = valid
        bridge = try NextingPipe(path, [String(pid), String(window)])
    }

    func open() async throws {
        guard try await bridge.request().ready == true else { throw AssistantError("Nexting 启动失败。") }
    }

    func close() { bridge.close() }

    private func observe() async throws -> (LiveSample, String) {
        guard valid() else { throw AssistantError("目标窗口已关闭。") }
        let t = ContinuousClock.now
        let r = try await bridge.request(Data("{\"op\":\"observe\"}\n".utf8))
        try Task.checkCancellation()
        guard let data = r.jpeg, let id = r.frameID, UUID(uuidString: id) != nil,
              let w = r.width, let h = r.height, w > 0, h > 0,
              let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
              image.width == w, image.height == h else { throw AssistantError("无效窗口画面。") }
        let frame = Frame(jpeg: data, bounds: CGRect(x: 0, y: 0, width: w, height: h),
                          displayID: UInt32(window), targetPID: pid, targetName: "Nexting 窗口", capturedAt: t)
        return (LiveSample(frame: frame, scene: try CaptureEncoder.encode(image).1), id)
    }

    func sample() async throws -> LiveSample {
        guard !busy else { throw AssistantError("窗口忙。") }
        busy = true
        defer { busy = false }
        return try await observe().0
    }

    func performLive(_ action: Action, on frame: Frame, validate: @escaping @MainActor () throws -> Void) async throws {
        guard !busy, case .click(let point) = action, frame.targetPID == pid, frame.displayID == UInt32(window)
        else { throw AssistantError("快速通道仅允许已绑定窗口的单击。") }
        busy = true
        defer { busy = false }
        try validate()
        try frame.requireFresh()
        let (fresh, ticket) = try await observe()
        let same = try sameTarget?(point, frame.jpeg, fresh.frame.jpeg) ?? (fresh.frame.jpeg == frame.jpeg)
        guard frame.bounds == fresh.frame.bounds, same, valid() else {
            throw AssistantError("窗口画面变化，已取消旧点击。")
        }
        let p = try point.point(in: frame.bounds)
        let data = try JSONSerialization.data(withJSONObject: ["op":"click", "frameID":ticket,
                                                                "x":Int(p.x),"y":Int(p.y)] as [String:Any]) + Data([10])
        try frame.requireFresh()
        try validate()
        try bridge.commit(data)
        onPost?(CACurrentMediaTime())
        guard try await bridge.request().posted == true else { throw AssistantError("没有投递点击。") }
        try await receipt?()
    }
}
