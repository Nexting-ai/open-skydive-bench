import AssistantCore
import Foundation
import ImageIO

/// One template per sequence. Only synthetic image bytes follow the initial selection.
enum TrackingProbe {
    private struct Frame: Decodable {
        let png: Data
        let region: [Double]?
    }

    private struct Decision: Encodable {
        let ms: Double
        let x, y: Double?
        let stop: String?
    }

    static func run() throws {
        var tracker: VisualTracker?
        while let line = readLine() {
            try autoreleasepool {
                let frame = try JSONDecoder().decode(Frame.self, from: Data(line.utf8))
                guard let source = CGImageSourceCreateWithData(frame.png as CFData, nil),
                      let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else {
                    throw AssistantError("Invalid synthetic frame")
                }
                let jpeg = try CaptureEncoder.encode(image).0
                if let box = frame.region {
                    guard box.count == 4 else { throw AssistantError("Invalid template rectangle") }
                    let region = CGRect(x: box[0], y: box[1], width: box[2], height: box[3])
                    tracker = try VisualTracker(jpeg: jpeg, region: region)
                    return
                }
                guard let current = tracker else { throw AssistantError("Missing initial selection") }

                // Measure only the production JPEG-to-position call, including refusals.
                let start = DispatchTime.now().uptimeNanoseconds
                let decision: Decision
                do {
                    let point = try current.locate(in: jpeg)
                    let elapsed = DispatchTime.now().uptimeNanoseconds - start
                    decision = Decision(ms: Double(elapsed) / 1e6, x: point.x, y: point.y, stop: nil)
                } catch let error as AssistantError {
                    let elapsed = DispatchTime.now().uptimeNanoseconds - start
                    decision = Decision(ms: Double(elapsed) / 1e6, x: nil, y: nil, stop: error.localizedDescription)
                }
                print(String(decoding: try JSONEncoder().encode(decision), as: UTF8.self))
            }
        }
    }
}
