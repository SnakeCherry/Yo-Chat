import AppKit
import FreefallCore

/// All work and retries run on the client's serial input queue. A generation
/// change invalidates outstanding polls without blocking Stop on a sleep.
struct ControlRun {
  let queue: DispatchQueue
  let active: () -> Bool
  let finish: (ExecOutcome) -> Void

  func poll(_ seconds: Double, check: @escaping () -> ExecOutcome?, error: String) {
    let deadline = ProcessInfo.processInfo.systemUptime + seconds
    func step() {
      guard active() else { return }
      if let result = check() {
        finish(result)
        return
      }
      if ProcessInfo.processInfo.systemUptime >= deadline {
        finish(Self.failure(error))
        return
      }
      queue.asyncAfter(deadline: .now() + (seconds > 3 ? 0.14 : 0.035)) { step() }
    }
    step()
  }
  static func failure(_ reason: String) -> ExecOutcome {
    ExecOutcome(ok: false, error: reason, via: "none")
  }
}

extension Executor {
  func controlApp(_ id: String) -> NSRunningApplication? {
    guard id.hasPrefix("app:") else { return Self.windowApp(id) }
    let bundle = String(id.dropFirst(4))
    if bundle == "recent" || bundle.hasPrefix("voice-window-") {
      return rememberedWindow(bundle)?.app
    }
    let apps = NSRunningApplication.runningApplications(withBundleIdentifier: bundle)
    guard apps.count == 1, apps[0].processIdentifier != ProcessInfo.processInfo.processIdentifier
    else { return nil }
    return apps[0]
  }

  func localControl(
    _ info: [String: String], command: Command, approved: AXNode?, areas: [CGRect],
    queue: DispatchQueue, active: @escaping () -> Bool, finish: @escaping (ExecOutcome) -> Void
  ) {
    let run = ControlRun(queue: queue, active: active, finish: finish)
    let fail = ControlRun.failure("window_unavailable")
    guard active(), targetApp == nil, mode != .guide, held.isEmpty,
      let op = info["op"], let dest = info["target"], let query = info["query"]
    else {
      finish(fail)
      return
    }
    if mode == .dryRun {
      finish(ExecOutcome(ok: true, via: "dry-run"))
      return
    }
    switch info["kind"] {
    case "press":
      finish(desktopShortcut(op, dest, query, command, active))
    case "browser_find":
      guard case .press(["cmd", "f"]) = command else {
        finish(fail)
        return
      }
      scopedFind(op, query, dest, run)
    case "player", "youtube":
      videoControl(op, query, dest, command, run)
    case "open":
      guard case .open(let name) = command, name == dest, op == "activate",
        let url = NSWorkspace.shared.urlForApplication(withBundleIdentifier: query),
        Bundle(url: url)?.bundleIdentifier == query,
        case .app(let path)? = resolveOpen(name), Bundle(path: path)?.bundleIdentifier == query,
        path == url.path || URL(fileURLWithPath: path).lastPathComponent == url.lastPathComponent
      else {
        finish(fail)
        return
      }
      // With two installations, only activate the LaunchServices-selected app.
      let outcome: ExecOutcome
      if path == url.path {
        outcome = open(name)
      } else if let error = performOpen(.app(path: url.path), mode == .drive) {
        outcome = ControlRun.failure(error)
      } else {
        outcome = ExecOutcome(ok: true, via: "launch-services", postedAt: clock.now())
      }
      guard outcome.ok else {
        finish(outcome)
        return
      }
      run.poll(
        6,
        check: {
          guard let app = self.controlApp("app:" + query), app.isFinishedLaunching,
            app.isActive || self.mode == .background
          else { return nil }
          let id = self.rememberWindow(app, Self.focusedWindow(app))
          return self.verified("app-open", windowID: id)
        }, error: "window_unavailable")
    case "named_window":
      let chords = [
        "close": ["cmd", "w"], "minimise": ["cmd", "m"], "hide": ["cmd", "h"],
        "fullscreen": ["control", "cmd", "f"], "unfull": ["control", "cmd", "f"],
        "restore": ["cmd", "grave"], "switch": ["cmd", "grave"],
        "maximise": ["fn", "control", "up"], "left": ["fn", "control", "left"],
        "right": ["fn", "control", "right"],
        "centre": ["fn", "control", "down"], "monitor": ["fn", "control", "down"],
      ]
      guard case .press(let keys) = command, chords[op] == keys, let app = controlApp("app:" + dest)
      else {
        finish(fail)
        return
      }
      namedWindow(app, dest, op, keys, approved, areas, run)
    default: finish(fail)
    }
  }

