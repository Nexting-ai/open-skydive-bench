import AssistantCore
import Darwin
import Foundation

/// One Claude Code process per four commands, using the same isolated adapter
/// as the DOM benchmark. The label is an assertion checked on every reply.
@MainActor final class ClaudeTurns {
    private let child = Process()
    private let input = Pipe(), output = Pipe()
    private let expected: String

    init(cli: String, model: String) throws {
        let script = URL(fileURLWithPath: "../interaction/claude.cjs").standardizedFileURL
        guard cli.hasPrefix("/"), FileManager.default.isExecutableFile(atPath: cli),
              FileManager.default.fileExists(atPath: script.path),
              model.wholeMatch(of: /claude-[a-z0-9.-]{1,60}/) != nil else {
            throw AssistantError("Run from Product/direct-realtime with --voice --claude ABSOLUTE_CLI EXPECTED_MODEL")
        }
        expected = model
        child.executableURL = URL(fileURLWithPath: "/usr/bin/env")
        child.arguments = ["node", script.path, "--speech", cli]
        child.standardInput = input
        child.standardOutput = output
        let inherited = ["HOME", "USER", "PATH", "LOGNAME", "LANG", "TZ", "TMPDIR", "HTTP_PROXY",
                         "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy",
                         "no_proxy", "SSL_CERT_FILE", "NODE_EXTRA_CA_CERTS"]
        child.environment = ProcessInfo.processInfo.environment.filter { inherited.contains($0.key) }
        guard fcntl(input.fileHandleForWriting.fileDescriptor, F_SETNOSIGPIPE, 1) != -1 else {
            throw AssistantError("claude_pipe")
        }
        try child.run()
    }

    func close() async {
        try? input.fileHandleForWriting.close()
        let until = ContinuousClock.now + .seconds(6)
        while child.isRunning && ContinuousClock.now < until && !Task.isCancelled {
            try? await Task.sleep(for: .milliseconds(20))
        }
        if child.isRunning { child.terminate() }
        try? output.fileHandleForReading.close()
    }

    func decide(text: String, jpeg: Data) async throws -> Action {
        guard child.isRunning, !text.isEmpty, text.utf8.count <= 1024,
              !jpeg.isEmpty, jpeg.count <= 1_048_576 else { throw AssistantError("claude_input") }
        var row = try JSONEncoder().encode(["text": text, "jpeg": jpeg.base64EncodedString()])
        row.append(10)
        try input.fileHandleForWriting.write(contentsOf: row)
        var line = Data()
        for try await byte in output.fileHandleForReading.bytes {
            try Task.checkCancellation()
            if byte == 10 {
                struct Reply: Decodable { let model: String; let x, y: Double }
                let reply = try JSONDecoder().decode(Reply.self, from: line)
                guard reply.model == expected else { throw AssistantError("claude_model_mismatch") }
                return try .click(Position(x: reply.x, y: reply.y))
            }
            guard line.count < 1024 else { throw AssistantError("claude_bad_reply") }
            line.append(byte)
        }
        throw AssistantError("claude_disconnected")
    }
}
