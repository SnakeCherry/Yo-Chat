import AppKit
import SwiftUI

/// One non-activating panel. Only tick during a timed break, even in full screen.
@MainActor
final class SocialCountdown: ObservableObject {
    static let shared = SocialCountdown()
    @Published private(set) var label = ""
    @Published private(set) var site = ""
    private var panel: NSPanel?
    private var timer: Timer?
    private var deadline = Date()
    private var finished = false
    private var presence = TabPresence()
    private var tab: AXNode?

    nonisolated static func remaining(_ interval: TimeInterval) -> String {
        let seconds = Int(ceil(interval))
        return seconds > 0 ? String(format: "%d:%02d", seconds / 60, seconds % 60) : "Time’s up"
    }

    /// `at` is the top-left corner (Quartz points) of the display the site is on.
    func start(_ name: String, at: CGPoint? = nil) {
        dismiss()
        let chosen = NSScreen.screens.first { screen in
            let key = NSDeviceDescriptionKey("NSScreenNumber")
            guard let id = screen.deviceDescription[key] as? CGDirectDisplayID else { return false }
            return CGDisplayBounds(id).origin == at
        }
        guard let screen = chosen ?? NSScreen.main ?? NSScreen.screens.first else { return }
        site = name
        finished = false
        presence = TabPresence()
        tab = nil
        deadline = Date().addingTimeInterval(300)
        label = Self.remaining(300)
        let area = screen.visibleFrame
        let frame = NSRect(x: area.maxX - 202, y: area.maxY - 66, width: 186, height: 50)
        let window = NSPanel(contentRect: frame, styleMask: [.borderless, .nonactivatingPanel],
                             backing: .buffered, defer: false)
        window.isOpaque = false
        window.backgroundColor = .clear
        window.level = .floating
        window.hidesOnDeactivate = false
        window.isMovableByWindowBackground = true
        window.collectionBehavior = [.canJoinAllSpaces, .fullScreenAuxiliary, .ignoresCycle]
        window.contentView = NSHostingView(rootView: BreakBadge(clock: self))
        window.orderFrontRegardless()
        panel = window
        let tick = Timer(timeInterval: 1, repeats: true) { [weak self] _ in
            MainActor.assumeIsolated { self?.update() }
        }
        tick.fireDate = Date().addingTimeInterval(1)
        RunLoop.main.add(tick, forMode: .common)
        timer = tick
    }

    /// Is the Reels or TikTok tab still there? Holding the tab found last time
    /// keeps this to one call a second, and it stays valid on another Space.
    private func tabClosed() -> Bool {
        guard let firefox = NSRunningApplication
            .runningApplications(withBundleIdentifier: "org.mozilla.firefox").first
        else { return presence.update(running: false, open: false) }
        let needle = site == "TikTok" ? "tiktok" : "instagram"
        let matches = { (node: AXNode) in node.title.lowercased().contains(needle) }
        if tab.map(matches) != true {
            tab = Self.findTab(AXNode.application(pid: firefox.processIdentifier).allWindows, matches)
        }
        return presence.update(running: true, open: tab != nil)
    }

    /// Looks through the tab strips and window titles, never inside web pages.
    private static func findTab(_ windows: [AXNode], _ matches: (AXNode) -> Bool) -> AXNode? {
        var stack = windows
        var seen = 0
        while let node = stack.popLast(), seen < 600 {
            seen += 1
            let role = node.role
            if ["AXWindow", "AXRadioButton", "AXTab"].contains(role), matches(node) { return node }
            if role != "AXWebArea" { stack.append(contentsOf: node.children) }
        }
        return nil
    }

    private func update() {
        if tabClosed() { return dismiss() }
        let left = deadline.timeIntervalSinceNow
        if finished {
            if left <= -10 { dismiss() }
            return
        }
        label = Self.remaining(left)
        if left <= 0 {
            finished = true
            NSSound(named: "Glass")?.play()
        }
    }

    func dismiss() {
        timer?.invalidate()
        timer = nil
        panel?.orderOut(nil)
        panel = nil
        tab = nil
    }
}

/// Decides when the timer's site has been closed.
struct TabPresence {
    private var ran = false
    private var seen = false
    private var misses = 0

    /// True once Firefox has quit, or a tab that was there has been missing for
    /// three checks. A tab never found (still loading) does not count as closed.
    mutating func update(running: Bool, open: Bool) -> Bool {
        guard running else { return ran }
        ran = true
        if open {
            seen = true
            misses = 0
        } else if seen {
            misses += 1
        }
        return misses >= 3
    }
}

private struct BreakBadge: View {
    @ObservedObject var clock: SocialCountdown
    var body: some View {
        HStack(spacing: 8) {
            Circle().fill(Theme.Palette.canopy).frame(width: 9, height: 9)
            Text(clock.site).font(.system(size: 13, weight: .semibold))
            Spacer(minLength: 0)
            Text(clock.label).font(.system(size: 17, weight: .bold, design: .rounded))
                .monospacedDigit().lineLimit(1).minimumScaleFactor(0.75)
            Button { clock.dismiss() } label: {
                Image(systemName: "xmark").frame(width: 20, height: 24).contentShape(Rectangle())
            }.buttonStyle(.plain).accessibilityLabel("Dismiss timer")
        }
        .padding(.horizontal, 10)
        .frame(width: 186, height: 50)
        .foregroundStyle(Theme.Palette.ink)
        .background(Theme.Palette.surface)
        .clipShape(RoundedRectangle(cornerRadius: 13))
        .overlay(RoundedRectangle(cornerRadius: 13).strokeBorder(Theme.Palette.sky, lineWidth: 2))
    }
}
