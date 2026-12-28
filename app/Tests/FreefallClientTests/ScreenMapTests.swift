import Testing
@testable import FreefallClient
import FreefallCore

@Suite struct ScreenMapTests {
    let geometry = Mapping(shotW: 800, shotH: 600,
                           display: DisplayGeometry(id: 1, x: 0, y: 0, widthPt: 800, heightPt: 600, scale: 2))

    @Test func idleFramesReuseUntilReconciliation() {
        var map = ScreenMap()
        #expect(!map.canReuse(geometry, heartbeat: true, observing: true, now: 1))
        map.record(geometry, started: 1, revision: map.revision)
        #expect(map.canReuse(geometry, heartbeat: true, observing: true, now: 2))
        #expect(map.canReuse(geometry, heartbeat: true, observing: true, now: 3))
        #expect(!map.canReuse(geometry, heartbeat: true, observing: true, now: 4))
        #expect(!map.canReuse(geometry, heartbeat: true, observing: false, now: 2))
        #expect(!map.canReuse(geometry, heartbeat: false, observing: true, now: 2))
    }

    @Test func sameSizeDifferentOriginOrDisplayRequiresRead() {
        var map = ScreenMap()
        map.record(geometry, started: 1, revision: map.revision)
        var moved = geometry
        moved.display.x += 1
        #expect(!map.canReuse(moved, heartbeat: true, observing: true, now: 2))
        var switched = geometry
        switched.display.id += 1
        #expect(!map.canReuse(switched, heartbeat: true, observing: true, now: 2))
    }

    @Test func notificationsDuringReadDoNotRestoreStaleState() {
        var map = ScreenMap()
        let ticket = map.revision
        map.record(geometry, started: 1, revision: ticket)
        map.invalidate()
        map.invalidate()
        map.record(geometry, started: 2, revision: ticket)
        #expect(!map.canReuse(geometry, heartbeat: true, observing: true, now: 2))
        map.record(geometry, started: 2, revision: map.revision)
        #expect(map.canReuse(geometry, heartbeat: true, observing: true, now: 3))
    }

    @Test func replacingHandleOrMovingGlobalFrameRequiresNewTable() {
        let info = AXElementInfo(role: "AXButton", title: "Next", x: 10, y: 10, w: 60, h: 20)
        let snap = ElementSnapshot(role: info.role, name: "Next", frame: [10, 10, 60, 20], enabled: true, pid: 1)
        let entry = ElementEntry(info: info, actionable: true, snapshot: snap, ref: AXNode.application(pid: 1))
        #expect(ScreenMap.sameControls([entry], [entry]))
        var replaced = entry
        replaced.ref = AXNode.systemWide
        #expect(!ScreenMap.sameControls([entry], [replaced]))
        var moved = entry
        moved.snapshot.frame[0] += 100
        #expect(!ScreenMap.sameControls([entry], [moved]))
    }

    @Test @MainActor func captureHoldAndStopDropReferencesAndPendingReads() {
        let session = ClientSession(config: SessionConfig())
        let old = session.tables.add([])
        session.lastTable = (old, [], [800, 600], false)
        session.pendingElements = (1, geometry)
        let generation = session.mapGeneration
        session.heldFrames(.noAccess, since: 0)
        #expect(session.mapGeneration != generation)
        #expect(session.pendingElements == nil)
        #expect(session.lastTable == nil)
        #expect(session.tables.latest == nil)
        session.heldFrames(nil, since: 0)
        let next = session.tables.add([])
        #expect(next != old)
        session.userStop()
        #expect(session.tables.latest == nil)
    }
}
