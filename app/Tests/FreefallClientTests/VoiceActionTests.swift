import Foundation
import Testing
@testable import FreefallClient
@testable import FreefallCore

struct VoiceActionTests {
    @Test func currentVideoIgnoresRadioAndRejectsAmbiguity() {
        let base = "https://www.youtube.com/watch?v=B402rKl4bUg"
        #expect(ClientSession.youtubeID(base + "&list=RDB402rKl4bUg&start_radio=1") == "B402rKl4bUg")
        #expect(ClientSession.youtubeID(base + "&v=aaaaaaaaaaa") == nil)
        #expect(ClientSession.youtubeID("https://youtube.com.evil.test/watch?v=B402rKl4bUg") == nil)
        #expect(ClientSession.instagramToken("https://www.instagram.com/reel/C1abc23DEf/?igsh=x") == "ig:C1abc23DEf")
        #expect(ClientSession.instagramToken("https://www.instagram.com/someone/p/C1abc23DEf/") == "ig:C1abc23DEf")
        #expect(ClientSession.instagramToken("https://instagram.com.evil.test/reel/C1abc23DEf/") == nil)
        #expect(ClientSession.instagramToken("http://www.instagram.com/reel/C1abc23DEf/") == nil)
        #expect(ClientSession.instagramToken("https://www.instagram.com/explore/") == nil)
    }

    @Test func audioNeedsAnExplicitRegularFile() throws {
        let root = FileManager.default.temporaryDirectory.appendingPathComponent(UUID().uuidString)
        try FileManager.default.createDirectory(at: root, withIntermediateDirectories: true)
        defer { try? FileManager.default.removeItem(at: root) }
        let config = root.appendingPathComponent("aliases.json")
        let song = root.appendingPathComponent("Olivia Rodrigo - the cure.mp3")
        try Data().write(to: song)
        let aliases = ["folders": ["music": root.path], "songs": ["the cure": song.lastPathComponent]]
        try JSONEncoder().encode(aliases).write(to: config)
        #expect(Executor.songURL(song.path, config: config)?.path == song.path)
        #expect(Executor.songURL("/tmp/" + song.lastPathComponent, config: config) == nil)
        try FileManager.default.removeItem(at: song)
        try FileManager.default.createSymbolicLink(at: song, withDestinationURL: config)
        #expect(Executor.songURL(song.path, config: config) == nil)
    }

    @Test func volumeStepIsBoundedAndDryRunOnlyReports() {
        #expect(Executor.volumeStep(0.5, up: false) == 0.4375)
        #expect(Executor.volumeStep(0.98, up: true) == 1)
        #expect(Executor.volumeStep(0, up: false) == 0)
        let cmd = Command.press(keys: ["volumedown"])
        let dry = Executor(mode: .dryRun).windowAction("volumedown", command: cmd, approved: nil, active: { true })
        #expect(dry.ok && dry.via == "dry-run")
    }

    @Test func scopedWindowShortcutsRefuseUnsupportedModesAndChords() {
        let close = Command.press(keys: ["cmd", "w"])
        for action in ["kitty", "front", "pause"] {
            let cmd = action == "pause" ? Command.press(keys: ["space"]) : close
            #expect(Executor(mode: .dryRun).windowAction(action, command: cmd, approved: nil, active: { true }).ok)
            #expect(!Executor(mode: .guide).windowAction(action, command: cmd, approved: nil, active: { true }).ok)
            #expect(!Executor(mode: .dryRun, targetApp: "Safari").windowAction(action, command: cmd, approved: nil, active: { true }).ok)
            #expect(!Executor(mode: .dryRun).windowAction(action, command: .press(keys: ["cmd", "q"]), approved: nil, active: { true }).ok)
        }
    }

    @Test @MainActor func voiceCaptionSurvivesHiddenBuddyAndIdleReset() {
        let model = BuddyModel()
        model.visible = false
        model.caption("Checking command…", heard: "Open Blackboard")
        model.caption("Opened Blackboard")
        model.setLabel("Idle")
        #expect(model.voiceCaption?.heard == "Open Blackboard")
        #expect(model.voiceCaption?.status == "Opened Blackboard")
        model.advance(pointer: .zero, now: BuddyModel.now + 5)
        #expect(model.voiceCaption == nil)
    }

