import AppKit
import FreefallCore

/// Main-queue state for one capture. Notifications invalidate the map without
/// reading their payloads. Only a frame admitted by the capture guard can
/// trigger a read or advance the table's frame sequence.
struct ScreenMap {
    private(set) var revision: UInt64 = 0
    private var mapping: Mapping?
    private var readAt: Double = 0

    // Navigation can replace a control with a visually identical one.
    // A new AX handle needs a new table ID so the old ID cannot retarget.
    static func sameControls(_ old: [ElementEntry<AXNode>], _ new: [ElementEntry<AXNode>]) -> Bool {
        ElementOrdering.sameTable(old, new) && zip(old, new).allSatisfy {
            $0.snapshot == $1.snapshot && CFEqual($0.ref.element, $1.ref.element)
        }
    }

    mutating func invalidate() {
        revision &+= 1
        mapping = nil
    }

    mutating func record(_ geometry: Mapping, started: Double, revision ticket: UInt64) {
        guard ticket == revision else { return }
        mapping = geometry
        readAt = started
    }

    func canReuse(_ geometry: Mapping, heartbeat: Bool, observing: Bool, now: Double) -> Bool {
        // Some apps silently omit notifications. Reconcile even on an idle screen.
        observing && heartbeat && geometry == mapping && now >= readAt && now - readAt < 3
    }
}

/// Set up on the AX worker, attach and receive on the main run loop. No
/// unretained callback context can outlive a session or a replaced observer.
final class ScreenMapObserver {
    private static let changed = Notification.Name("YoChat.ScreenMap.changed")
    private let observer: AXObserver
    private var token: NSObjectProtocol?

    init?(_ process: ProcessIdentity) {
        guard ProcessIdentity.of(process.pid) == process else { return nil }
        var result: AXObserver?
        guard AXObserverCreate(process.pid, { observer, _, _, _ in
            NotificationCenter.default.post(name: ScreenMapObserver.changed, object: observer)
        }, &result) == .success, let result else { return nil }
        let app = AXUIElementCreateApplication(process.pid)
        let names = [
            "AXFocusedWindowChanged", "AXFocusedUIElementChanged", "AXWindowCreated",
            "AXUIElementDestroyed", "AXValueChanged", "AXSelectedChildrenChanged",
            "AXLayoutChanged", "AXMoved", "AXResized", "AXMenuOpened", "AXMenuClosed",
            "AXTitleChanged", "AXCreated", "AXWindowMiniaturized", "AXWindowDeminiaturized"
        ]
        var registered = false
        for name in names {
            if AXObserverAddNotification(result, app, name as CFString, nil) == .success {
                registered = true
            }
        }
        guard registered, ProcessIdentity.of(process.pid) == process else { return nil }
        observer = result
    }

    func start(_ invalidate: @escaping () -> Void) {
        token = NotificationCenter.default.addObserver(forName: Self.changed, object: observer, queue: nil) { _ in
            invalidate()
        }
        CFRunLoopAddSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes)
    }

    deinit {
        if let token { NotificationCenter.default.removeObserver(token) }
        CFRunLoopRemoveSource(CFRunLoopGetMain(), AXObserverGetRunLoopSource(observer), .commonModes)
    }
}
