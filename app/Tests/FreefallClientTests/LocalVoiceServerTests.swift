import Foundation
import Testing
@testable import FreefallClient

@MainActor
struct LocalVoiceServerTests {
    @Test func reusesManualServerWithoutLauncher() async throws {
        let server = LocalVoiceServer(root: URL(fileURLWithPath: "/missing")) { true }
        try await server.ensureRunning()
        server.stop()
    }

    @Test func launchesOnceAndWaitsForReadiness() async throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        defer { try? FileManager.default.removeItem(at: root) }
        let script = root.appendingPathComponent("scripts/local-voice")
        try FileManager.default.createDirectory(at: script.deletingLastPathComponent(), withIntermediateDirectories: true)
        try Data("#!/bin/sh\necho started >> launches\nexec /bin/sleep 10\n".utf8).write(to: script)
        try FileManager.default.setAttributes([.posixPermissions: 0o700], ofItemAtPath: script.path)
        let marker = root.appendingPathComponent("launches")
        let server = LocalVoiceServer(root: root) { FileManager.default.fileExists(atPath: marker.path) }
        defer { server.stop() }
        try await server.ensureRunning()
        try await server.ensureRunning()
        let launches = try String(contentsOf: marker, encoding: .utf8)
        #expect(launches == "started\n")
    }
}

@Test func localPlaybackWaitsForLastBufferAndIgnoresStaleCallbacks() {
    let gate = LocalPlaybackGate()
    let first = gate.begin()
    let last = gate.begin()
    #expect(!gate.finish(first))
    #expect(gate.isPlaying)
    #expect(gate.finish(last))
    #expect(!gate.isPlaying)
    let previous = gate.begin()
    gate.finish()
    let next = gate.begin()
    #expect(!gate.finish(previous))
    #expect(gate.finish(next))
}
