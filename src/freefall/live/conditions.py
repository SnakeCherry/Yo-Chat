"""Bounded, read-only Accessibility checks for Live action batches."""

import asyncio
import re
from dataclasses import dataclass

from ..capture.ring import FrameRing

LINE = re.compile(r'wait_(for|gone|enabled|window|text|change)\s+"([^"\r\n]{1,120})"(?:\s+([0-9]{1,5}))?', re.I)
POLL = 0.25


class Unverified(Exception):
    """Stop the batch without retrying actions that already ran."""


def normal(value):
    return " ".join(value.casefold().split()) if isinstance(value, str) else ""


@dataclass(frozen=True)
class Condition:
    kind: str
    target: str
    seconds: float

    @classmethod
    def parse(cls, line):
        if not isinstance(line, str):
            raise Unverified("expected command lines")
        if not line.strip().lower().startswith("wait_"):
            return None
        match = LINE.fullmatch(line.strip())
        if not match or not normal(match[2]):
            raise Unverified('expected wait_for|gone|enabled|window|text|change "target" [milliseconds]')
        ms = int(match[3] or 5000)
        if not 1 <= ms <= 10000:
            raise Unverified("wait timeout must be 1–10000 ms")
        return cls(match[1].lower(), normal(match[2]), ms / 1000)

    def matches(self, observation):
        return [
            e for e in observation["elements"]
            if any(normal(e.get(k)) == self.target for k in ("title", "label", "placeholder", "id"))
        ]

    def state(self, observation):
        matches = self.matches(observation)
        if len(matches) != 1:
            raise Unverified("change check needs one named control")
        e = matches[0]
        return tuple(e.get(k) for k in ("role", "id", "title", "label", "value", "enabled", "x", "y", "w", "h"))

    async def verify(self, resolver, session, before=None, *, check=None):
        try:
            async with asyncio.timeout(self.seconds):
                previous_app = None
                last_wake = 0.0
                while True:
                    if check:
                        check()
                    table = resolver.elements.latest if resolver.elements is not None else None
                    ring = getattr(session, "ring", None)
                    generation = ring.changes if isinstance(ring, FrameRing) else None
                    obs = await observe(session, optional=True)
                    if obs is None:
                        previous_app = None
                        await asyncio.sleep(POLL)
                        continue
                    if check:
                        check(obs)
                    app = normal(obs.get("app"))
                    matches = self.matches(obs)
                    if self.kind == "for" and matches:
                        return
                    if self.kind == "enabled" and len(matches) == 1 and matches[0].get("enabled") is True:
                        return
                    if self.kind == "window" and app == self.target:
                        return
                    if self.kind == "text" and any(
                        self.target in normal(e.get(k)) for e in obs["elements"] for k in ("title", "label", "value")
                    ):
                        return
                    if self.kind == "gone":
                        visible = matches or any(normal(e.get("value")) == self.target for e in obs["elements"])
                        absent = obs.get("complete") is True and obs["elements"] and not visible
                        if absent and previous_app == app:
                            return
                        previous_app = app if absent else None
                    if self.kind == "change":
                        if before is None:
                            self.state(obs)
                            before = obs
                        elif app != normal(before.get("app")):
                            raise Unverified("application changed during verification")
                        elif matches and self.state(obs) != self.state(before):
                            return
                    # Pushed tables wake a fresh query, never authorise an action.
                    if resolver.elements is None and generation is not None and self.kind != "gone":
                        # Snapshot before the query to catch a push during AX traversal.
                        # Limit re-queries during scrolling or video to 10/s.
                        await ring.wait_for(lambda _: ring.changes != generation, timeout=POLL)
                        remaining = last_wake + min(POLL, 0.1) - asyncio.get_running_loop().time()
                        if remaining > 0:
                            await asyncio.sleep(remaining)
                        last_wake = asyncio.get_running_loop().time()
                    elif resolver.elements is None:
                        await asyncio.sleep(POLL)
                    else:
                        try:
                            async with asyncio.timeout(POLL):
                                await resolver.elements.next_table(table)
                        except TimeoutError:
                            pass
        except TimeoutError:
            raise Unverified(f"wait_{self.kind} timed out") from None


async def observe(session, optional=False):
    def blocked():
        return session.stopping or session.frames_held is not None or session.guard_tripped()

    if blocked() or "ax.query" not in session.capabilities:
        raise Unverified("screen observation unavailable")
    reply = await session.ax_snapshot()
    if blocked():
        raise Unverified("screen observation interrupted")
    if not reply or not normal(reply.get("app")) or not any(
        len(r) == 4 and all(type(v) is int for v in r) and min(r[2:]) > 0 for r in reply.get("windows", [])
    ):
        if optional:
            return None
        raise Unverified("no observable app window")
    return reply
