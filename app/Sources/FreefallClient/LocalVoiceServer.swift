import Darwin
import Foundation

/// One warm model process per app. Externally started servers are never owned.
public final class LocalVoiceServer {
    private var process: Process?
    private let root: URL
    private let listening: () async -> Bool

    public convenience init() {
        let local = Bundle.main.bundleURL.resolvingSymlinksInPath().deletingLastPathComponent()
        self.init(root: local.deletingLastPathComponent(), listening: Self.portOpen)
    }

    init(root: URL, listening: @escaping () async -> Bool) {
        self.root = root
        self.listening = listening
    }

    // A plain TCP probe avoids claiming the server's single Realtime session.
    private static func portOpen() async -> Bool {
        let fd = socket(AF_INET, SOCK_STREAM, 0)
        guard fd >= 0 else { return false }
        defer { Darwin.close(fd) }
        var address = sockaddr_in()
        address.sin_len = UInt8(MemoryLayout<sockaddr_in>.size)
        address.sin_family = sa_family_t(AF_INET)
        address.sin_port = UInt16(18766).bigEndian
        address.sin_addr.s_addr = inet_addr("127.0.0.1")
        return withUnsafePointer(to: &address) { ptr in
            ptr.withMemoryRebound(to: sockaddr.self, capacity: 1) {
                Darwin.connect(fd, $0, socklen_t(MemoryLayout<sockaddr_in>.size)) == 0
            }
        }
    }

    public enum StartupError: Error { case exited, timedOut }

    @MainActor public func ensureRunning() async throws {
        if await listening() { return }
        try Task.checkCancellation()
        if process?.isRunning != true {
            let logs = root.appendingPathComponent("local/logs")
            try FileManager.default.createDirectory(at: logs, withIntermediateDirectories: true)
            let log = logs.appendingPathComponent("voice-startup.log")
            try Data().write(to: log, options: .atomic)
            let output = try FileHandle(forWritingTo: log)
            defer { try? output.close() }
            let child = Process()
            child.executableURL = root.appendingPathComponent("scripts/local-voice")
            child.currentDirectoryURL = root
            child.standardInput = FileHandle.nullDevice
            child.standardOutput = output
            child.standardError = output
            // Finder launches apps with a minimal PATH.
            let home = FileManager.default.homeDirectoryForCurrentUser.path
            var env = ProcessInfo.processInfo.environment
            env["PATH"] = "\(home)/.local/bin:/opt/homebrew/bin:/usr/local/bin:" + (env["PATH"] ?? "/usr/bin:/bin")
            child.environment = env
            try child.run()
            process = child
        }
        let deadline = ContinuousClock.now + .seconds(1200)
        while ContinuousClock.now < deadline {
            try await Task.sleep(for: .milliseconds(500))
            if await listening() { return }
            guard process?.isRunning == true else { throw StartupError.exited }
        }
        throw StartupError.timedOut
    }

    public func stop() {
        if let process, process.isRunning { process.terminate() }
        process = nil
    }
}
