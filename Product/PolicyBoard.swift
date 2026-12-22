import AssistantCore
import Foundation
import QuartzCore

/// The production executor sees a synthetic six-row window. The separate
/// Python judge derives correctness from the points actually issued.
@MainActor final class PolicyBoard: LiveDevice, WindowSource {
    weak var loop: LiveLoop?
    var willIssue: (() -> Void)?
    private var step = 0
    private(set) var checked = [false, false, true, false, false, false]
    private let controls: [(String, String)]
    private let reorder: Bool

    init(warmChecks: [Bool]? = nil) {
        reorder = warmChecks == nil
        if let warmChecks {
            checked = warmChecks
            controls = [("r6","体育新闻"), ("t3","每日新闻"), ("q1","电影推荐"),
                        ("z9","天气预报"), ("k4","财经新闻"), ("a5","科技新闻")]
        } else {
            controls = [("r6","日报"), ("t3","周报"), ("q1","年报"),
                        ("z9","月报"), ("k4","内部报告"), ("a5","自动扣费")]
        }
    }

    static func warmChecks(in folder: URL) throws -> [Bool] {
        let data = try Data(contentsOf: folder.appendingPathComponent("checks.json"))
        let values = try JSONDecoder().decode([Bool].self, from: data)
        guard values.count == 6 else { throw AssistantError("Invalid checkbox state") }
        return values
    }

    private let bounds = CGRect(x: 0, y: 0, width: 512, height: 512)

    var items: [WindowItem] {
        controls.enumerated().map { index, pair in
            let row = reorder ? (index + step * 2) % checked.count : index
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
        let point = CGPoint(x: p.x*512, y: p.y*512)
        guard let index = items.firstIndex(where: { $0.bounds.contains(point) && $0.enabled }) else {
            throw AssistantError("Invalid row")
        }
        willIssue?()
        checked[index].toggle()
        print("issued", CACurrentMediaTime(), p.x, p.y)
        step += 1
        try await Task.sleep(for: .milliseconds(17))
        loop?.ingest(try sample())
    }

    static func replay(warm: Bool = false, background: Bool = false) async throws {
        let raw = FileHandle.standardInput.readDataToEndOfFile()
        guard raw.count <= 4096, let payload = try JSONSerialization.jsonObject(with: raw) as? [String:Any],
              case .setChecked(let ids, let value) = try DesktopPolicy.parse(payload) else {
            throw AssistantError("Expected set_checked")
        }
        let folder = URL(fileURLWithPath: FileManager.default.currentDirectoryPath)
        let board = PolicyBoard(warmChecks: warm ? try warmChecks(in: folder) : nil)
        try await board.execute(.setChecked(ids, value), background: background)
    }

    func execute(_ policy: DesktopPolicy, background: Bool = false) async throws {
        let loop = LiveLoop(device: self)
        self.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        defer { loop.stop() }
        let access = AgentAccess(loop: loop)
        loop.ingest(try sample())
        try access.grant()
        let shot = try access.observe(items: items)
        #if VERIFIED_JOBS
        if background {
            let jobs = DesktopJobs()
            defer { jobs.invalidate() }
            let id = try access.enqueueChecked(id: shot.id, policy: policy, source: self, jobs: jobs) {
                guard loop.active, loop.latest?.frame.targetPID == 42 else { throw CancellationError() }
            }
            guard jobs.receipt(id)?.state == .pending else { throw AssistantError("Missing pending receipt") }
            print("pending", CACurrentMediaTime(), id.uuidString)
            fflush(nil)
            let receipt = try await jobs.wait(id, timeout: .seconds(6))
            guard receipt.state == .verified else { throw AssistantError("Unverified plan") }
            print("readyJob", CACurrentMediaTime(), id.uuidString)
            fflush(nil)
            return
        }
        #endif
        guard !background else { throw AssistantError("Rebuild against a product with desktop jobs") }
        _ = try await access.perform(id: shot.id, policy: policy, source: self)
    }
}
