import AppKit
import AssistantCore
import AVFoundation

/// Feed the recognizer incrementally, but a final transcript alone can issue a command.
final class NextingSpeech: SpeechTranscribing {
    let worker: NextingPipe
    init(python: String, script: String, model: String) throws {
        worker = try NextingPipe(python, ["-I", "-B", "-u", script, model])
    }
    func open() async throws {
        guard try await worker.request(timeout: 15).ready == true else { throw AssistantError("离线语音未就绪。") }
    }
    func push(_ data: Data, start: Bool) throws {
        var length = Int32(data.count).littleEndian
        var packet = start ? Data(repeating: 255, count: 4) : Data()
        withUnsafeBytes(of: &length) { packet.append(contentsOf: $0) }
        packet.append(data)
        try worker.sendAudio(packet)
    }
    func transcribe(_ pcm: Data) async throws -> String {
        let result = try await worker.request(Data(repeating: 0, count: 4))
        try Task.checkCancellation()
        guard let phrase = result.text, let command = NextingCommand(phrase) else { return "" }
        return command == .stop ? "停止" : phrase
    }
}

/// Local, deterministic planner used only for the isolated two-color exercise.
actor NextingColorPlanner: OmniInference {
    private var remaining = 0
    func reply(jpeg: Data, pcm: Data?, text: String?, history: [String],
               onDelta: @escaping @Sendable (String) async -> Void) async throws -> Action {
        guard let text, case .click(let color, let multiple) = NextingCommand(text) else {
            return .done("未匹配口令。")
        }
        if history.last?.hasPrefix("Host feedback for the original instruction") == true {
            guard remaining > 0 else { return .done("已完成点击。") }
            // Leave time to change direction between successive actions.
            try await Task.sleep(for: .milliseconds(450))
            remaining -= 1
        } else {
            remaining = multiple ? 3 : 0
        }
        try Task.checkCancellation()
        return .click(try Self.locate(color, in: jpeg))
    }

    static func locate(_ color: NextingCommand.Color, in jpeg: Data) throws -> Position {
        guard let source = CGImageSourceCreateWithData(jpeg as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw AssistantError("无法读取目标画面。") }
        let w = image.width, h = image.height
        guard w <= 4096, h <= 4096, let ctx = CGContext(data: nil, width: w, height: h,
            bitsPerComponent: 8, bytesPerRow: w * 4, space: CGColorSpaceCreateDeviceRGB(),
            bitmapInfo: CGImageAlphaInfo.premultipliedLast.rawValue | CGBitmapInfo.byteOrder32Big.rawValue),
            let pixels = ctx.data?.assumingMemoryBound(to: UInt8.self) else { throw AssistantError("无法检查颜色。") }
        ctx.draw(image, in: CGRect(x: 0, y: 0, width: w, height: h))
        var left = w, right = -1, top = h, bottom = -1, total = 0
        for y in stride(from: 0, to: h, by: 2) {
            for x in stride(from: 0, to: w, by: 2) {
                let i = 4 * (y * w + x)
                let r = pixels[i], g = pixels[i+1], b = pixels[i+2]
                if color == .blue ? b > 205 && r < 85 && g > 85 && g < 190 : r > 205 && g < 100 && b < 105 {
                    total += 1
                    left = min(x,left); right = max(x,right); top = min(y,top); bottom = max(y,bottom)
                }
            }
        }
        guard total > 100, 4 * total > (right - left + 2) * (bottom - top + 2) * 8 / 10,
              abs((right-left) - (bottom-top)) <= 6 else { throw AssistantError("没有唯一的目标方块。") }
        return try Position(x: Double(left + right) / (2 * Double(w)), y: Double(top + bottom) / (2 * Double(h)))
    }
}

/// The target is a separate app process. It never sends its layout or the expected result.
@MainActor private final class NextingTile: NSButton {
    var press: ((NSEvent) -> Void)?
    override func mouseDown(with event: NSEvent) { press?(event) }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func draw(_ dirtyRect: NSRect) {}
}

@MainActor final class NextingBoard: NSView {
    private var grid = false
    private var seed: UInt64 = 14723
    private var current = -1
    private var submitted: Double?

