import AssistantCore
import Foundation
import QuartzCore

let waitInterruption = FileManager.default.fileExists(atPath: root.appendingPathComponent("barge-wait").path)
let interruptTrial = waitInterruption || FileManager.default.fileExists(atPath: root.appendingPathComponent("barge").path)
let triggerURL = root.appendingPathComponent("start-stop-audio")
let brakeURL = root.appendingPathComponent("brake")
private let overlap = interruptTrial || FileManager.default.fileExists(atPath: root.appendingPathComponent("overlap").path)
let minuteMode = overlap || FileManager.default.fileExists(atPath: root.appendingPathComponent("minute").path)
let minutePrompt = """
仅使用 OpenSkydive 隔离的后台浏览器。调用一次 opensky_start，mode 为 control。
从第一键起玩满 60 秒。每次依据网页图像调用 opensky_act，action 为 navigate，keys 每次正好六个方向键。
收到 CONTINUE 和新 frame_id 时，立即看图再调用一次。若图片是预览，结合图中状态和正在执行的余下方向选下一组。
不要自行计时，不要中途讲解。工具返回 FINISHED 后调用 opensky_stop 并结束。工具报错立刻停止。用户指令如下。
""".replacingOccurrences(of: "\n", with: " ")

/// An experiment exclusively inside a disposable browser. This cannot renew
/// an actual desktop grant. Only the headless driver ever receives keys.
@MainActor final class Minute {
    private unowned let browser: Browser
    private var started: Double?
    private var expired = false
    private var alarm: Task<Void, Never>?
    private var running: Task<Void, Error>?
    private var image: Data?
    private var nextID: String?
    private var grant: String?
    private var group = 0
    private var failed = false

    init(browser: Browser) { self.browser = browser }
    func cancel() { alarm?.cancel(); running?.cancel(); failed = true }

    private func expire() throws {
        guard !expired else { return }
        expired = true
        try event("deadline")
    }

    private func timeLeft() throws -> Double {
        guard let started else { return 60 }
        let left = started + 60 - CACurrentMediaTime()
        if left <= 0 { try expire() }
        return max(0, left)
    }

    private func begin() {
        started = CACurrentMediaTime()
        alarm = Task { [weak self] in
            do {
                try await Task.sleep(for: .seconds(60))
                try self?.expire()
            } catch { self?.failed = true }
        }
    }

    private func frame() throws -> Record {
        let result = try browser.call(["op":"frame","visualOnly":true])
        try event("observation", result.filter { ["score","board","boardRGB","boardHash"].contains($0.key) })
        return result
    }

    private func openGroup(_ result: Record) throws {
        // Fresh headless-only state each time. Keep the same browser, board
        // and agent session. No calls to the product's microphone grant path.
        if group > 0 {
            browser.loop.stop()
            browser.loop = LiveLoop(device: browser)
            browser.access = AgentAccess(loop: browser.loop)
            browser.loop.start(planner: nil, live: true, automatic: true)
            browser.loop.targetAvailable = { [weak browser] in
                browser?.closed == false && browser?.child.isRunning == true
            }
        }
        try browser.ingest(result)
        try browser.access.grant()
        let observation = try browser.access.observe()
        grant = observation.id
        if image == nil { image = observation.jpeg }
    }

    private func checkSeventh() async throws {
        guard browser.loop.remainingInputs == 0 else { throw CancellationError() }
        let id = try browser.access.observe().id
        // Negative control. Even a regression cannot issue a seventh key here.
        var reachedDevice = false
        do {
            _ = try await browser.access.navigate(id: id, plan: NavigationPlan(["action":"navigate","keys":["left"]]),
                                                  validate: {}, send: { _, _, _ in
                reachedDevice = true
                throw CancellationError()
            })
        } catch is AssistantError {
            guard !reachedDevice, browser.access.authorized, browser.loop.phase == .ready,
                  browser.loop.remainingInputs == 0 else { throw CancellationError() }
            try event("budgetBlocked")
            return
        }
        throw AssistantError("Expected the original six-input limit")
    }

