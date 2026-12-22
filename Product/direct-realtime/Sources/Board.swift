import AssistantCore
import CoreGraphics
import Foundation
import ImageIO
import UniformTypeIdentifiers

/// An in-memory visual target. Coordinates are fractions from the upper left.
enum Board {
    private static let side = 320
    private static let bounds = CGRect(x: 0, y: 0, width: side, height: side)
    private static let radius = 0.15
    private static let centers: [String: (x: Double, y: Double)] = [
        "left": (0.2, 0.5), "right": (0.8, 0.5), "up": (0.5, 0.2), "down": (0.5, 0.8)
    ]

    static func next(excluding previous: String?) -> String {
        // Always at least three choices. randomElement uses system entropy.
        centers.keys.filter { $0 != previous }.randomElement()!
    }

    static func key(x: Double, y: Double) -> String? {
        centers.first { _, center in
            let dx = x - center.x, dy = y - center.y
            return dx * dx + dy * dy <= radius * radius
        }?.key
    }

    private static func bitmap() throws -> CGContext {
        guard let context = CGContext(data: nil, width: side, height: side, bitsPerComponent: 8,
                                      bytesPerRow: side * 4, space: CGColorSpaceCreateDeviceRGB(),
                                      bitmapInfo: CGBitmapInfo.byteOrder32Big.rawValue |
                                          CGImageAlphaInfo.noneSkipLast.rawValue) else {
            throw AssistantError("Cannot allocate board bitmap")
        }
        return context
    }

    static func sample(_ key: String) throws -> LiveSample {
        guard let center = centers[key] else { throw AssistantError("Unknown target") }
        let context = try bitmap()
        context.setFillColor(red: 1, green: 1, blue: 1, alpha: 1)
        context.fill(bounds)
        context.setFillColor(red: 1, green: 0, blue: 0, alpha: 1)
        // Only drawing uses Quartz's bottom-left origin. Raster rows start at the top.
        let s = Double(side)
        context.fillEllipse(in: CGRect(x: (center.x - radius) * s, y: (1 - center.y - radius) * s,
                                       width: 2 * radius * s, height: 2 * radius * s))

        let bytes = NSMutableData()
        guard let image = context.makeImage(),
              let dest = CGImageDestinationCreateWithData(bytes, UTType.jpeg.identifier as CFString, 1, nil),
              let gray = CGContext(data: nil, width: Scene.width, height: Scene.height, bitsPerComponent: 8,
                                   bytesPerRow: Scene.width, space: CGColorSpaceCreateDeviceGray(),
                                   bitmapInfo: CGImageAlphaInfo.none.rawValue),
              let data = gray.data else { throw AssistantError("Cannot render target") }
        CGImageDestinationAddImage(dest, image, [kCGImageDestinationLossyCompressionQuality: 0.9] as CFDictionary)
        guard CGImageDestinationFinalize(dest) else { throw AssistantError("Cannot encode target") }
        gray.draw(image, in: CGRect(x: 0, y: 0, width: Scene.width, height: Scene.height))
        let pixels = UnsafeBufferPointer(start: data.assumingMemoryBound(to: UInt8.self),
                                         count: Scene.width * Scene.height)
        let scene = try withExtendedLifetime(gray) { try Scene(Array(pixels)) }
        let frame = Frame(jpeg: bytes as Data, bounds: bounds, targetPID: getpid(), targetName: "Memory board")
        return LiveSample(frame: frame, scene: scene)
    }

    /// Loopback only. This reads the transmitted JPEG without any target metadata.
    static func decode(_ jpeg: Data) throws -> (x: Double, y: Double) {
        let context = try bitmap()
        guard let source = CGImageSourceCreateWithData(jpeg as CFData, nil),
              CGImageSourceGetType(source) == UTType.jpeg.identifier as CFString,
              CGImageSourceGetStatus(source) == .statusComplete,
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil),
              image.width == side, image.height == side, let data = context.data else {
            throw AssistantError("Invalid board JPEG")
        }
        context.draw(image, in: bounds)
        let rgb = data.assumingMemoryBound(to: UInt8.self)
        var x = 0, y = 0, count = 0
        withExtendedLifetime(context) {
            for i in 0..<(side * side) {
                let p = i * 4
                guard rgb[p] > 180, rgb[p + 1] < 90, rgb[p + 2] < 90 else { continue }
                x += i % side
                y += i / side
                count += 1
            }
        }
        guard count > 0 else { throw AssistantError("Missing red target") }
        return ((Double(x) / Double(count) + 0.5) / Double(side),
                (Double(y) / Double(count) + 0.5) / Double(side))
    }
}
