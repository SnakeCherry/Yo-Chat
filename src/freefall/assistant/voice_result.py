"""Action facts scoped to a single microphone request and its child tasks."""

import asyncio
import time
from contextvars import ContextVar


class VoiceResult:
    def __init__(self):
        self.agent = None
        self.window_name = ""
        self.preserves_window = False
        self.changed = asyncio.Event()
        self.message = ""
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
        self.changed.set()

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
        if self.kind == "screen":
            return self.message or "I don't have a confirmed result yet."
        if self.message.startswith("Requested ·"):
            return "The request was sent, but I couldn't confirm the result."
        if self.message.startswith("Unknown destination"):
            return "I couldn't identify the destination. Please say its full name."
        if self.message:
            return {"result": self.message, **({"window": self.window_name} if self.window_name else {})}
        if mode in ("dry-run", "guide"):
            return {"outcome": "preview only" if mode == "dry-run" else "guidance only",
                    "action": self.kind, "target": self.target}
        # No result yet. Don't announce success or narrate an internal handoff.
        return {}


current: ContextVar[VoiceResult | None] = ContextVar("local_voice_result", default=None)
