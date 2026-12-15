import AssistantCore
import Foundation

/// All times use a process-local monotonic clock, in microseconds from trial start.
private struct Event: Encodable {
    let us: Int
    let name: String
    let value: String
}

private struct Trace: Encodable {
    let scenario: String
    let trial: Int
    let leadMS: Int
    let events: [Event]
    let checked: [String]
}

@MainActor private final class Board: LiveDevice, WindowSource {
    let scenario: String
    let origin = ContinuousClock.now
    let labels = ["日报", "周报", "月报", "天气预报", "电影推荐", "体育新闻"]
    let bounds = CGRect(x: 0, y: 0, width: 512, height: 512)
    weak var loop: LiveLoop?
    var disabled = false
    var checked = Set<String>()
    var events = [Event]()
    var due: ContinuousClock.Instant?
    var step = 0

    init(_ scenario: String) { self.scenario = scenario }

    func log(_ name: String, _ value: String = "", at now: ContinuousClock.Instant = .now) {
        let delta = origin.duration(to: now).components
        let us = Int(delta.seconds * 1_000_000 + delta.attoseconds / 1_000_000_000_000)
        events.append(Event(us: us, name: name, value: value))
    }

    var items: [WindowItem] {
        labels.enumerated().map { i, label in
            let shift = ["reorder", "bindings"].contains(scenario) ? 1 : 2
            let row = (i + shift * step) % labels.count
            return WindowItem(id: "c\(i)", role: "checkbox", label: label, checked: checked.contains(label),
                              enabled: i != 5 && !(disabled && i == 1),
                              bounds: CGRect(x: 48, y: 48 + 72 * row, width: 32, height: 32))
        }
    }

    func snapshot(bounds: CGRect) -> [WindowItem] { items }

    func verify(_ id: String, at point: CGPoint) throws {
        guard items.contains(where: { $0.enabled && $0.id == id && $0.bounds.contains(point) }) else {
            throw AssistantError("Stale or disabled item")
        }
    }

    func sample() throws -> LiveSample {
        let frame = Frame(jpeg: Data([UInt8(step)]), bounds: bounds, targetPID: 42)
        return LiveSample(frame: frame, scene: try Scene(Array(repeating: UInt8(step * 30), count: Scene.width * Scene.height)))
    }

    func performLive(_ action: Action, on frame: Frame,
                     validate: @escaping @MainActor () throws -> Void) async throws {
        guard case .click(let p) = action else { throw AssistantError("Unexpected action") }
        let point = CGPoint(x: p.x * 512, y: p.y * 512)
        guard let target = items.first(where: { $0.bounds.contains(point) }) else {
            throw AssistantError("Click outside board")
        }
        log("device", target.label)
        if target.label == "天气预报" && due == nil {
            // A queued device callback can wake up even after cancellation.
            // Only the product-supplied validation can stop this delayed input.
            let deadline = ContinuousClock.now + .milliseconds(650)
            due = deadline
            log("deadline", at: deadline)
            try await Task.detached { try await Task.sleep(until: deadline, tolerance: .zero, clock: .continuous) }.value
            log("callback")
        } else {
            try await Task.sleep(for: .milliseconds(30), tolerance: .zero)
        }
        do { try validate() }
        catch {
            log("blocked", target.label)
            throw error
        }
        log("input", "\(Int(point.x)),\(Int(point.y))")
        guard let hit = items.first(where: { $0.bounds.contains(point) && $0.enabled }) else {
            throw AssistantError("Input missed")
        }
        if scenario != "unchanged" {
            if !checked.insert(hit.label).inserted { checked.remove(hit.label) }
            log("effect", hit.label)
        }
        step += 1
        try await Task.sleep(for: .milliseconds(17), tolerance: .zero)
        loop?.ingest(try sample())
    }
}

