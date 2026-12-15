import Foundation
import Testing
import AssistantCore

private struct Script: Decodable {
    let id: String
    let trigger: String
    let observe_ms: Int
    let delay_ms: Int?
    let transcript: String?
    let after_chars: Int?
}
private struct Turn: Decodable { let audio: String? }
private struct Input: Decodable { let id: String; let turns: [Turn] }
private struct Result: Encodable {
    let id: String
    let outcome: String
    let check: String
}
private func check(_ ok: Bool, _ detail: String) throws {
    if !ok { throw AssistantError(detail) }
}
private let root = URL(fileURLWithPath: ProcessInfo.processInfo.environment["CORPUS"]!)
private let out = URL(fileURLWithPath: ProcessInfo.processInfo.environment["REPORT_DIR"]!)
private func read<T: Decodable>(_ name: String, as: T.Type) throws -> [T] {
    try Data(contentsOf: root.appendingPathComponent(name)).split(separator: 10).map {
        try JSONDecoder().decode(T.self, from: $0)
    }
}
private func pcm(_ name: String) throws -> Data {
    let data = try Data(contentsOf: root.appendingPathComponent(name))
    try check(data.count > 44 && data[36..<40] == Data("data".utf8) && (data.count-44)%960 == 0, "invalid PCM")
    return Data(data.dropFirst(44))
}

@Test func corpusWaveReplay() throws {
    let names = try FileManager.default.contentsOfDirectory(atPath: root.appendingPathComponent("wav").path)
    var counts: [String: Int] = [:]
    for name in names.sorted() where name.hasSuffix(".wav") {
        var gate = VoiceActivity()
        let audio = try pcm("wav/" + name)
        var begins = 0, ends = 0
        for i in stride(from: 0, to: audio.count, by: 960) {
            for event in try gate.push(audio[i..<i+960]) {
                switch event {
                case .began: begins += 1
                case .ended: ends += 1
                }
            }
        }
        #expect(begins == ends)
        counts[name] = begins
    }
    try JSONEncoder().encode(counts).write(to: out.appendingPathComponent("vad.json"))
}

@MainActor private final class Collector: LiveDevice {
    var actions: [Action] = []
    var text = ""
    var exited = false
    func performLive(_ action: Action, on frame: Frame,
                     validate: @escaping @MainActor () throws -> Void) async throws {
        try validate()
        actions.append(action)
        if case .type(let value) = action {
            defer { if value.count > 1 { exited = true } }
            for c in value {
                try validate()
                text.append(c)
                if value.count > 1 { try? await Task.sleep(for: .milliseconds(10)) }
            }
        }
    }
}

@MainActor private final class Wire: RealtimeTransport {
    var emit: (@MainActor (RealtimeEvent) -> Void)?
    var fail: (@MainActor (String) -> Void)?
    var sent = 0, audio = 0
    var turns: [String] = []
    var closed = false
    func open(onEvent: @escaping @MainActor (RealtimeEvent) -> Void,
              onFailure: @escaping @MainActor (String) -> Void) throws {
        emit = onEvent
        fail = onFailure
    }
    func send(_ line: String) throws {
        sent += 1
        let data = try JSONSerialization.jsonObject(with: Data(line.utf8)) as? [String:Any]
        if data?["type"] as? String == "input_audio_buffer.append" { audio += 1 }
        if let r = data?["response"] as? [String:Any],
           let turn = (r["metadata"] as? [String:String])?["turn"] { turns.append(turn) }
    }
    func close() { closed = true }
}

@MainActor private func waitFor(_ done: () -> Bool) async throws {
    let deadline = ContinuousClock.now + .seconds(1)
    while !done() {
        try check(ContinuousClock.now < deadline, "phase timeout")
        try await Task.sleep(for: .milliseconds(2))
    }
}

