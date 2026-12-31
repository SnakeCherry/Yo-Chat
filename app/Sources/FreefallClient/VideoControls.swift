import AppKit
import FreefallCore

struct PlayerActivation {
  private(set) var pressed = false
  mutating func claim() -> Bool {
    guard !pressed else { return false }
    pressed = true
    return true
  }
}

extension Executor {
  static func youtubePage(_ web: AXNode) -> URL? {
    guard
      let url = (web.attr(kAXURLAttribute) as? URL)
        ?? web.string(kAXURLAttribute).flatMap(URL.init(string:)),
      url.scheme == "https", url.user == nil, url.password == nil, url.port == nil,
      ["www.youtube.com", "youtube.com", "m.youtube.com", "music.youtube.com"].contains(
        url.host ?? "")
    else { return nil }
    return url
  }

  static func playerButton(_ web: AXNode, _ labels: Set<String>) -> AXNode? {
    web.first(maxNodes: 1000) { n in
      guard n.role == "AXButton", n.enabled, let r = n.frame, !r.isEmpty,
        web.frame?.intersects(r) == true, n.pid == web.pid
      else { return false }
      return labels.contains(n.title.lowercased()) || labels.contains(n.label.lowercased())
    }
  }

  static func visibleVideo(_ web: AXNode, query: String, focused: AXNode?, active: () -> Bool) -> (
    AXNode?, Bool
  ) {
    let required = Set(query.lowercased().split { !$0.isLetter && !$0.isNumber })
    var found: [String: AXNode] = [:]
    let viewport = web.frame
    _ = web.first(maxNodes: 1600) { n in
      if !active() { return true }
      if let focused, !CFEqual(focused.element, n.element) { return false }
      guard n.role == "AXLink", let rect = n.frame, !rect.isEmpty,
        viewport?.intersects(rect) == true,
        n.enabled, n.pid == web.pid, let url = youtubePage(n),
        let id = ClientSession.youtubeID(url.absoluteString),
        URLComponents(url: url, resolvingAgainstBaseURL: false)?.queryItems?.contains(where: {
          $0.name == "list"
        }) != true
      else { return false }
      let label = (n.title + " " + n.label).lowercased()
      guard !label.trimmingCharacters(in: .whitespaces).isEmpty, !label.contains("sponsored"),
        !label.contains("advertisement"), !label.contains("playlist")
      else { return false }
      let words = Set(label.split { !$0.isLetter && !$0.isNumber })
      guard required.isSubset(of: words) else { return false }
      if !required.isEmpty
        && !words.subtracting(required).isDisjoint(with: [
          "cover", "live", "remix", "karaoke", "instrumental", "slowed", "sped",
        ])
      {
        return false
      }
      found[id] = n
      return required.isEmpty || found.count > 1
    }
    return (found.values.first, found.count > 1)
  }