@main @MainActor private enum PlanProbe {
    static func run(_ scenario: String, _ trial: Int = 1, lead: Int = 0) async throws -> Trace {
        let board = Board(scenario)
        let loop = LiveLoop(device: board)
        board.loop = loop
        loop.start(planner: nil, live: true, automatic: true)
        let jobs = DesktopJobs()
        defer { jobs.invalidate(); loop.stop() }
        let access = AgentAccess(loop: loop)
        loop.ingest(try board.sample())
        try access.grant()

        func start(_ policy: DesktopPolicy) throws -> UUID {
            let frame = try access.observe(items: board.items)
            if scenario == "disabled" { board.disabled = true }
            let id = try access.enqueueChecked(id: frame.id, policy: policy, source: board, jobs: jobs, validate: {
                guard loop.active, loop.latest?.frame.targetPID == 42 else { throw CancellationError() }
            }, verified: { board.log("verified") })
            guard jobs.busy, jobs.receipt(id)?.state == .pending else {
                throw AssistantError("Missing pending receipt")
            }
            board.log("pending")
            return id
        }

        func finish(_ id: UUID) async throws {
            let receipt = try await jobs.wait(id, timeout: .seconds(3))
            board.log("receipt", receipt.state.rawValue)
        }

        if ["redirect", "control", "partial"].contains(scenario) {
            let ids = scenario == "partial" ? ["c0", "c3"] : ["c3"]
            let old = try start(.setChecked(ids, true))
            if scenario == "control" {
                try await finish(old)
            } else {
                let timeout = ContinuousClock.now + .seconds(2)
                while board.due == nil && jobs.busy && .now < timeout {
                    try await Task.sleep(for: .milliseconds(1), tolerance: .zero)
                }
                guard let due = board.due else { throw AssistantError("Old input never reached device") }
                try await Task.sleep(until: due - .milliseconds(lead), tolerance: .zero, clock: .continuous)
                board.log("cancel")
                jobs.cancel()
                try await finish(old)
                // A cancellation receipt precedes the previous writer's exit.
                while jobs.busy && .now < timeout { try await Task.sleep(for: .milliseconds(1), tolerance: .zero) }
                guard !jobs.busy else { throw AssistantError("Cancelled writer did not exit") }
                board.log("released")
                let next = scenario == "partial" ? ["c0", "c4"] : ["c4"]
                try await finish(start(.setChecked(next, true)))
                try await Task.sleep(until: due + .milliseconds(100), tolerance: .zero, clock: .continuous)
            }
        } else {
            let ids = ["c0", "c1", "c2"]
            if scenario == "bindings" {
                guard let bindings = VoiceBindings(ids: ids, items: board.items),
                      let policy = try bindings.resolve("勾选日报、周报和月报", items: board.items)
                else { throw AssistantError("Unsupported voice binding") }
                board.log("resolved")
                try await finish(start(policy))
            } else {
                let id: UUID?
                do { id = try start(.setChecked(ids, true)) }
                catch where scenario == "disabled" && !jobs.busy {
                    board.log("rejected")
                    id = nil
                }
                if let id { try await finish(id) }
            }
        }
        board.log("end", jobs.busy ? "busy" : "idle")
        return Trace(scenario: scenario, trial: trial, leadMS: lead, events: board.events, checked: board.checked.sorted())
    }

    static func main() async {
        do { try await measure() }
        catch {
            FileHandle.standardError.write(Data("Probe stopped: \(error)\n".utf8))
            exit(1)
        }
    }

    static func measure() async throws {
        let encoder = JSONEncoder()
        encoder.outputFormatting = [.sortedKeys]
        func save(_ trace: Trace) throws {
            try FileHandle.standardOutput.write(contentsOf: encoder.encode(trace) + [10])
        }
        try save(await run("control"))
        for trial in 1...5 {
            for lead in [500, 200, 100, 50] { try save(await run("redirect", trial, lead: lead)) }
        }
        try save(await run("partial", lead: 100))
        for name in ["reorder", "reuse_position", "unchanged", "disabled", "bindings"] {
            try save(await run(name))
        }
    }
}
