import AppKit
import AssistantCore
import AVFoundation
import QuartzCore

typealias Record = [String: Any]
let root = URL(fileURLWithPath: CommandLine.arguments[0]).standardizedFileURL.deletingLastPathComponent()

private let prepared = FileManager.default.fileExists(atPath: root.appendingPathComponent("prepared").path)
private let frameURL = root.appendingPathComponent("prepared-frame.json")

func event(_ name: String, _ values: Record = [:], log: String = "bridge") throws {
    var row = values
    row["event"] = name
    row["at"] = CACurrentMediaTime()
    let file = try FileHandle(forWritingTo: root.appendingPathComponent(log + ".jsonl"))
    defer { try? file.close() }
    try file.seekToEnd()
    try file.write(contentsOf: JSONSerialization.data(withJSONObject: row, options: [.sortedKeys]) + Data([10]))
}

/// Only a child-owned headless browser. No desktop, clipboard, user profile,
/// application launch or system event injection is available to these tools.
@MainActor final class Browser: LiveDevice {
    let child = Process(), input = Pipe(), output = Pipe()
    lazy var loop = LiveLoop(device: self)
    lazy var access = AgentAccess(loop: loop)
    let serial = FileManager.default.fileExists(atPath: root.appendingPathComponent("single").path)
    var closed = false
    var opened = false
    var stopAt = 0
    var issued = 0
    var dispatched = 0
    var replayingStop = false

