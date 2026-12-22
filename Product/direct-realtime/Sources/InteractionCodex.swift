import AssistantCore
import Foundation

/// One line per observation and one reply per completed, validated model turn.
/// The host alone decides if and when to dispatch an operation.
@MainActor enum InteractionCodex {
    private typealias JSON = [String: Any]

    static func run() async throws {
        let client = try CodexTurns(interaction: true)
        defer { client.close() }
        do {
            var model: String?
            var line = Data()
            for try await byte in FileHandle.standardInput.bytes {
                guard byte == 10 else {
                    guard line.count < 16_384 else { throw AssistantError("interaction_line_limit") }
                    line.append(byte)
                    continue
                }
                let ids = try controlIDs(line)
                guard let text = String(data: line, encoding: .utf8) else { throw AssistantError("interaction_utf8") }
                if model == nil { model = try await client.start() }
                guard let model else { throw AssistantError("interaction_model") }
                let reply = try await client.decideInteraction(text: text)
                let actions = try plan(Data(reply.utf8), ids: ids)
                var result = try JSONSerialization.data(withJSONObject: ["model": model, "actions": actions] as JSON)
                result.append(10)
                try FileHandle.standardOutput.write(contentsOf: result)
                line.removeAll(keepingCapacity: true)
            }
            guard line.isEmpty else { throw AssistantError("interaction_truncated") }
        } catch {
            throw error as? AssistantError ?? AssistantError("interaction_io")
        }
    }

    // JSONSerialization collapses duplicate keys. Compare field counts on the
    // wire and after decoding to reject them, including escaped key spellings.
    private static func object(_ data: Data) throws -> JSON {
        var quoted = false, escaped = false, afterComma = false
        var fields = 0, depth = 0
        for byte in data {
            if quoted {
                if escaped { escaped = false }
                else if byte == 92 { escaped = true }
                else if byte == 34 { quoted = false }
                continue
            }
            switch byte {
            case 9, 10, 13, 32: continue
            case 34: quoted = true
            case 58: fields += 1
            case 91, 123: // '[' or '{'
                depth += 1
                guard depth <= 4 else { throw AssistantError("interaction_depth") }
            case 93, 125: // ']' or '}', Foundation otherwise accepts a trailing comma.
                guard !afterComma else { throw AssistantError("interaction_json") }
                depth -= 1
            default: break
            }
            afterComma = byte == 44
        }
        guard let root = try? JSONSerialization.jsonObject(with: data) as? JSON else {
            throw AssistantError("interaction_json")
        }
        func count(_ value: Any) -> Int {
            if let dict = value as? JSON { return dict.values.reduce(dict.count) { $0 + count($1) } }
            if let array = value as? [Any] { return array.reduce(0) { $0 + count($1) } }
            return 0
        }
        guard count(root) == fields else { throw AssistantError("interaction_duplicate_key") }
        return root
    }

    private static func controlIDs(_ line: Data) throws -> Set<String> {
        let root = try object(line)
        guard Set(root.keys) == ["prompt", "observation"],
              let prompt = root["prompt"] as? String, (1...2048).contains(prompt.utf8.count),
              let page = root["observation"] as? JSON, Set(page.keys) == ["text", "controls"],
              let text = page["text"] as? String, text.utf8.count <= 8192,
              let controls = page["controls"] as? [JSON], (1...64).contains(controls.count) else {
            throw AssistantError("interaction_observation")
        }
        var ids = Set<String>()
        for control in controls {
            guard Set(control.keys) == ["id", "label", "value", "disabled"],
                  let id = control["id"] as? String, id.wholeMatch(of: /[a-zA-Z0-9_-]{1,64}/) != nil,
                  ids.insert(id).inserted, control["label"] is String, control["value"] is String,
                  let flag = control["disabled"] as? NSNumber, CFGetTypeID(flag) == CFBooleanGetTypeID() else {
                throw AssistantError("interaction_control")
            }
        }
        return ids
    }

    private static func plan(_ data: Data, ids: Set<String>) throws -> [JSON] {
        let root = try object(data)
        guard Set(root.keys) == ["actions"], let actions = root["actions"] as? [JSON],
              (1...8).contains(actions.count) else { throw AssistantError("interaction_plan") }
        var remaining = 20_000
        for action in actions {
            let keys = Set(action.keys)
            guard let op = action["op"] as? String else { throw AssistantError("interaction_op") }
            if op == "wait" {
                guard keys == ["op", "ms"], let ms = action["ms"] as? NSNumber,
                      CFGetTypeID(ms) != CFBooleanGetTypeID(), let n = ms as? Int,
                      n > 0, n <= remaining else { throw AssistantError("interaction_wait") }
                remaining -= n
                continue
            }
            guard let id = action["id"] as? String, ids.contains(id) else { throw AssistantError("interaction_target") }
            switch op {
            case "fill":
                guard keys == ["op", "id", "value"], let value = action["value"] as? String,
                      value.wholeMatch(of: /[0-9A-Z-]{1,16}/) != nil else { throw AssistantError("interaction_fill") }
            case "click", "waitEnabled":
                guard keys == ["op", "id"] else { throw AssistantError("interaction_fields") }
            default:
                throw AssistantError("interaction_op")
            }
        }
        return actions
    }
}
