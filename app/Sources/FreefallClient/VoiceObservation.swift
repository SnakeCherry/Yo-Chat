import AppKit
import ApplicationServices
import FreefallCore

/// Local-only snapshots. Only a fixed evidence category leaves the client.
enum VoiceObservation {
    static func ready(title: String, busy: Bool?, populated: Bool) -> Bool {
        guard busy == false, populated, !title.trimmingCharacters(in: .whitespacesAndNewlines).isEmpty else { return false }
        let errors = ["can't be reached", "can’t be reached", "server not found", "problem loading",
                      "not connected", "connection failed", "connection timed out", "offline", "404",
                      "access denied", "privacy error", "not secure", "not private", "cannot open", "can't open"]
        return !errors.contains { title.lowercased().contains($0) }
    }

    static func address(_ node: AXNode) -> URL? {
        (node.attr(kAXURLAttribute) as? URL) ?? node.string(kAXURLAttribute).flatMap(URL.init(string:))
    }

    static func token(_ url: URL?) -> String? {
        guard let url, ["https", "http"].contains(url.scheme?.lowercased() ?? ""),
              url.host != nil, url.user == nil, url.password == nil else { return nil }
        return String(url.absoluteString.hashValue)
    }

    static func ready(_ web: AXNode) -> Bool {
        ready(title: web.title.isEmpty ? web.label : web.title,
              busy: web.attr("AXBusy") as? Bool, populated: !web.children.isEmpty)
    }

    static func selectedTab(_ window: AXNode) -> AXNode? {
        window.first(maxNodes: 350) {
            ($0.role == "AXTab" || $0.subrole == "AXTabButton") &&
                (($0.attr(kAXSelectedAttribute) as? Bool) == true || ($0.attr(kAXValueAttribute) as? Bool) == true)
        }
    }

    static func snapshot(_ command: Command, kind: String?, browser: Bool) -> (() -> String?)? {
        let chord: String
        switch command {
        case .press(let keys) where browser || kind == "edit" || kind == "media":
            chord = keys.joined(separator: "+")
        case .scroll(_, _, let dx, let dy) where dx == 0 && dy != 0:
            chord = dy > 0 ? "pagedown" : "pageup"
        default: return nil
        }
        guard let app = Apps.frontmost, let window = Executor.focusedWindow(app) else { return nil }
        let pid = app.processIdentifier
        let ax = AXNode.application(pid: pid)
        func valid() -> Bool {
            guard Apps.frontmost?.processIdentifier == pid, let now = Executor.focusedWindow(app) else { return false }
            return CFEqual(now.element, window.element)
        }
        if ["cmd+c", "cmd+v", "cmd+a", "cmd+z", "cmd+shift+z"].contains(chord) {
            guard let field = ax.focused, field.pid == pid, !field.isSecure, field.isText, field.enabled,
                  let value = field.value, value.utf16.count <= 65536,
                  let range = Executor.AXTextField(field).readRange() else { return nil }
            let count = NSPasteboard.general.changeCount
            return {
                guard valid(), let now = ax.focused, CFEqual(now.element, field.element),
                      !now.isSecure, now.enabled, let current = now.value,
                      let selection = Executor.AXTextField(now).readRange() else { return nil }
                if chord == "cmd+c" {
                    return range.length > 0 && range == selection && value == current &&
                        NSPasteboard.general.changeCount > count ? "clipboard_changed" : nil
                }
                if chord == "cmd+a" {
                    return !value.isEmpty && current == value && selection == NSRange(location: 0, length: value.utf16.count)
                        ? "selected_all" : nil
                }
                return current != value ? "field_changed" : nil
            }
        }
        if kind == "media" && chord == "space" {
            guard let slider = window.first(maxNodes: 400, where: {
                $0.role == "AXSlider" && ["position", "playback position", "seek slider", "playhead"].contains($0.label.lowercased())
            }), let start = slider.attr(kAXValueAttribute) as? NSNumber else { return nil }
            return {
                guard valid(), let now = slider.attr(kAXValueAttribute) as? NSNumber else { return nil }
                return now.doubleValue > start.doubleValue ? "progress" : nil
            }
        }
        if ["pageup", "pagedown", "home", "end"].contains(chord) {
            guard let bar = window.first(maxNodes: 400, where: {
                $0.role == "AXScrollBar" && $0.string(kAXOrientationAttribute) == "AXVerticalOrientation"
            }), let start = bar.attr(kAXValueAttribute) as? NSNumber else { return nil }
            return {
                guard valid(), let now = bar.attr(kAXValueAttribute) as? NSNumber else { return nil }
                let down = chord == "pagedown" || chord == "end"
                return (down ? now.doubleValue > start.doubleValue : now.doubleValue < start.doubleValue)
                    ? "scroll_changed" : nil
            }
        }
        if ["cmd+t", "cmd+shift+t", "control+tab", "control+shift+tab"].contains(chord), let old = selectedTab(window) {
            return {
                guard valid(), let new = selectedTab(window), !CFEqual(old.element, new.element) else { return nil }
                return "tab_changed"
            }
        }
        if ["cmd+[", "cmd+]"].contains(chord), let original = selectedTab(window),
           let web = window.first(maxNodes: 300, where: { $0.role == "AXWebArea" }), let old = address(web) {
            return {
                guard valid(), let current = selectedTab(window), CFEqual(original.element, current.element),
                      let next = window.first(maxNodes: 300, where: { $0.role == "AXWebArea" }),
                      ready(next), let url = address(next), url != old else { return nil }
                return "address_changed"
            }
        }
        return nil
    }
}

extension Executor {
    /// Exactly one AX mutation on the verified editor. Never retry after a missing readback.
    func insertPinned(_ text: String, reference: String, active: () -> Bool) -> ExecOutcome {
        let failure = ControlRun.failure("stale_target")
        guard mode == .drive, targetApp == nil, held.isEmpty, reference.hasPrefix("voice-window-"),
              let target = rememberedWindow(reference),
              ["com.apple.Notes", "com.apple.TextEdit", "com.apple.iWork.Pages"].contains(target.app.bundleIdentifier ?? ""),
              !text.isEmpty, text.count <= 100, text.rangeOfCharacter(from: .controlCharacters) == nil else { return failure }
        let pid = target.app.processIdentifier
        let app = AXNode.application(pid: pid)
        guard let field = app.focused, !field.isSecure, field.pid == pid, field.role == "AXTextArea",
              field.enabled, field.isSettable(kAXSelectedTextAttribute),
              let range = AXTextField(field).readRange(), let before = field.value,
              let expected = Self.expectedInsertion(text, in: before, at: range) else { return failure }
        func valid() -> Bool {
            guard active(), target.app.isActive, let window = Self.focusedWindow(target.app),
                  CFEqual(window.element, target.window.element), let now = app.focused, !now.isSecure,
                  CFEqual(now.element, field.element), let owner = field.node(kAXWindowAttribute),
                  CFEqual(owner.element, window.element) else { return false }
            return active()
        }
        guard valid(), field.value == before, AXTextField(field).readRange() == range, valid(),
              field.set(kAXSelectedTextAttribute, text as CFString) else { return failure }
        var result = ExecOutcome(ok: true, via: "ax-pinned-insert", postedAt: clock.now())
        if valid(), field.value == expected, valid() { result.observed["text_matched"] = "true" }
        return result
    }
}