    func performLive(_ action: Action, on frame: Frame, validate: @escaping @MainActor () throws -> Void) async throws {
        throw AssistantError("OS input is disabled.")
    }
    func launch() throws {
        guard !opened, !closed else { throw CancellationError() }
        opened = true
        let config = try JSONDecoder().decode([String:String].self, from: Data(contentsOf: root.appendingPathComponent("runtime.json")))
        child.executableURL = URL(fileURLWithPath: config["node"]!)
        child.arguments = [root.appendingPathComponent("driver.cjs").path]
        child.environment = config.filter { ["PATH","HOME","TMPDIR","NODE_PATH","OPEN_SKYDIVE_HEADLESS_SHELL"].contains($0.key) }
        child.standardInput = input
        child.standardOutput = output
        child.standardError = FileHandle.standardError
        try child.run()
        let start = try call(["op":"start","fast":true])
        try event("loaded", start.filter { ["browser","board","score"].contains($0.key) })
        loop.start(planner: nil, live: true, automatic: true)
        loop.targetAvailable = { [weak self] in self?.child.isRunning == true && self?.closed == false }
    }
    func close() {
        guard !closed else { return }
        closed = true
        loop.stop()
        if child.isRunning {
            try? input.fileHandleForWriting.close()
            child.waitUntilExit()
        }
    }
    func call(_ body: Record) throws -> Record {
        try send(body)
        return try decode(Self.receive(output.fileHandleForReading))
    }
    func send(_ body: Record) throws {
        guard child.isRunning else { throw CancellationError() }
        try input.fileHandleForWriting.write(contentsOf: JSONSerialization.data(withJSONObject: body) + Data([10]))
    }
    nonisolated static func receive(_ reader: FileHandle) throws -> Data {
        var data = Data()
        while data.count < 4_194_304 {
            let part = reader.availableData
            guard !part.isEmpty else { throw AssistantError("Missing browser response") }
            data.append(part)
            if data.last == 10 { break }
        }
        return data
    }
    func decode(_ data: Data) throws -> Record {
        guard let result = try JSONSerialization.jsonObject(with: data) as? Record, result["ok"] as? Bool == true else {
            throw AssistantError("Browser rejected request")
        }
        return result
    }
    func ingest(_ result: Record) throws {
        guard let encoded = result["jpeg"] as? String, let data = Data(base64Encoded: encoded),
              let source = CGImageSourceCreateWithData(data as CFData, nil),
              let image = CGImageSourceCreateImageAtIndex(source, 0, nil) else { throw AssistantError("Missing frame") }
        let (jpeg, scene) = try CaptureEncoder.encode(image)
        let frame = Frame(jpeg: jpeg, bounds: CGRect(x: 0, y: 0, width: image.width, height: image.height),
                          targetPID: child.processIdentifier, targetName: "Headless browser")
        loop.ingest(LiveSample(frame: frame, scene: scene))
    }
    func observation(prepare: Bool = false) throws -> Record {
        let result = try call(["op":"frame"])
        try ingest(result)
        if !access.authorized { try access.grant() }
        let (ticket, jpeg) = try access.observe()
        try event("observation", result.filter { ["board","score"].contains($0.key) })
        if prepare {
            guard let id = UUID(uuidString: ticket) else { throw AssistantError("Bad observation ID") }
            let frame = LiveFrame(id: id, jpeg: jpeg, rulers: false)
            let tmp = frameURL.appendingPathExtension("tmp")
            // The runner creates a fresh private directory for each trial.
            guard FileManager.default.createFile(atPath: tmp.path, contents: try JSONEncoder().encode(frame),
                                                attributes: [.posixPermissions: 0o600]) else {
                throw AssistantError("Could not prepare the browser frame")
            }
            try FileManager.default.moveItem(at: tmp, to: frameURL)
            return [:]
        }
        let instruction = serial ? "This trial requires exactly one direction per tool call. Inspect each picture." :
            "Choose a short sequence of useful moves from this picture. Submit the remaining directions together."
        return ["content":[["type":"text","text":"frame_id=\(ticket)\nHeadless browser. \(loop.remainingInputs) arrow keys left. \(instruction)"],
                           ["type":"image","mimeType":"image/jpeg","data":jpeg.base64EncodedString()]]]
    }
    func act(_ fields: Record) async throws -> Record {
        var fields = fields
        guard let ticket = fields.removeValue(forKey: "frame_id") as? String else { throw CancellationError() }
        let plan = try NavigationPlan(fields)
        guard plan.keys.allSatisfy(\.arrow), !serial || plan.keys.count == 1,
              !prepared || plan.keys.count == 6 else { throw CancellationError() }
        try event("plan", ["keys":plan.keys.map(\.rawValue)])
        let n = try await access.navigate(id: ticket, plan: plan, validate: { [self] in
            guard !closed, child.isRunning else { throw CancellationError() }
        }, send: { [self] key, _, check in
            try await keyPair(key, check: check)
        })
        try event("sent", ["count":n])
        return try observation()
    }
    func keyPair(_ key: NavigationPlan.Key, check: @MainActor () throws -> Void) async throws -> ContinuousClock.Instant {
        try check()
        try event("dispatch", ["key":key.rawValue])
        let tick = ContinuousClock.now
        let command: Record = ["op":"key","key":key.rawValue,"jpeg":true]
        let result: Record
        dispatched += 1
        if interruptTrial && !waitInterruption && dispatched == 8 {
            try Data().write(to: triggerURL, options: .withoutOverwriting)
        }
        if replayingStop {
            // Replay feeds 20 ms packets on the main actor. A synchronous
            // wait for the browser reply would pause those packets.
            try send(command)
            let reader = output.fileHandleForReading
            let data = try await Task.detached { try Self.receive(reader) }.value
            result = try decode(data)
        } else {
            result = try call(command)
        }
        guard result["trusted"] as? Bool == true, result["key"] as? String == key.rawValue else { throw CancellationError() }
        try event("keydown", result.filter { ["key","trusted","elapsed_ms","browser_key_ms","browser_effect_ms","dispatch_ms","effect_ms","changed"].contains($0.key) })
        try ingest(result)
        issued += 1
        if issued == stopAt {
            try event("takeover")
            loop.userTookOver()
        }
        return tick
    }
    func serve() async throws {
        let timed = minuteMode ? Minute(browser: self) : nil
        defer { timed?.cancel(); close() }
        // While awaiting an MCP request the previous group may still be moving.
        while let line = await Task.detached(operation: { readLine() }).value {
            guard let message = try JSONSerialization.jsonObject(with: Data(line.utf8)) as? Record,
                  let method = message["method"] as? String, let id = message["id"] else { continue }
            let params = message["params"] as? Record ?? [:]
            var result: Record = [:]
            let name = params["name"] as? String ?? ""
            switch method {
            case "initialize":
                result = ["protocolVersion":params["protocolVersion"] ?? "2025-03-26",
                          "capabilities":["tools":Record()], "serverInfo":["name":"openskydive","version":"0.8.7"]]
            case "tools/list":
                var tools = AgentServer.managedTools(live: true)
                // Restrict the test bridge to navigation on this page only.
                if let i = tools.firstIndex(where: { $0["name"] as? String == "opensky_act" }),
                   var schema = tools[i]["inputSchema"] as? Record, var fields = schema["properties"] as? Record {
                    fields = fields.filter { ["frame_id","action","keys"].contains($0.key) }
                    fields["action"] = ["type":"string","enum":["navigate"]] as Record
                    fields["keys"] = ["type":"array","minItems":prepared || minuteMode ? 6 : 1,"maxItems":serial ? 1 : 6,
                                      "items":["type":"string","enum":["left","right","up","down"]] as Record] as Record
                    schema["properties"] = fields
                    schema["required"] = ["action","frame_id","keys"]
                    tools[i]["inputSchema"] = schema
                    tools[i]["description"] = "Navigate the game page using the current frame_id and arrow keys only."
                }
                result = ["tools":tools]
            case "tools/call":
                do {
                    guard ["opensky_start","opensky_status","opensky_observe","opensky_act","opensky_stop"].contains(name) else {
                        throw CancellationError()
                    }
                    guard !prepared || ["opensky_act","opensky_status","opensky_stop"].contains(name) else {
                        throw CancellationError()
                    }
                    try event(name)
                    if let timed {
                        result = try await timed.call(name, params["arguments"] as? Record ?? [:])
                    } else {
                        switch name {
                        case "opensky_start":
                            guard (params["arguments"] as? Record)?["mode"] as? String == "control" else { throw CancellationError() }
                            try launch()
                            result = try observation()
                        case "opensky_observe": result = try observation()
                        case "opensky_act": result = try await act(params["arguments"] as? Record ?? [:])
                        case "opensky_stop":
                            close()
                            result = ["content":[["type":"text","text":"stopped"]]]
                        default: result = ["content":[["type":"text","text":"Isolated browser only"]]]
                        }
                    }
                } catch {
                    timed?.cancel()
                    try event("rejected")
                    close()
                    result = ["isError":true, "content":[["type":"text","text":"Headless request rejected. Stop."]]]
                }
            default: break
            }
            let packet: Record = ["jsonrpc":"2.0","id":id,"result":result]
            try FileHandle.standardOutput.write(contentsOf: JSONSerialization.data(withJSONObject: packet) + Data([10]))
            // Reply to discovery first. Only this MCP process owns the browser and observation ticket.
            if prepared, method == "tools/list", !opened, !closed {
                try event("preparing")
                try launch()
                _ = try observation(prepare: true)
            }
        }
    }
}

