"""Action facts scoped to a single microphone request and its child tasks."""

import asyncio
import time
from contextvars import ContextVar


class VoiceResult:
    def __init__(self):
        self.started = time.monotonic()
        self.agent = None
        self.turn = None
        self.completed = []
        self.partial = False
        self.window_name = ""
        self.preserves_window = False
        self.changed = asyncio.Event()
        self.message = ""
        self.report = ""
        self.target = ""
        self.kind = ""
        self.error = ""
        self.confirmation = ""
        self.expires = 0.0
        self.web = False
        self.web_ack = False
        self.web_visible = False
        self.close_requested = False
        self.close_verified = False

    def set_confirmation(self, decision):
        self.confirmation = decision
        self.expires = time.monotonic() + 30
        self.changed.set()

    def confirmation_reply(self):
        if self.confirmation == "denied":
            return "That didn't run. It wasn't approved on screen."
        if self.error:
            return "The action failed. Check the error on screen."
        if self.close_verified:
            return "The window closed."
        if self.confirmation == "approved":
            return "Approved, but I can't confirm the result yet."
        return "Please confirm on screen."

    def record(self, text):
        if not text or text.startswith(("Heard “", "Spark is working")):
            return
        self.message = " ".join(text.split())[:220]

    def failure(self, code):
        self.error = code or "failed"
        self.changed.set()

    def web_notice(self, mode):
        request = "the search" if self.kind == "search" else "the link"
        background = " in the background" if mode == "background" else ""
        return f"I asked the browser to open {request}{background}. I can't verify that it loaded."

    def facts(self, mode):
        if self.confirmation == "denied":
            return self.confirmation_reply()
        if self.partial:
            if self.completed:
                return " ".join(self.completed) + " I couldn't verify the next step."
            return self.report or "I couldn't verify the first step. I stopped there."
        if self.close_requested and mode in ("drive", "background"):
            if self.close_verified or self.error or self.confirmation:
                return self.confirmation_reply()
            return "I couldn't verify that the window closed."
        if self.error:
            return {"outcome": "failed", "reason": self.error, "details": "on screen"}
        if self.web and mode in ("drive", "background"):
            if mode == "drive" and self.web_ack and self.web_visible:
                if self.target == "YouTube":
                    return "YouTube is visible in the browser."
                return "I can see the requested address in the browser."
            if not self.web_ack:
                return "I couldn't verify that the browser received the request."
            if mode == "drive" and self.target == "YouTube":
                return "I couldn't confirm that YouTube opened."
            return self.web_notice(mode)
        if mode in ("drive", "background") and self.report:
            return self.report
        if self.message.startswith("Requested ·"):
            return "I couldn't confirm the result."
        if self.message.startswith("Unknown destination"):
            return "I couldn't identify the destination. Please say its full name."
        if mode in ("dry-run", "guide"):
            return {"outcome": "preview only" if mode == "dry-run" else "guidance only",
                    "action": self.kind, "target": self.target}
        # No result yet. Don't announce success or narrate an internal handoff.
        return "I couldn't verify the result."


current: ContextVar[VoiceResult | None] = ContextVar("local_voice_result", default=None)


def control_report(intent, observed, mode):
    """Only allow a client readback specific to the dispatched operation."""
    if mode not in ("drive", "background") or observed.get("verified") != "true":
        return ""
    via = observed.get("via")
    kind, op = intent.kind, intent.operation
    if kind == "named_window" and via == "ax-window":
        return {
            "close": "The window closed.", "hide": "The app is hidden.",
            "minimise": "The window is minimized.", "fullscreen": "The window is full screen.",
            "unfull": "The window is out of full screen.", "restore": "The window is active.",
            "switch": "The window is active.", "left": "The window is on the left.",
            "right": "The window is on the right.", "centre": "The window is centered.",
            "maximise": "The window is maximized.", "monitor": "The window is on the other display.",
        }.get(op, "")
    if (kind, op, via) == ("open", "activate", "app-open"):
        return "The app is active." if mode == "drive" else "The app is running."
    if (kind, op, via) == ("browser_find", "find", "ax-find"):
        return "The query is in the find bar." if intent.query else "The find bar is open."
    if (kind, op, via) == ("youtube", "search", "youtube-search"):
        return "I can see the YouTube search address."
    if via == "youtube-progress" and ((kind == "youtube" and op == "play")
                                      or (kind == "player" and op in ("first", "selected", "resume"))):
        return "YouTube playback is advancing."
    if kind == "player":
        return {
            ("pause", "youtube-player"): "The player is paused.",
            ("full", "youtube-player"): "The player is full screen.",
            ("seek", "youtube-seek"): "The player is at the requested position.",
            ("skip", "youtube-skip"): "The skip control is gone.",
        }.get((op, via), "")
    if kind == "press" and via == "core-audio" and intent.keys in (("volumeup",), ("volumedown",)):
        percent = observed.get("volume_percent")
        if isinstance(percent, str) and percent.isascii() and percent.isdigit() and len(percent) <= 3 and int(percent) <= 100:
            return f"Output volume is at {percent} percent."
    return ""


def change_report(cmd, observed):
    """Describe only the measured change, never infer an edit's contents."""
    key = "+".join(cmd.args.get("keys", [])) if cmd.verb == "press" else cmd.verb
    for change, commands, message in (
        ("field_changed", ("cmd+v", "cmd+z", "cmd+shift+z"), "The focused field changed."),
        ("clipboard_changed", ("cmd+c",), "The clipboard changed with the same text selected."),
        ("selected_all", ("cmd+a",), "All text in the field is selected."),
        ("scroll_changed", ("scroll", "home", "end", "pageup", "pagedown"), "The scroll position changed in that direction."),
        ("address_changed", ("cmd+[", "cmd+]"), "The address changed in the same tab."),
        ("tab_changed", ("cmd+t", "cmd+shift+t", "control+tab", "control+shift+tab"), "A different tab is selected."),
        ("progress", ("space",), "The player's position is advancing."),
    ):
        if key in commands and observed.get("change") == change:
            return message
    return ""