  func videoControl(
    _ op: String, _ query: String, _ dest: String, _ command: Command, _ run: ControlRun
  ) {
    let fail = ControlRun.failure("video_unavailable")
    var expected: String?
    var search: String?
    var browser = dest
    let opening = op == "play" || op == "search"
    if opening {
      guard case .open(let link) = command, link == dest,
        link.hasPrefix("https://www.youtube.com/"),
        let parsed = URLComponents(string: link), parsed.host == "www.youtube.com",
        parsed.port == nil, parsed.user == nil, parsed.password == nil
      else {
        run.finish(fail)
        return
      }
      expected = ClientSession.youtubeID(link)
      if parsed.path == "/results" { search = query }
      // A repeated request for the visible video must not start a second tab.
      let current =
        Apps.frontmost?.bundleIdentifier == "org.mozilla.firefox"
        ? ClientSession.currentVideo() : ""
      let alreadyOpen = expected != nil && current == expected
      guard expected != nil || search != nil, run.active(), alreadyOpen || open(link).ok else {
        run.finish(fail)
        return
      }
      browser = "org.mozilla.firefox"
    } else {
      guard
        [
          "org.mozilla.firefox", "com.apple.Safari", "com.google.Chrome", "com.brave.Browser",
          "com.microsoft.edgemac",
        ].contains(browser),
        case .press(["space"]) = command, Apps.frontmost?.bundleIdentifier == browser
      else {
        run.finish(fail)
        return
      }
    }
    var locked: AXNode?
    var activation = PlayerActivation()
    var pausedSince: Double?
    var baseline: Double?
    var expectedSeek: Double?

    var selected = false
    var lastURL: URL?
    let pause: Set<String> = ["pause (k)", "pause (space)", "pause keyboard shortcut k"]
    let play: Set<String> = ["play (k)", "play (space)", "play keyboard shortcut k"]
    run.poll(
      opening || op == "first" || op == "selected" ? 12 : 5,
      check: {
        guard let app = Apps.frontmost, app.bundleIdentifier == browser,
          let win = Self.focusedWindow(app)
        else {
          return opening && locked == nil ? nil : ControlRun.failure("focus_changed")
        }
        if let locked, !CFEqual(locked.element, win.element) {
          return ControlRun.failure("focus_changed")
        }
        guard
          let web = win.first(
            maxNodes: 400, where: { $0.role == "AXWebArea" && Self.youtubePage($0) != nil }),
          let url = Self.youtubePage(web)
        else { return opening && locked == nil || selected ? nil : fail }
        let id = ClientSession.youtubeID(url.absoluteString)
        func valid() -> Bool {
          run.active() && Apps.frontmost?.processIdentifier == app.processIdentifier
            && Self.focusedWindow(app).map { CFEqual($0.element, win.element) } == true
            && Self.youtubePage(web) == url
        }
        if let search, !selected {
          let q = URLComponents(
            string: url.absoluteString.replacingOccurrences(of: "+", with: "%20"))?.queryItems?
            .first { $0.name == "search_query" }?.value
          guard url.path == "/results", q == search else { return locked == nil ? nil : fail }
          locked = win
          if op == "search" { return self.verified("youtube-search") }
        }
        if !selected && (op == "first" || op == "selected" && id == nil || search != nil) {
          if lastURL != nil && lastURL != url { return fail }
          locked = win
          lastURL = url
          let focused =
            op == "selected" ? AXNode.application(pid: app.processIdentifier).focused : nil
          if op == "selected" && focused?.role != "AXLink" {
            return ControlRun.failure("video_ambiguous")
          }
          let (node, ambiguous) = Self.visibleVideo(
            web, query: query, focused: focused, active: run.active)
          if ambiguous { return ControlRun.failure("video_ambiguous") }
          guard let node, let link = Self.youtubePage(node),
            let vid = ClientSession.youtubeID(link.absoluteString)
          else { return nil }
          guard valid(), Self.youtubePage(node) == link, node.enabled, node.perform(kAXPressAction)
          else { return fail }
          expected = vid
          selected = true
          return nil
        }
        guard let id, expected == nil || expected == id else {
          if selected && url == lastURL { return nil }
          return opening && locked == nil || selected && id == nil ? nil : fail
        }
        expected = id
        locked = win
        let desired: Set<String>
        let trigger: Set<String>
        switch op {
        case "seek":
          guard let offset = Int(query), (-600...600).contains(offset),
            let slider = web.first(maxNodes: 500, where: { node in
              node.role == "AXSlider" && node.pid == web.pid &&
                [node.title.lowercased(), node.label.lowercased()].contains("seek slider")
            }), let position = (slider.attr(kAXValueAttribute) as? NSNumber)?.doubleValue,
            let duration = (slider.attr(kAXMaxValueAttribute) as? NSNumber)?.doubleValue,
            duration > 0, slider.isSettable(kAXValueAttribute), valid()
          else { return fail }
          if let expectedSeek {
            return abs(position - expectedSeek) < 0.75 ? self.verified("youtube-seek") : nil
          }
          let time = offset == 0 ? 0 : min(duration, max(0, position + Double(offset)))
          guard slider.set(kAXValueAttribute, NSNumber(value: time)) else { return fail }
          expectedSeek = time
          return nil
        case "pause":
          desired = play
          trigger = pause
        case "full":
          desired = ["exit full screen (f)", "exit fullscreen (f)", "exit full screen keyboard shortcut f",
                     "exit fullscreen keyboard shortcut f"]
          trigger = ["full screen (f)", "fullscreen (f)", "full screen keyboard shortcut f",
                     "fullscreen keyboard shortcut f"]
        case "skip":
          trigger = ["skip ad", "skip ads", "skip"]
          desired = []
          if activation.pressed && Self.playerButton(web, trigger) == nil
            && Self.playerButton(web, pause) != nil
          {
            return self.verified("youtube-skip")
          }
        case "play", "selected", "first", "resume":
          desired = pause
          trigger = play
        default: return fail
        }
        guard let button = Self.playerButton(web, desired.union(trigger)), valid() else {
          return nil
        }
        let labels = [button.title.lowercased(), button.label.lowercased()]
        if desired == pause || desired == play {
          let seek = web.first(maxNodes: 280) { n in
            n.role == "AXSlider" && n.pid == web.pid
              && [n.title.lowercased(), n.label.lowercased()].contains("seek slider")
          }
          if let position = (seek?.attr(kAXValueAttribute) as? NSNumber)?.doubleValue {
            let now = ProcessInfo.processInfo.systemUptime
            if let previous = baseline, position > previous, desired == pause, valid() {
              return self.verified("youtube-progress")
            }
            if position != baseline {
              baseline = position
              pausedSince = now
            }
            if desired == pause
              && (labels.contains(where: pause.contains) || now - (pausedSince ?? now) < 1.5)
            {
              return nil
            }
            if desired == play && labels.contains(where: play.contains)
              && now - (pausedSince ?? now) < 1.2
            {
              return nil
            }
          } else if desired == pause {
            return nil
          }
        }
        if labels.contains(where: desired.contains) && valid() {
          return self.verified("youtube-player")
        }
        // Let the site finish building its controls before activating Play.
        if trigger == play && (opening || selected) {
          let now = ProcessInfo.processInfo.systemUptime
          if pausedSince == nil { pausedSince = now }
          guard now - (pausedSince ?? now) >= 0.8 else { return nil }
        }
        if labels.contains(where: trigger.contains), activation.claim() {
          guard valid(),
            [button.title.lowercased(), button.label.lowercased()].contains(
              where: trigger.contains), button.perform(kAXPressAction)
          else { return fail }

        }
        return nil
      }, error: "video_unavailable")
  }
}