  func verified(_ via: String, windowID: String? = nil) -> ExecOutcome {
    var observed = ["verified": "true"]
    observed["window_ref"] = windowID
    return ExecOutcome(ok: true, via: via, postedAt: clock.now(), observed: observed)
  }

  static func findField(_ field: AXNode, window: AXNode) -> Bool {
    guard ["AXTextField", "AXComboBox", "AXSearchField"].contains(field.role), field.enabled,
      !field.isSecure, field.pid == window.pid
    else { return false }
    var node = field.parent
    for _ in 0..<25 {
      guard let current = node, current.role != "AXWebArea" else { return false }
      if CFEqual(current.element, window.element) {
        return [
          field.title, field.label, field.string(kAXPlaceholderValueAttribute) ?? "",
          field.identifier,
        ]
        .map { $0.lowercased().trimmingCharacters(in: .whitespacesAndNewlines) }
        .contains {
          [
            "find", "find in page", "find in page…", "find in page...", "find on page",
            "find in document",
            "findbar-textbox", "find in page:", "find in page… (⌘f)",
          ].contains($0)
        }
      }
      node = current.parent
    }
    return false
  }

  func scopedFind(_ op: String, _ query: String, _ bundle: String, _ run: ControlRun) {
    let fail = ControlRun.failure("find_unavailable")
    guard let app = Apps.frontmost, app.bundleIdentifier == bundle,
      let win = Self.focusedWindow(app),
      query.count <= 100, query.rangeOfCharacter(from: .controlCharacters) == nil
    else {
      run.finish(fail)
      return
    }
    let ax = AXNode.application(pid: app.processIdentifier)
    func same() -> Bool {
      run.active() && Apps.frontmost?.processIdentifier == app.processIdentifier
        && Self.focusedWindow(app).map { CFEqual($0.element, win.element) } == true
    }
    guard same() else {
      run.finish(fail)
      return
    }
    if op != "find" {
      guard
        let keys = [
          "dismiss": ["escape"], "next": ["cmd", "g"], "previous": ["cmd", "shift", "g"],
        ][op],
        let field = ax.focused, Self.findField(field, window: win), same()
      else {
        run.finish(fail)
        return
      }
      run.finish(browserAction(bundle, command: .press(keys: keys), findNavigation: true))
      return
    }
    guard browserAction(bundle, command: .press(keys: ["cmd", "f"])).ok else {
      run.finish(fail)
      return
    }
    var written: AXNode?
    run.poll(
      1.6,
      check: {
        guard same() else { return ControlRun.failure("focus_changed") }
        guard let field = ax.focused, Self.findField(field, window: win) else {
          return written == nil ? nil : fail
        }
        if let previous = written {
          guard CFEqual(previous.element, field.element) else { return fail }
          return field.value == query ? self.verified("ax-find") : nil
        }
        if query.isEmpty { return self.verified("ax-find") }
        guard same(), let current = ax.focused, CFEqual(current.element, field.element),
          field.isSettable(kAXValueAttribute), field.set(kAXValueAttribute, query as CFString)
        else { return fail }
        written = field
        return nil
      }, error: "find_unavailable")
  }