@main @MainActor private enum BrowserProbe {
    static func main() async {
        do {
            let args = Array(CommandLine.arguments.dropFirst())
            if args.first == "--mcp" {
                try await Browser().serve()
            } else if args == ["--check-stop"] {
                let board = Browser()
                defer { board.close() }
                try board.launch()
                _ = try board.observation()
                let ticket = try board.access.observe().id
                board.stopAt = 2
                do {
                    _ = try await board.act(["frame_id":ticket,"action":"navigate","keys":["left","down","right","up","right","down"]])
                    throw AssistantError("Missed takeover")
                } catch {
                    guard board.issued == 2, board.loop.phase == .ready else { throw error }
                    try event("cancelled")
                    _ = try board.observation()
                }
            } else if #available(macOS 26, *), args.count == 1 {
                let app = NSApplication.shared
                app.setActivationPolicy(.prohibited)
                if args == ["--voice-stop"] {
                    try await voiceStop()
                } else {
                    try await voice(args[0])
                }
            } else { throw AssistantError("Unsupported system or arguments") }
        } catch {
            print("Probe error", error.localizedDescription.prefix(220))
            exit(1)
        }
    }
    /// Controlled interruption of a fixed plan, without an agent or microphone.
    @available(macOS 26, *)
    static func voiceStop() async throws {
        let board = Browser()
        defer { board.close() }
        board.replayingStop = true
        try board.launch()
        _ = try board.observation()
        let ticket = try board.access.observe().id
        let clips = try ["silence", "onset", "stop"].map {
            try AVAudioFile(forReading: root.appendingPathComponent($0 + ".wav"))
        }
        guard clips.allSatisfy({ $0.processingFormat.sampleRate == 24000 }),
              clips[0].length == 24000, clips[1].length == 480, clips[2].length > 0 else {
            throw AssistantError("Invalid speech replay clips")
        }
        var navigation: Task<Void, Error>?
        var began = false, interrupted = false, failedLogging = false
        func mark(_ name: String) {
            do { try event(name, log:"voice") } catch { failedLogging = true }
        }
        do {
            try await Dictation.replay(files:clips, language:"zh-CN", advance:{ i in
                if i == 1 { mark("firstPacket"); return true }
                if i == 2 { mark("audioEnd"); return true }
                if navigation == nil {
                    mark("silenceEnd")
                    navigation = Task { @MainActor in
                        do {
                            _ = try await board.act(["frame_id":ticket,"action":"navigate",
                                                      "keys":["left","down","right","up","right","down"]])
                        } catch {
                            guard interrupted, board.loop.phase == .ready, board.dispatched == board.issued,
                                  board.issued < 6, board.child.isRunning else {
                                try event("failed")
                                throw error
                            }
                            try event("cancelled")
                        }
                    }
                }
                if board.dispatched < 2 { return false }
                guard board.dispatched == 2 else { throw AssistantError("Missed audio trigger") }
                began = true
                mark("audioStart")
                return true
            }, onActivity:{
                guard !interrupted else { return }
                mark("activity")
                interrupted = began && board.loop.phase == .executing
                board.loop.interrupt()
                mark("interruptReturned")
            }, onChange:{ _ in }, onStable:{ _ in mark("otherFinal") },
               onStop:{ mark("recognizedStop") })
            guard let navigation else { throw AssistantError("No navigation") }
            try await navigation.value
        } catch {
            navigation?.cancel()
            _ = await navigation?.result
            throw error
        }
        _ = try board.observation()
        guard interrupted, !failedLogging, board.issued < 6 else {
            throw AssistantError("Missing interruption or incomplete trace")
        }
        try event("complete", log:"voice")
    }
    @available(macOS 26, *)
    static func voice(_ client: String) async throws {
        guard let agent = InstalledAgent.known.first(where: { $0.executable == client }),
              ["claude","codex"].contains(client), let binary = Bundle.main.executableURL else { throw CancellationError() }
        let bar = BarController(desktop: MacDesktop())
        let talk = bar.talk
        var failure = ""
        talk.onFailure = { failure = $0 }
        try event("connect", log:"voice")
        talk.connect(.managed(agent, session:nil), directory:bar.settings.directory, bridge:binary.path, quick:true)
        defer { talk.stop() }
        let limit = ContinuousClock.now + .seconds(45)
        while talk.active && !talk.ready && ContinuousClock.now < limit { try await Task.sleep(for:.milliseconds(10)) }
        guard talk.active, talk.ready, !talk.desktopAllowed, talk.selectedSession == nil else { throw AssistantError("Connection failed " + failure) }
        try event("ready", log:"voice")
        let owner = talk.owner
        var attached = false
        if prepared {
            let files = FileManager.default
            let deadline = ContinuousClock.now + .seconds(75)
            while talk.active && !files.fileExists(atPath: frameURL.path) && ContinuousClock.now < deadline {
                try await Task.sleep(for: .milliseconds(20))
            }
            guard talk.active, talk.ready, !talk.desktopAllowed, talk.owner == owner,
                  files.fileExists(atPath: frameURL.path) else {
                throw AssistantError("No pre-speech MCP frame. Check tools/list and browser loading.")
            }
            let attrs = try files.attributesOfItem(atPath: frameURL.path)
            guard attrs[.type] as? FileAttributeType == .typeRegular,
                  (attrs[.posixPermissions] as? NSNumber)?.intValue == 0o600 else {
                throw AssistantError("Expected private regular frame file")
            }
            let frame = try JSONDecoder().decode(LiveFrame.self, from: Data(contentsOf: frameURL))
            try files.removeItem(at: frameURL)
            guard !frame.jpeg.isEmpty else { throw AssistantError("Empty browser frame") }
            talk.virtualFrame = {
                guard !attached else { throw CancellationError() }
                attached = true
                try event("attached", log:"voice")
                return frame
            }
            try event("preparedReady", log:"voice")
        }
        let files = ["silence", "speech"] + (interruptTrial ? ["onset", "stop"] : [])
        let clips = try files.map { try AVAudioFile(forReading:root.appendingPathComponent($0+".wav")) }
        var playingStop = false, braked = false, stopped = false
        var sent = false, ended = false, invalid = false
        try await Dictation.replay(files:clips, language:"zh-CN", advance:{ i in
            guard talk.active, !talk.desktopAllowed, talk.owner == owner, !invalid else { throw AssistantError("Lost isolated session " + failure) }
            if i == 0 { return true }
            if !ended { try event("audioEnd", log:"voice"); ended = true }
            guard interruptTrial else { return sent }
            if i == 2 { try event("firstPacket", log:"voice"); return true }
            if i == 3 { return true }
            guard sent else { return false }
            guard talk.inFlight else { throw AssistantError("Turn ended before the interruption") }
            guard FileManager.default.fileExists(atPath: triggerURL.path) else { return false }
            try event("stopAudioStart", log:"voice")
            playingStop = true
            return true
        }, onActivity:{
            if playingStop && !braked {
                do {
                    try event("activity", log:"voice")
                    try Data().write(to: brakeURL, options: .withoutOverwriting)
                    braked = true
                } catch { invalid = true }
            }
            talk.voiceActivity()
        }, onSpeechBegan:{ talk.speechBegan() },
           onChange:{ talk.change($0) }, onStable:{ text in
            guard !sent, ended, !talk.desktopAllowed, QuickLaunch.spoken(text) == nil, SessionAction(text) == nil,
                  (minuteMode ? text.contains("分钟") : text.contains("六") || text.contains("6")) else { invalid = true; return }
            do { try event("final", ["text":text], log:"voice") } catch { invalid = true; return }
            let mode = FileManager.default.fileExists(atPath:root.appendingPathComponent("single").path)
                ? "对照限制，每次只发一个方向键，再看下一幅图。"
                : "请根据画面把六个方向键一次交给工具执行。"
            let request = prepared
                ? "仅使用 OpenSkydive 隔离的后台浏览器。网页已打开，根据附图和 frame_id 直接调用一次 opensky_act，action 为 navigate，keys 传六个方向键，完成后调用 opensky_stop。"
                : "仅使用 OpenSkydive 隔离的后台浏览器，打开的网页就是目标。先调用 opensky_start，mode 为 control，依据游戏截图用 navigate 操作，完成后停止。"+mode
            let prompt = (minuteMode ? minutePrompt : request) + text
            guard VoiceReceiver.valid(prompt) else { invalid = true; return }
            talk.stable(prompt, clip:nil, final:true)
            sent = true
        }, onStop:{
            guard playingStop && braked else { invalid = true; return }
            do { try event("recognizedStop", log:"voice"); stopped = true } catch { invalid = true }
        })
        if interruptTrial {
            guard !invalid, stopped, talk.owner == owner, !talk.desktopAllowed else {
                throw AssistantError("Missing spoken stop")
            }
            // Observe without tearing down the client. For the between-group
            // probe allow time for a late model request to reach the bridge.
            try await Task.sleep(for: .seconds(waitInterruption ? 10 : 1))
            try event("complete", ["active":talk.active, "inFlight":talk.inFlight], log:"voice")
            return
        }
        let end = ContinuousClock.now + .seconds(125)
        while talk.active && talk.inFlight && ContinuousClock.now < end { try await Task.sleep(for:.milliseconds(20)) }
        guard sent, !invalid, !prepared || attached, talk.active, talk.ready, talk.owner == owner, !talk.desktopAllowed,
              !talk.inFlight, talk.completed == 1 else { throw AssistantError("Turn incomplete " + failure) }
        try event("complete", log:"voice")
    }
}
