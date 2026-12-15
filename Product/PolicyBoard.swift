import AssistantCore
import Foundation
import QuartzCore

/// The production executor sees a synthetic six-row window. The separate
/// Python judge derives correctness from the points actually issued.
@MainActor final class PolicyBoard: LiveDevice, WindowSource {
    weak var loop: LiveLoop?
    private var step = 0
    private var checked = [false, false, true, false, false, false]
    private static let controls = [("r6","日报"), ("t3","周报"), ("q1","年报"),
                                   ("z9","月报"), ("k4","内部报告"), ("a5","自动扣费")]
    private let bounds = CGRect(x: 0, y: 0, width: 512, height: 512)

    var items: [WindowItem] {
        Self.controls.enumerated().map { index, pair in
            let row = (index + step * 2) % checked.count
            return WindowItem(id: pair.0, role: "checkbox", label: pair.1, checked: checked[index],
                              enabled: index != 4, bounds: CGRect(x: 48, y: 48 + 72 * row, width: 32, height: 32))
        }
    }
    func snapshot(bounds: CGRect) -> [WindowItem] { items }

    func verify(_ id: String, at point: CGPoint) throws {
        guard items.contains(where: { $0.enabled && $0.id == id && $0.bounds.contains(point) }) else {
            throw AssistantError("Stale row")
        }
    }

    func sample() throws -> LiveSample {
        let frame = Frame(jpeg: Data([UInt8(step)]), bounds: bounds, targetPID: 42)
        return LiveSample(frame: frame, scene: try Scene(Array(repeating: UInt8(step*30), count: Scene.width*Scene.height)))
    }

    func performLive(_ action: Action, on frame: Frame, validate: @escaping @MainActor () throws -> Void) async throws {
        guard case .click(let p) = action else { throw AssistantError("Expected click") }
        try await Task.sleep(for: .milliseconds(30))
        try validate()
        print("issued", CACurrentMediaTime(), p.x, p.y)
        let point = CGPoint(x: p.x*512, y: p.y*512)
        guard let index = items.firstIndex(where: { $0.bounds.contains(point) && $0.enabled }) else {
            throw AssistantError("Invalid row")
        }
        checked[index].toggle()
        step += 1
        try await Task.sleep(for: .milliseconds(17))
        loop?.ingest(try sample())
    }

    static func replay() async throws {
        let raw = FileHandle.standardInput.readDataToEndOfFile()
        guard raw.count <= 4096, let payload = try JSONSerialization.jsonObject(with: raw) as? [String:Any],
              case .setChecked(let ids, let value) = try DesktopPolicy.parse(payload) else {
            throw AssistantError("Expected set_checked")
        }
        let board = PolicyBoard()
        let loop = LiveLoop(device: board)
        board.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        defer { loop.stop() }
        let access = AgentAccess(loop: loop)
        loop.ingest(try board.sample())
        try access.grant()
        let shot = try access.observe(items: board.items)
        _ = try await access.perform(id: shot.id, policy: .setChecked(ids, value), source: board)
    }
}