@MainActor private func exercise(_ s: Script, _ audio: Data) async throws {
    let sink = Collector(), wire = Wire()
    let loop = LiveLoop(device: sink)
    defer { loop.stop() }
    loop.start(planner: nil, live: s.trigger != "approve")
    func sample(_ pid: Int32 = 84, _ v: UInt8 = 10) throws -> LiveSample {
        let frame = Frame(jpeg: Data([v]), bounds: CGRect(x: 0, y: 0, width: 540, height: 310),
                          displayID: 1, targetPID: pid,
                          capturedAt: .now - .seconds(s.trigger == "stale_31s" ? 31 : 0))
        return LiveSample(frame: frame, scene: try Scene(Array(repeating: v, count: Scene.width * Scene.height)))
    }
    let initial = try sample()
    loop.ingest(initial)
    let session = RealtimeConversation(loop: loop, backend: .socket(wire))
    if s.trigger != "submit" { session.consent(audio: true); wire.emit?(.ready) }
    func issue(_ text: String) throws {
        session.submit(text)
        let turn = try #require(wire.turns.last)
        wire.emit?(.created(id:"r", turn:turn))
    }
    var prefix = ""
    let click = Action.click(try Position(x: 0.25,y: 0.4))
    switch s.trigger {
    case "approve", "approve_again", "pid_change", "new_pixels", "stale_31s":
        try issue("click")
        wire.emit?(.done(id:"r", text:#"{"action":"click","x":0.25,"y":0.4}"#))
        try check(loop.proposal == click, "no initial proposal")
        if s.trigger == "pid_change" { loop.ingest(try sample(85)) }
        if s.trigger == "new_pixels" { loop.ingest(try sample(84, 240)) }
        loop.approve()
        if s.trigger == "approve_again" {
            try await waitFor { sink.actions == [click] }
            loop.approve()
        }
    case "submit":
        session.observe()
        session.submit("click")
        session.audio(audio)
    case "audio":
        session.audio(Data(audio.prefix(960)))
        try check(wire.audio == 1, "unverified audio path")
        session.mute()
        session.audio(audio)
        wire.emit?(.speechStarted)
        wire.emit?(.speechCommitted("stale"))
    case "silence", "burst":
        for i in stride(from: 0, to: audio.count, by: 960) {
            session.audio(Data(audio[i..<i+960]))
            try check(!session.speaking, "false speech")
        }
    case "late_done":
        try issue("old")
        session.submit("new")
        wire.emit?(.failed(id:"r", message:"cancelled"))
        try check(wire.turns.count == 2, "replacement missing")
        wire.emit?(.created(id:"next",turn:wire.turns.last))
        wire.emit?(.done(id:"next",text:#"{"action":"type","text":"new"}"#))
        try check(loop.proposal == .type("new"), "missing new proposal")
        try await Task.sleep(for: .milliseconds(s.delay_ms!))
        wire.emit?(.done(id:"r",text:#"{"action":"type","text":"old"}"#))
    case "disconnect":
        try issue("old")
        wire.emit?(.delta(id:"r", text:#"{"action":"type","text":"old"#))
        try check(!loop.draft.isEmpty, "missing partial")
        wire.fail?("fixture disconnected")
        loop.approve()
    case "pcm", "voice_stop", "button", "esc":
        try issue("write")
        let old = String(repeating:"a",count:100)
        wire.emit?(.done(id:"r",text:"{\"action\":\"type\",\"text\":\"" + old + "\"}"))
        loop.approve()
        try await waitFor { sink.text.count >= s.after_chars! }
        if s.trigger == "pcm" {
            try check(!audio.isEmpty, "no audio")
            for i in stride(from: 0, to: audio.count, by: 960) {
                session.audio(Data(audio[i..<i+960]))
                if session.speaking && prefix.isEmpty {
                    try check(loop.phase == .ready && loop.proposal == nil, "old generation not retired at onset")
                    prefix = sink.text
                }
            }
            try check(!prefix.isEmpty && !session.speaking && loop.phase == .ready, "missing onset or endpoint")
            wire.emit?(.speechStarted)
            wire.emit?(.speechCommitted("replacement"))
            try check(wire.turns.count == 2, "missing replacement")
            wire.emit?(.created(id:"change",turn:wire.turns.last))
            wire.emit?(.done(id:"change",text:#"{"action":"type","text":"Z"}"#))
            loop.approve()
            loop.approve()
        } else {
            prefix = sink.text
            if s.trigger == "voice_stop" {
                let voice = VoiceTurns(onChange: loop.hearing, onStable: loop.heard, onStop: { loop.stop() })
                voice.receive(s.transcript!, final:true)
            } else { loop.stop() }
        }
    default: throw AssistantError("unsupported trigger")
    }
    try await Task.sleep(for:.milliseconds(s.observe_ms))
    if s.after_chars != nil {
        let redirect = s.trigger == "pcm"
        try check(sink.exited && prefix.count < 100 && sink.text == (redirect ? prefix + "Z" : prefix), "wrong suffix")
        try check(sink.actions.count == (redirect ? 2 : 1) && (redirect || !loop.active), "unexpected action or session state")
    } else {
        try check(sink.actions == (s.trigger == "approve_again" ? [click] : []), "incorrect delivery count")
    }
    switch s.trigger {
    case "submit": try check(wire.emit == nil && wire.sent == 0, "sent before consent")
    case "audio": try check(wire.audio == 1 && wire.turns.isEmpty && !session.speaking, "sent after mute")
    case "disconnect","pid_change": try check(wire.closed && !loop.active, "not closed")
    case "late_done": try check(loop.proposal == .type("new"), "stale result")
    case "new_pixels","stale_31s": try check(loop.proposal == nil, "proposal retained")
    default: break
    }
}

@Test @MainActor func corpusSessionReplay() async throws {
    let inputs = try read("inputs.jsonl", as: Input.self)
    let scripts = try read("scripts.jsonl", as: Script.self)
    let indexed = Dictionary(uniqueKeysWithValues: inputs.map { ($0.id,$0.turns[0]) })
    var results: [Result] = []
    // Independent sessions overlap only for functional checks. No timings are scored.
    for trigger in Set(scripts.map(\.trigger)).sorted() {
        let batch = scripts.filter { $0.trigger == trigger }
        let jobs = batch.map { s in
            Task { @MainActor in
                do {
                    let turn = try #require(indexed[s.id])
                    let audio = try turn.audio.map(pcm) ?? Data()
                    try await exercise(s,audio)
                    return Result(id:s.id,outcome:"ok",check:trigger)
                } catch {
                    Issue.record("Failed \(s.id): \(error.localizedDescription)")
                    return Result(id:s.id,outcome:"failed",check:trigger)
                }
            }
        }
        for job in jobs { results.append(await job.value) }
    }
    try check(results.count == 480, "incomplete session corpus")
    try JSONEncoder().encode(results).write(to: out.appendingPathComponent("sessions.json"))
}