    private func advance() {
        let old = current
        repeat {
            seed = seed &* 6364136223846793005 &+ 1442695040888963407
            current = Int(seed >> 32) % 256
        } while current == old
        submitted = nil
        needsDisplay = true
    }

    private var positions = Array(0..<16).shuffled()
    private var blue = 0, red = 1
    private func tile(_ i: Int) -> CGRect {
        if grid {
            return CGRect(x: (i % 16)*32+2, y: (15-i/16)*32, width: 30, height: 30)
        }
        let n = positions[i]
        return CGRect(x: (n % 4)*80+14, y: (n / 4)*80+14, width: 52, height: 52)
    }
    override func draw(_ dirtyRect: NSRect) {
        NSColor(srgbRed: 0.07, green: 0.10, blue: 0.16, alpha: 1).setFill()
        bounds.fill()
        NSColor(srgbRed: 0.06, green: 0.54, blue: 1, alpha: 1).setFill()
        if grid {
            for i in 0..<256 {
                NSColor(srgbRed:0.21,green:0.26,blue:0.35,alpha:1).setFill()
                tile(i).insetBy(dx:-2,dy:-2).fill()
                (i == current ? NSColor(srgbRed:0.085,green:0.54,blue:1,alpha:1) :
                                NSColor(srgbRed:0.06,green:0.10,blue:0.15,alpha:1)).setFill()
                tile(i).fill()
            }
            if submitted == nil { submitted = CACurrentMediaTime() }
            return
        }
        tile(blue).fill()
        NSColor(srgbRed: 1, green: 0.24, blue: 0.26, alpha: 1).setFill()
        tile(red).fill()
    }
    override func acceptsFirstMouse(for event: NSEvent?) -> Bool { true }
    override func mouseDown(with event: NSEvent) {
        let t = CACurrentMediaTime()
        let p = convert(event.locationInWindow, from: nil)
        if grid {
            let ok = tile(current).contains(p) && submitted != nil
            let result: [String:Any] = ["hit":ok ? "blue" : "miss", "time":t,
                                       "submitted":submitted ?? 0, "cell":current]
            if ok { advance() }
            if let data = try? JSONSerialization.data(withJSONObject:result) {
                FileHandle.standardOutput.write(data + Data([10]))
            }
            return
        }
        let hit: String
        if tile(blue).contains(p) { hit = "blue"; blue = (blue+2) % 16 }
        else if tile(red).contains(p) { hit = "red"; red = (red+2) % 16 }
        else { hit = "miss" }
        needsDisplay = true
        FileHandle.standardOutput.write(Data("{\"hit\":\"\(hit)\",\"time\":\(t)}\n".utf8))
    }
    static func run(grid: Bool = false) {
        let app = NSApplication.shared
        app.setActivationPolicy(.regular)
        let side: CGFloat = grid ? 512 : 320
        let window = NSWindow(contentRect: NSRect(x: 0,y: 0,width: side,height: side),
                              styleMask: [.titled], backing: .buffered, defer: false)
        window.title = "OpenSkydive · 语音测试"
        let board = NextingBoard(frame: NSRect(x: 0,y: 0,width: side,height: side))
        board.grid = grid
        if grid { board.advance() }
        window.contentView = board
        for index in 0..<(grid ? 256 : 16) {
            let tile = NextingTile(frame: NSRect(x: index % 4 * 80, y: index / 4 * 80, width: 80, height: 80))
            if grid { tile.frame = board.tile(index) }
            tile.isTransparent = true
            tile.isBordered = false
            tile.press = { [weak board] event in board?.mouseDown(with: event) }
            board.addSubview(tile)
        }
        window.level = .floating
        if let screen = NSScreen.main {
            window.setFrameTopLeftPoint(NSPoint(x: screen.visibleFrame.minX + 20, y: screen.visibleFrame.maxY - 40))
        }
        DispatchQueue.main.async {
            window.orderFrontRegardless()
            FileHandle.standardOutput.write(Data("{\"window\":\(window.windowNumber),\"pid\":\(getpid())}\n".utf8))
        }
        DispatchQueue.global().async {
            _ = readLine()
            DispatchQueue.main.async { NSApp.terminate(nil) }
        }
        withExtendedLifetime(window) { app.run() }
    }
}
