"""Action facts scoped to a single microphone request and its child tasks."""

import asyncio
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

    def record(self, text):
        if not text or text.startswith(("Heard “", "Spark is working")):
            return
        self.message = " ".join(text.split())[:220]
        self.changed.set()

    def failure(self, code):
        self.error = code or "failed"
        self.changed.set()

    def facts(self, mode):
        if self.error:
            return {"outcome": "failed", "reason": self.error, "details": "on screen"}
        if self.message:
            return {"result": self.message, **({"window": self.window_name} if self.window_name else {})}
        if mode in ("dry-run", "guide"):
            return {"outcome": "preview only" if mode == "dry-run" else "guidance only",
                    "action": self.kind, "target": self.target}
        # No result yet. Don't announce success or narrate an internal handoff.
        return {}


current: ContextVar[VoiceResult | None] = ContextVar("local_voice_result", default=None)
