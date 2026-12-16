import AssistantCore
import AVFoundation
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// The picture stays the same for every trial. Only the sound identifies the requested target.
enum VoiceBoard {
    // Foundation may return the per-user Darwin temp even with TMPDIR set.
    static var temporaryRoot: URL {
        if let path = ProcessInfo.processInfo.environment["TMPDIR"], path.hasPrefix("/") {
            return URL(fileURLWithPath: path, isDirectory: true).resolvingSymlinksInPath()
        }
        return FileManager.default.temporaryDirectory.resolvingSymlinksInPath()
    }

    static func sample() throws -> LiveSample {
        let side = 320
        let bounds = CGRect(x: 0, y: 0, width: side, height: side)
        guard let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8,
                                      bytesPerRow: side * 4, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGImageAlphaInfo.noneSkipLast.rawValue) else {
            throw AssistantError("Cannot allocate voice board")
        }
        context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
        context.fill(bounds)
        context.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
        // Same four centers and 0.15 radius as Board, in a symmetric pattern.
        for (x, y) in [(64, 160), (256, 160), (160, 64), (160, 256)] {
            context.fillEllipse(in: CGRect(x: x - 48, y: y - 48, width: 96, height: 96))
        }

        let jpeg = NSMutableData()
        guard let image = context.makeImage(),
              let encoder = CGImageDestinationCreateWithData(jpeg, UTType.jpeg.identifier as CFString, 1, nil),
              let gray = CGContext(data: nil, width: Scene.width, height: Scene.height, bitsPerComponent: 8,
                                   bytesPerRow: Scene.width, space: CGColorSpaceCreateDeviceGray(),
                                   bitmapInfo: CGImageAlphaInfo.none.rawValue),
              let data = gray.data else { throw AssistantError("Cannot render voice board") }
        CGImageDestinationAddImage(encoder, image, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
        guard CGImageDestinationFinalize(encoder) else { throw AssistantError("Cannot encode voice board") }
        gray.draw(image, in: CGRect(x: 0, y: 0, width: Scene.width, height: Scene.height))
        let pixels = UnsafeBufferPointer(start: data.assumingMemoryBound(to: UInt8.self),
                                         count: Scene.width * Scene.height)
        let scene = try withExtendedLifetime(gray) { try Scene(Array(pixels)) }
        let frame = Frame(jpeg: jpeg as Data, bounds: bounds, targetPID: getpid(), targetName: "Memory voice board")
        return LiveSample(frame: frame, scene: scene)
    }

    /// Prepare clips before starting the clock. Never send the phrase itself to the model.
    static func clip(_ direction: String) throws -> Data {
        let names = ["left": "左", "right": "右", "up": "上", "down": "下"]
        guard let name = names[direction] else { throw AssistantError("Unknown voice direction") }
        return try synthesize("点击\(name)面的圆圈。")
    }

    static func stopClip() throws -> Data { try synthesize("停止。") }

    private static func synthesize(_ phrase: String) throws -> Data {
        let files = FileManager.default
        let directory = temporaryRoot.appendingPathComponent(UUID().uuidString, isDirectory: true)
        try files.createDirectory(at: directory, withIntermediateDirectories: false,
                                  attributes: [.posixPermissions: 0o700])
        defer { try? files.removeItem(at: directory) }
        let url = directory.appendingPathComponent("command.wav")
        let task = Process()
        task.executableURL = URL(fileURLWithPath: "/usr/bin/say")
        task.arguments = ["-v", "Tingting", "-r", "175", "-o", url.path, "--file-format=WAVE",
                          "--data-format=LEI16@24000", "--channels=1", phrase]
        task.environment = ["TMPDIR": directory.path]
        task.standardInput = FileHandle.nullDevice
        task.standardOutput = FileHandle.nullDevice
        try task.run()
        task.waitUntilExit()
        guard task.terminationReason == .exit, task.terminationStatus == 0 else {
            throw AssistantError("Cannot synthesize voice clip with Tingting")
        }

        let audio = try AVAudioFile(forReading: url, commonFormat: .pcmFormatInt16, interleaved: false)
        guard audio.processingFormat.sampleRate == 24_000, audio.processingFormat.channelCount == 1,
              audio.length > 0, audio.length <= 240_000,
              let buffer = AVAudioPCMBuffer(pcmFormat: audio.processingFormat, frameCapacity: 4096) else {
            throw AssistantError("Expected a short mono 24 kHz voice clip")
        }
        var samples = [Int16]()
        let count = Int(audio.length)
        samples.reserveCapacity(count)
        while samples.count < count {
            let request = min(buffer.frameCapacity, AVAudioFrameCount(count - samples.count))
            try audio.read(into: buffer, frameCount: request)
            guard buffer.frameLength > 0, let channel = buffer.int16ChannelData?[0] else {
                throw AssistantError("Incomplete voice clip")
            }
            withExtendedLifetime(buffer) {
                samples.append(contentsOf: UnsafeBufferPointer(start: channel, count: Int(buffer.frameLength)))
            }
        }

        // 480 mono samples per 20 ms packet. Keep internal pauses and pad a partial final packet.
        let size = 480
        samples.append(contentsOf: repeatElement(0, count: (size - samples.count % size) % size))
        var first: Int?
        var end = 0
        for offset in stride(from: 0, to: samples.count, by: size) {
            let energy = samples[offset..<(offset + size)].reduce(Int64(0)) { $0 + Int64($1) * Int64($1) }
            if energy >= Int64(size) * 200 * 200 {
                if first == nil { first = offset }
                end = offset + size
            }
        }
        guard let first else { throw AssistantError("Silent voice clip") }
        return samples[first..<end].map { $0.littleEndian }.withUnsafeBytes { Data($0) }
    }
}