    @Test @MainActor func captionWireKeepsRecognitionAndOutcomeTogether() {
        let overlay = OverlayController()
        overlay.model.visible = false
        let session = ClientSession(config: SessionConfig(), overlay: overlay)
        session.handle(Envelope(type: "assistant.caption", ts: 0, data: ["heard": "Open dash Blackboard", "preview": "yes"]))
        #expect(overlay.model.voiceCaption?.stage == "PREVIEW")
        session.handle(Envelope(type: "assistant.caption", ts: 1, data: ["heard": "Open dash Blackboard"]))
        session.handle(Envelope(type: EventType.labelUpdated, ts: 2, data: ["label": "Working", "detail": "Opening Blackboard…"]))
        #expect(overlay.model.voiceCaption?.status == "Opening Blackboard…")
        session.handle(Envelope(type: EventType.liveTranscript, ts: 3, data: ["role": "agent", "text": "Opened Blackboard", "final": true]))
        session.handle(Envelope(type: EventType.labelUpdated, ts: 4, data: ["label": "Listening"]))
        #expect(overlay.model.voiceCaption?.stage == "DONE")
        #expect(overlay.model.voiceCaption?.heard == "Open dash Blackboard")
    }

    @Test func scopedCloseNeverPostsGlobalKeys() throws {
        let cmd = try #require(CommandParser.parse("press cmd+w")?.command)
        #expect(Executor(mode: .dryRun).closeClaude(cmd).ok)
        #expect(!Executor(mode: .guide).closeClaude(cmd).ok)
        #expect(!Executor(mode: .dryRun, targetApp: "Safari").closeClaude(cmd).ok)
        #expect(!Executor(mode: .dryRun).closeClaude(.press(keys: ["cmd", "q"])).ok)
    }
    @Test func scopedActionsRejectWrongModesAndKeys() {
        let dry = Executor(mode: .dryRun)
        let left = Command.press(keys: ["fn", "control", "left"])
        let next = Command.press(keys: ["cmd", "right"])
        #expect(dry.scopedAction("window", bundle: "com.apple.Notes", command: left, active: { true }).ok)
        #expect(!dry.scopedAction("window", bundle: "com.apple.Notes", command: next, active: { true }).ok)
        #expect(dry.scopedAction("media", bundle: "com.apple.Music", command: next, active: { true }).ok)
        #expect(!dry.scopedAction("media", bundle: "com.apple.Notes", command: next, active: { true }).ok)
        #expect(!Executor(mode: .guide).scopedAction("window", bundle: "com.apple.Notes", command: left, active: { true }).ok)
        #expect(!dry.findText("deadline", bundle: "com.apple.Terminal", active: { true }).ok)
        #expect(dry.findText("deadline", bundle: "org.mozilla.firefox", active: { true }).ok)
    }

    @Test func scopedEditDoesNotAllowArbitraryChords() {
        let dry = Executor(mode: .dryRun)
        let copy = Command.press(keys: ["cmd", "c"])
        #expect(dry.browserAction("com.apple.Notes", command: copy, editing: true).ok)
        #expect(!dry.browserAction("com.apple.Terminal", command: copy, editing: true).ok)
        #expect(!dry.browserAction("com.apple.Notes", command: .press(keys: ["cmd", "q"]), editing: true).ok)
        #expect(!dry.browserAction("com.apple.Notes", command: .press(keys: ["cmd", "t"])).ok)
    }

    @Test func browserActionsAreBounded() {
        let tab = Command.press(keys: ["cmd", "t"])
        let dry = Executor(mode: .dryRun)
        #expect(dry.browserAction("org.mozilla.firefox", command: tab).ok)
        #expect(!dry.browserAction("com.apple.Terminal", command: tab).ok)
        #expect(!dry.browserAction("org.mozilla.firefox", command: .press(keys: ["cmd", "q"])).ok)
        #expect(!Executor(mode: .guide).browserAction("org.mozilla.firefox", command: tab).ok)
        #expect(!Executor(mode: .dryRun, targetApp: "Kitty").browserAction("org.mozilla.firefox", command: tab).ok)
    }
}