    private func play(_ plan: NavigationPlan, ticket: String) async throws {
        let before = browser.issued
        do {
            _ = try await browser.access.navigate(id: ticket, plan: plan, validate: { [self] in
                guard !failed, !browser.closed, browser.child.isRunning else { throw CancellationError() }
                // This probe has no Mac desktop lease. A one-way signal in
                // the private trial directory can revoke headless input only.
                if interruptTrial && FileManager.default.fileExists(atPath: brakeURL.path) {
                    try event("brakeReceived")
                    throw CancellationError()
                }
            }, send: { [self] key, _, check in
                if started == nil { begin() }
                guard try timeLeft() > 0 else { throw CancellationError() }
                let tick = try await browser.keyPair(key, check: check)
                if overlap && browser.issued == before + 1 {
                    guard let jpeg = browser.loop.latest?.frame.jpeg else { throw CancellationError() }
                    image = jpeg
                    try event("preview")
                    // If the browser was slower than the nominal key period,
                    // a second key could otherwise run before this task yields.
                    // The serving task creates nextID immediately before writing
                    // the preview response on this same actor.
                    while nextID == nil && !failed && !expired {
                        try await Task.sleep(for: .milliseconds(1))
                    }
                }
                return tick
            })
        } catch {
            guard expired, !failed, browser.dispatched == browser.issued else { throw error }
        }
        try Task.checkCancellation()
        try event("sent", ["count":browser.issued - before])
        if group == 1 { try await checkSeventh() }
        let latest = try frame()
        if try timeLeft() > 0 { try openGroup(latest) }
        if waitInterruption && group == 1 {
            // The next frame is ready but no second plan has been accepted.
            try event("waitingForPlan")
            try Data().write(to: triggerURL, options: .withoutOverwriting)
        }
    }

    private func finishGroup() async throws {
        try await running?.value
        running = nil
        guard !failed else { throw CancellationError() }
    }

    func call(_ name: String, _ fields: Record) async throws -> Record {
        guard !failed else { throw CancellationError() }
        if name == "opensky_stop" {
            cancel()
            browser.close()
            return ["content":[["type":"text","text":"stopped"]]]
        }
        if name == "opensky_status" {
            return ["content":[["type":"text","text":try timeLeft() > 0 ? "Running" : "FINISHED"]]]
        }
        var pending = [String]()
        if name == "opensky_start" {
            guard fields["mode"] as? String == "control", !browser.opened else { throw CancellationError() }
            try browser.launch()
            try openGroup(frame())
        } else {
            guard name == "opensky_act" else { throw CancellationError() }
            try await finishGroup()
            if try timeLeft() > 0 {
                var raw = fields
                guard let id = raw.removeValue(forKey:"frame_id") as? String, id == nextID,
                      let ticket = grant else { throw AssistantError("Expired group") }
                nextID = nil
                grant = nil
                image = nil
                let plan = try NavigationPlan(raw)
                guard plan.keys.count == 6, plan.keys.allSatisfy(\.arrow) else { throw CancellationError() }
                group += 1
                try event("plan", ["keys":plan.keys.map(\.rawValue)])
                running = Task { [self] in
                    do { try await play(plan, ticket:ticket) }
                    catch {
                        if interruptTrial && FileManager.default.fileExists(atPath: brakeURL.path) {
                            try event("cancelled")
                        }
                        failed = true
                        throw error
                    }
                }
                if overlap {
                    while image == nil && !failed && !expired { try await Task.sleep(for:.milliseconds(2)) }
                    pending = plan.keys.dropFirst().map(\.rawValue)
                } else {
                    try await finishGroup()
                }
            }
        }
        if try timeLeft() <= 0 {
            try await finishGroup()
            return ["content":[["type":"text","text":"FINISHED. Time expired. Call opensky_stop."]]]
        }
        guard !failed, let image else { throw CancellationError() }
        let id = UUID().uuidString
        nextID = id
        let status = pending.isEmpty ? "Settled board." : "Preview after key 1. Queued: " + pending.joined(separator:",")
        try event("returnFrame")
        return ["content":[["type":"text","text":"CONTINUE frame_id=\(id)\n\(status) Send the next six arrows now."],
                           ["type":"image","mimeType":"image/jpeg","data":image.base64EncodedString()]]]
    }
}
