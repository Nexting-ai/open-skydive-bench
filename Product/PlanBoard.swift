import AssistantCore
import Foundation
import QuartzCore

/// Real plan executor and ticket lifetime, synthetic display and focus delay.
/// The device logs where the agent clicked. Only the Python judge knows the answer.
@MainActor final class PlanBoard: LiveDevice {
    struct Point: Decodable { let x, y: Double }
    weak var loop: LiveLoop?
    var count: UInt8 = 0
    var pixels = Array(repeating: UInt8(30), count: Scene.width * Scene.height)

    func frame() throws -> LiveSample {
        let frame = Frame(jpeg: Data([count]), bounds: CGRect(x: 0, y: 0, width: 512, height: 512), targetPID: 42)
        return LiveSample(frame: frame, scene: try Scene(pixels))
    }

    func performLive(_ action: Action, on frame: Frame, validate: @escaping @MainActor () throws -> Void) async throws {
        guard case .click(let point) = action else { throw AssistantError("Only clicks are supported.") }
        try await Task.sleep(for: .milliseconds(30))
        try validate()
        print("issued", CACurrentMediaTime(), point.x, point.y)
        count += 1
        let x = min(Int(point.x * Double(Scene.width)), Scene.width-1)
        let y = min(Int(point.y * Double(Scene.height)), Scene.height-1)
        // Simulate a local highlight and the next refresh at ~60 Hz.
        for i in max(0,x-3)...min(x+3,Scene.width-1) { pixels[y * Scene.width + i] = 200 }
        try await Task.sleep(for: .milliseconds(17))
        loop?.ingest(try self.frame())
    }

    static func replay() async throws {
        let raw = FileHandle.standardInput.readDataToEndOfFile()
        guard raw.count <= 4096 else { throw AssistantError("Oversized plan") }
        let points = try JSONDecoder().decode([Point].self, from: raw).map { try Position(x: $0.x, y: $0.y) }
        guard points.count == 3, let first = points.first else { throw AssistantError("Expected three clicks") }
        let board = PlanBoard()
        let loop = LiveLoop(device: board)
        board.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        defer { loop.stop() }
        let access = AgentAccess(loop: loop)
        loop.ingest(try board.frame())
        try access.grant()
        let shot = try access.observe()
        _ = try await access.perform(id: shot.id, action: .click(first), following: Array(points.dropFirst()))
    }
}