  private func namedWindow(
    _ app: NSRunningApplication, _ dest: String, _ op: String, _ keys: [String],
    _ approved: AXNode?, _ areas: [CGRect], _ run: ControlRun
  ) {
    let fail = ControlRun.failure("window_unavailable")
    let ax = AXNode.application(pid: app.processIdentifier)
    let front = Apps.frontmost?.processIdentifier
    let candidates = ax.windows.filter { $0.role == "AXWindow" && $0.subrole != "AXDialog" }
    var picked = Self.focusedWindow(app)
    let recent = dest == "recent" || dest.hasPrefix("voice-window-")
    if recent {
      guard let ref = rememberedWindow(dest),
        ref.app.processIdentifier == app.processIdentifier
      else {
        run.finish(fail)
        return
      }
      picked = ref.window
    } else if op == "restore" {
      let minimized = candidates.filter { ($0.attr(kAXMinimizedAttribute) as? Bool) == true }
      if minimized.count > 1 {
        run.finish(ControlRun.failure("window_ambiguous"))
        return
      }
      if let w = minimized.first { picked = w }
    }
    if picked == nil && candidates.count > 1 {
      run.finish(ControlRun.failure("window_ambiguous"))
      return
    }
    guard let w = picked ?? (candidates.count == 1 ? candidates.first : nil),
      w.pid == app.processIdentifier, w.role == "AXWindow", w.subrole != "AXDialog"
    else {
      run.finish(fail)
      return
    }
    func valid() -> Bool {
      guard run.active(), !app.isTerminated, Apps.frontmost?.processIdentifier == front,
        ax.allWindows.contains(where: { CFEqual($0.element, w.element) })
      else { return false }
      if let focused = Self.focusedWindow(app), !recent && op != "restore" {
        return CFEqual(focused.element, w.element)
      }
      return true
    }
    guard valid() else {
      run.finish(fail)
      return
    }
    let verify: () -> Bool
    switch op {
    case "close":
      guard keys == ["cmd", "w"], let approved, CFEqual(approved.element, w.element),
        let button = w.node(kAXCloseButtonAttribute), button.enabled, button.pid == w.pid,
        valid(), button.perform(kAXPressAction)
      else {
        run.finish(fail)
        return
      }
      verify = {
        if app.isTerminated { return true }
        guard w.role.isEmpty, let windows = ax.attr(kAXWindowsAttribute) as? [AXUIElement] else { return false }
        return !windows.contains { CFEqual($0, w.element) }
      }
    case "hide":
      guard app.isHidden || app.hide() else {
        run.finish(fail)
        return
      }
      verify = { app.isHidden }
    case "restore", "switch":
      if app.isHidden { _ = app.unhide() }
      if (w.attr(kAXMinimizedAttribute) as? Bool) == true && run.active() {
        _ = w.set(kAXMinimizedAttribute, kCFBooleanFalse)
      }
      guard run.active() else { return }
      _ = w.perform(kAXRaiseAction)
      _ = app.activate(options: [])
      verify = {
        app.isActive && !app.isHidden && (w.attr(kAXMinimizedAttribute) as? Bool) == false
          && Self.focusedWindow(app).map { CFEqual($0.element, w.element) } == true
      }
    case "minimise" where (w.attr("AXFullScreen") as? Bool) == true:
      guard valid(), w.set("AXFullScreen", kCFBooleanFalse) else {
        run.finish(fail)
        return
      }
      verify = {
        guard (w.attr("AXFullScreen") as? Bool) == false else { return false }
        if (w.attr(kAXMinimizedAttribute) as? Bool) == true { return true }
        _ = w.set(kAXMinimizedAttribute, kCFBooleanTrue)  // ignored until the animation ends
        return false
      }
    case "minimise", "fullscreen", "unfull":
      let attr = op == "minimise" ? kAXMinimizedAttribute : "AXFullScreen"
      let flag = op != "unfull"
      guard let old = w.attr(attr) as? Bool,
        old == flag || (valid() && w.set(attr, flag ? kCFBooleanTrue : kCFBooleanFalse))
      else {
        run.finish(fail)
        return
      }
      verify = { (w.attr(attr) as? Bool) == flag }
    case "left", "right", "maximise", "centre", "monitor":
      guard let f = w.frame,
        var area = areas.first(where: { $0.contains(CGPoint(x: f.midX, y: f.midY)) }),
        w.isSettable(kAXSizeAttribute), w.isSettable(kAXPositionAttribute)
      else {
        run.finish(fail)
        return
      }
      if op == "centre" || op == "monitor" {
        if op == "monitor" {
          guard areas.count > 1, let index = areas.firstIndex(of: area) else {
            run.finish(ControlRun.failure("No other display"))
            return
          }
          area = areas[(index + 1) % areas.count]
        }
        let width = min(f.width, area.width), height = min(f.height, area.height)
        area = CGRect(x: area.midX - width / 2, y: area.midY - height / 2, width: width, height: height)
      } else if op != "maximise" {
        area.size.width = floor(area.width / 2)
        if op == "right" { area.origin.x += area.width }
      }
      var size = area.size
      var point = area.origin
      guard let dim = AXValueCreate(.cgSize, &size), let pos = AXValueCreate(.cgPoint, &point),
        valid(), w.set(kAXSizeAttribute, dim), valid(), w.set(kAXPositionAttribute, pos)
      else {
        run.finish(fail)
        return
      }
      verify = {
        guard let actual = w.frame else { return false }
        return abs(area.minX - actual.minX) < 5 && abs(area.minY - actual.minY) < 5
          && abs(area.width - actual.width) < 5 && abs(area.height - actual.height) < 5
      }
    default:
      run.finish(fail)
      return
    }
    run.poll(
      op == "minimise" ? 5 : 2,
      check: {
        guard verify() else { return nil }
        let id = self.rememberWindow(app, op == "close" ? nil : w)
        return self.verified("ax-window", windowID: id)
      }, error: "window_unavailable")
  }
}
