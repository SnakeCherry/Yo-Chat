"""Resolve a spoken target ("the search field", "the second result") to a point.

Order, cheapest first:
1. the accessibility tree from the client (zero model cost, a few ms);
2. local Vision OCR on the session frame, then an optional text chooser;
3. a grounding model on the newest frame (configurable: Gemini computer use,
   any vision model through a provider spec, or a local MLX/LM Studio server
   through `openai-compatible:` / `lmstudio:`).

The live model never sends raw coordinates it is unsure of: it names the
target and this module finds it.
"""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable

from ..assistant import locate, ocr
from ..commands import POINTER, Command, element_name, parse_line
from ..elements import ElementStore, ElementTable
from ..providers.base import Message
from ..types import Frame
from . import regions
from . import spatial

TEXT_ROLES = {"AXTextField", "AXTextArea", "AXSearchField", "AXComboBox"}
BUTTON_ROLES = {
    "AXButton",
    "AXMenuButton",
    "AXPopUpButton",
    "AXLink",
    "AXCheckBox",
    "AXRadioButton",
    "AXTab",
    "AXMenuItem",
}
ROLE_WORDS: dict[str, set[str]] = {
    "field": TEXT_ROLES,
    "box": TEXT_ROLES,
    "input": TEXT_ROLES,
    "textbox": TEXT_ROLES,
    "searchbox": TEXT_ROLES,
    "bar": TEXT_ROLES,
    "button": BUTTON_ROLES,
    "link": {"AXLink"},
    "checkbox": {"AXCheckBox"},
    "tab": {"AXTab", "AXRadioButton"},
    "menu": {"AXMenuItem", "AXMenuButton", "AXPopUpButton", "AXMenuBarItem"},
}
ORDINALS = {
    "first": 1,
    "1st": 1,
    "second": 2,
    "2nd": 2,
    "third": 3,
    "3rd": 3,
    "fourth": 4,
    "4th": 4,
    "fifth": 5,
    "5th": 5,
    "sixth": 6,
    "6th": 6,
    "seventh": 7,
    "eighth": 8,
    "ninth": 9,
    "tenth": 10,
    "last": -1,
}
STOP = {
    "the",
    "a",
    "an",
    "on",
    "in",
    "of",
    "to",
    "at",
    "for",
    "please",
    "that",
    "this",
    "it",
    "one",
    "item",
    "element",
    "named",
    "called",
    "labeled",
    "with",
    "list",
    "page",
    "screen",
    "window",
    "click",
    "open",
    "press",
    "tap",
}
INTERACTIVE = (
    TEXT_ROLES | BUTTON_ROLES | {"AXCell", "AXRow", "AXMenuBarItem", "AXDisclosureTriangle", "AXImage", "AXStaticText"}
)


def words(text: str) -> list[str]:
    out = []
    for w in re.findall(r"[a-z0-9]+", text.lower()):
        out.append(w[:-1] if len(w) > 3 and w.endswith("s") and not w.endswith("ss") else w)
    return out


def frame_key(frame: Frame | None):
    if frame is None:
        return None
    return (frame.display, frame.width, frame.height, hashlib.sha256(frame.jpeg).digest())


@dataclass
class Found:
    x: int
    y: int
    label: str
    via: str  # "ax" | "ax+choice" | "ocr" | "grounder:<name>"
    ms: float
    score: float = 1.0
    role: str = ""
    ocr_frame: tuple | None = None

    def current(self, frame: Frame | None) -> bool:
        return self.ocr_frame is None or self.ocr_frame == frame_key(frame)

    def as_dict(self) -> dict[str, Any]:
        return {"x": self.x, "y": self.y, "label": self.label, "via": self.via, "ms": round(self.ms, 1)}


def candidate_text(c: dict) -> str:
    return " ".join(str(c.get(k) or "") for k in ("title", "label", "placeholder", "id", "value"))


def describe(c: dict) -> str:
    name = next((c[k] for k in ("title", "label", "placeholder", "id") if c.get(k)), "")
    return f"{c.get('role', '')} '{name}'".strip()


def score_candidate(target_words: list[str], roles: set[str] | None, c: dict) -> float:
    cw = set(words(candidate_text(c)))
    if not target_words:
        s = 0.6 if roles else 0.0
    else:
        hit = sum(
            1 for w in target_words if w in cw or any(x.startswith(w) or w.startswith(x) for x in cw if len(x) > 2)
        )
        s = hit / len(target_words)
    role = c.get("role", "")
    if roles:
        s = s + 0.3 if role in roles else s * 0.5
    if role == "AXStaticText":
        s *= 0.8
    elif role not in INTERACTIVE:
        s *= 0.6
    if c.get("w", 1) <= 0 or c.get("h", 1) <= 0:
        s = 0.0
    return min(s, 1.0)


def match_ax(target: str, candidates: list[dict], threshold: float = 0.5) -> tuple[dict, float] | None:
    """Best AX candidate for a description, with ordinals ("second result")."""
    candidates = [c for c in candidates if locate.available(c)]
    toks = words(target)
    ordinal = next((ORDINALS[t] for t in toks if t in ORDINALS), None)
    roles: set[str] | None = None
    for t in toks:
        if t in ROLE_WORDS:
            roles = (roles or set()) | ROLE_WORDS[t]
    content = [t for t in toks if t not in STOP and t not in ORDINALS and t not in ROLE_WORDS]
    if ordinal is None and not roles:
        named = locate.named_matches(target, dict(enumerate(candidates)))
        foreground = [match for match in named if candidates[match[0]].get("layer")]
        named = foreground or named
        if len(named) > 1:
            return None
        if len(named) == 1:
            c = candidates[named[0][0]]
            if c.get("w", 0) > 0 and c.get("h", 0) > 0:
                return c, 1.0
    scored = [(score_candidate(content, roles, c), c) for c in candidates]
    scored = [(s, c) for s, c in scored if s > 0]
    if not scored:
        return None
    best = max(s for s, _ in scored)
    if best < threshold:
        return None
    if ordinal is None:
        # Equal matches: what sits in an open menu, popover, sheet or dialog
        # wins (it is on top; the one behind may be covered), then the higher.
        s, c = max(scored, key=lambda sc: (sc[0], bool(sc[1].get("layer")), -sc[1].get("y", 0)))
        return c, s
    # Ordinals: among good matches, keep the most common role (rows of
    # results rather than the heading that also says "results"), then count
    # in reading order.
    group = [(s, c) for s, c in scored if s >= best - 0.15]
    counts: dict[str, int] = {}
    for _, c in group:
        counts[c.get("role", "")] = counts.get(c.get("role", ""), 0) + 1
    role = max(counts, key=lambda r: (counts[r], r in INTERACTIVE and r != "AXStaticText"))
    group = sorted(
        (c for _, c in group if c.get("role", "") == role), key=lambda c: (round(c.get("y", 0) / 8), c.get("x", 0))
    )
    if not group:
        return None
    i = len(group) - 1 if ordinal == -1 else ordinal - 1
    if i >= len(group):
        return None
    return group[i], best


class ProviderGrounder:
    """Ask a vision model for one `click X Y` line on the newest frame.

    Works with `gemini-computer-use:<model>` (native computer-use actions on
    a 0-999 grid, mapped back to frame pixels by the adapter), any provider
    that takes images, and local servers (MLX via `mlx_vlm.server` or LM
    Studio) through `openai-compatible:` / `lmstudio:` specs.
    """

    def __init__(self, spec: str, config):
        from ..providers import get_provider

        self.spec = spec
        self.provider = get_provider(spec, config)
        self.name = spec
        self.calls = 0
        self.input_tokens = 0
        self.output_tokens = 0

    async def locate(self, target: str, frame: Frame) -> tuple[int, int] | None:
        from ..commands import GRID, NORM1000, coordinate_space, grid_to_frame

        grid = coordinate_space(self.provider) == NORM1000  # e.g. Gemini models point on a 0-1000 grid
        units = (
            f"on a 0-{GRID} grid (0 0 top-left, {GRID} {GRID} bottom-right)"
            if grid
            else f"in screenshot pixels (the screenshot is {frame.width}x{frame.height})"
        )
        prompt = (
            f"Click the center of: {target}.\n"
            f'Reply with exactly one line `click X Y` {units}, or `say "not found"` if it is not visible.'
        )
        msgs = [
            Message("system", "You are a GUI grounding model. Output one command line only."),
            Message("user", prompt),
        ]
        text = ""
        self.calls += 1
        async for chunk in self.provider.stream(msgs, images=[frame], max_tokens=200):
            text += chunk
        t = getattr(self.provider, "timing", None)
        self.input_tokens += getattr(t, "input_tokens", 0) or 0
        self.output_tokens += getattr(t, "output_tokens", 0) or 0
        for line in text.splitlines():
            if grid:
                p = parse_line(line, width=GRID + 1, height=GRID + 1)
                p = grid_to_frame(p, frame.width, frame.height) if isinstance(p, Command) else p
            else:
                p = parse_line(line, width=frame.width, height=frame.height)
            if isinstance(p, Command) and p.verb in POINTER and "x" in p.args:
                return int(p.args["x"]), int(p.args["y"])
        return None


AxQuery = Callable[[], Awaitable[list[dict] | None]]
AX_POLL_S = 0.25


class Resolver:
    """Tiers: AX -> local OCR -> a choice question over the numbered
    AX table (Decisions API, text only) -> pixel grounder on the frame."""

    def __init__(
        self,
        ax_query: AxQuery | None,
        grounder: ProviderGrounder | None,
        frame: Callable[[], Frame | None],
        chooser=None,
        max_choices: int = 40,
        *,
        elements: ElementStore | None = None,
    ):
        self.ax_query = ax_query
        self.elements = elements
        self.grounder = grounder
        self.frame = frame
        self.chooser = chooser  # a Decider; None disables the choice tier
        self.last_region_hit = None
        self._ocr_entry = self._ocr_expiry = None
        self.icon_cache = spatial.IconCache()
        self.max_choices = max_choices
        self.stats = {"ax": 0, "ocr": 0, "ax_choice": 0, "grounder": 0, "miss": 0}

    def _found(self, c: dict, via: str, t0: float, score: float) -> Found:
        return Found(
            int(c["x"] + c["w"] / 2),
            int(c["y"] + c["h"] / 2),
            describe(c),
            via,
            (time.perf_counter() - t0) * 1000,
            score,
            c.get("role", ""),
        )

    async def _choose(self, target: str, cands: list[dict]) -> dict | None:
        from ..decide.base import Question

        usable = [c for c in cands if c.get("w", 0) > 0 and c.get("h", 0) > 0][: self.max_choices]
        if not usable:
            return None
        # Reading order, numbered, so "second" and "below X" are answerable.
        usable.sort(key=lambda c: (round(c.get("y", 0) / 8), c.get("x", 0)))
        options = [
            f"{i + 1}. {describe(c)}" + (f" = {c['value'][:40]!r}" if c.get("value") else "")
            for i, c in enumerate(usable)
        ]
        options.append("none of these")
        q = Question(
            name="target",
            kind="choice",
            instructions=f"Elements of the app on screen, in reading order (top to bottom). Which one does the user mean by: {target!r}?",
            options=options,
        )
        try:
            async with asyncio.timeout(6):
                answers = await self.chooser.decide([q])
        except Exception:
            return None
        a = answers[0] if answers else None
        if a is None or not a.choice or a.choice == "none of these":
            return None
        p = (a.probabilities or {}).get(a.choice, a.confidence if a.confidence is not None else 1.0)
        if p is not None and p < 0.4:
            return None
        return usable[options.index(a.choice)] if a.choice in options else None

    async def _wait_for_retry(self, target: str, previous: ElementTable | None, delay: float) -> None:
        """A matching push wakes a fresh AX query; never act on the pushed coordinates."""
        if self.elements is None:
            await asyncio.sleep(delay)
            return
        try:
            async with asyncio.timeout(delay):
                while True:
                    previous = await self.elements.next_table(previous)
                    if match_ax(target, list(previous.elements.values())):
                        return
        except TimeoutError:
            pass  # The table can be truncated or the client may not push one.

    def count(self, name, amount=1):
        self.stats[name] = self.stats.get(name, 0) + amount

    async def region_context(self, name, frame):
        key = frame_key(frame)
        elements = await self.ax_query() if self.ax_query else []
        if elements is None or frame_key(self.frame()) != key:
            return None
        region = regions.scope(name, frame, elements)
        if region is None:
            return None
        return key, region, list(regions.candidates(elements, region, frame))

    async def region_image(self, region, frame, key):
        tile = await asyncio.to_thread(region.crop, frame)
        if tile is None or frame_key(self.frame()) != key:
            return None
        self.count("region_images")
        self.count("pixels_avoided", frame.width * frame.height - tile.width * tile.height)
        return tile

    async def find_region(self, target, name):
        started = time.perf_counter()
        frame = self.frame()
        if not frame or not target.strip():
            return None
        context = await self.region_context(name, frame)
        if not context:
            return None
        key, region, candidates = context
        hits = [(el, pt) for el, pt in candidates if regions.named(el, target)]
        if hits:
            if len(hits) != 1 or hits[0][0].get("enabled") is False:
                return None
            point, via = hits[0][1], "region_ax"
        else:
            if not self.grounder:
                return None
            cache_key = (key, frame.seq, region, target)
            if self.last_region_hit and self.last_region_hit[0] == cache_key:
                point, via = self.last_region_hit[1], "region_cache"
            else:
                tile = await self.region_image(region, frame, key)
                if not tile:
                    return None
                try:
                    async with asyncio.timeout(15):
                        local = await self.grounder.locate(target, tile)
                    point = region.project(local) if local else None
                except Exception:
                    return None
                if point is None or frame_key(self.frame()) != key:
                    return None
                self.last_region_hit = (cache_key, point)
                via = "region_grounder"
        if any(el.get("enabled") is False and regions.box(el, frame).contains(point) for el, _ in candidates):
            return None
        self.count(via)
        return Found(*point, target, via, (time.perf_counter()-started)*1000, ocr_frame=key)

    async def _spatial(self, target, request, started):
        # Resolve the whole description before fuzzy AX matching can select
        # the anchor itself. An ambiguous match must not become a guess.
        frame = self.frame()
        if frame is None:
            return None
        key = frame_key(frame)
        elements = await self.ax_query() if self.ax_query else []
        if elements is None or ((latest := self.frame()) is not frame and frame_key(latest) != key):
            return None
        result = await spatial.locate(request, elements, frame, self.icon_cache, key)
        if result is None or ((latest := self.frame()) is not frame and frame_key(latest) != key):
            return None
        box, via = result
        self.stats[via] = self.stats.get(via, 0) + 1
        return Found(*box.center, target, via, (time.perf_counter() - started) * 1000, ocr_frame=key)

    def _forget_ocr(self):
        if self._ocr_expiry:
            self._ocr_expiry.cancel()
        self._ocr_entry = self._ocr_expiry = None

    async def _ocr(self, target: str, t0: float) -> Found | None:
        request = f"click {target}"
        if not ocr.safe_phrase(request):
            return None
        frame = self.frame()
        if frame is None:
            self._forget_ocr()
            return None
        key = frame_key(frame)
        scope = (key, frame.meta.get("hold_generation"), frame.meta.get("display"))
        try:
            entry = self._ocr_entry
            if entry and entry[0] == scope and time.monotonic() < entry[1]:
                data = entry[2]
                self.count("ocr_cache")
            else:
                self._forget_ocr()
                async with asyncio.timeout(3):
                    data = await asyncio.to_thread(ocr.read_frame, frame)
                latest = self.frame()
                if not latest or (frame_key(latest), latest.meta.get("hold_generation"),
                                  latest.meta.get("display")) != scope:
                    return None
                if data:
                    self._forget_ocr()
                    self._ocr_entry = (scope, time.monotonic() + 2, data)
                    self._ocr_expiry = asyncio.get_running_loop().call_later(2, self._forget_ocr)
            result = ocr.plan(data, request) if data else None
        except Exception:
            self._forget_ocr()
            return None
        if not result or result[0] != "click" or ocr.RISKY.search(result[3]):
            return None
        _, x, y, _ = result
        if not (0 <= x < frame.width and 0 <= y < frame.height):
            return None
        return Found(x, y, target, "ocr", (time.perf_counter() - t0) * 1000, 0.8, ocr_frame=key)

    async def find(self, target: str, *, wait_s: float = 1.5) -> Found | None:
        """AX first (retrying briefly: the element may be about to appear),
        then local OCR, text choice and the grounder."""
        target, region = regions.split_target(target)
        label = regions.normal(target).removeprefix("the ")
        if regions.ORDINAL.fullmatch(label) or (region and label == "button"):
            started = time.perf_counter()
            frame = self.frame()
            if not frame or not self.ax_query:
                return None
            elements = await self.ax_query()
            key = frame_key(frame)
            current = self.frame()
            if not elements or (current is not frame and frame_key(current) != key):
                return None
            point = regions.select(label, region, elements, frame)
            if not point:
                return None
            self.count("ax_ordered")
            return Found(*point, target, "ax_ordered", (time.perf_counter()-started)*1000, ocr_frame=key)
        if region:
            return await self.find_region(target, region)
        t0 = time.perf_counter()
        if request := spatial.parse(target):
            hit = await self._spatial(target, request, t0)
            if hit is None:
                self.stats["miss"] += 1
            return hit
        deadline = t0 + wait_s
        cands: list[dict] | None = None
        blocked = []
        while self.ax_query is not None:
            # A table can arrive while the client is answering ax.query.
            previous = self.elements.latest if self.elements is not None else None
            cands = await self.ax_query()
            if cands is None:  # client cannot answer AX queries
                break
            blocked = [c for c in cands if not locate.available(c)]
            cands = [c for c in cands if locate.available(c)]
            m = match_ax(target, cands)
            if m:
                c, s = m
                self.stats["ax"] += 1
                return self._found(c, "ax", t0, s)
            remaining = deadline - time.perf_counter()
            if remaining <= 0:
                break
            await self._wait_for_retry(target, previous, min(AX_POLL_S, remaining))
        phrase = ocr.safe_phrase(f"click {target}")
        if phrase and any(locate.words(element_name(c)) == locate.words(phrase) for c in blocked):
            self.stats["miss"] += 1
            return None
        hit = await self._ocr(target, t0)
        if hit:
            self.stats["ocr"] += 1
            return hit
        if cands and self.chooser is not None:
            c = await self._choose(target, cands)
            if c is not None:
                self.stats["ax_choice"] += 1
                return self._found(c, "ax+choice", t0, 0.8)
        frame = self.frame()
        if self.grounder is not None and frame is not None:
            try:
                async with asyncio.timeout(15):
                    pt = await self.grounder.locate(target, frame)
            except Exception:
                pt = None
            if pt:
                self.stats["grounder"] += 1
                return Found(
                    pt[0], pt[1], target, f"grounder:{self.grounder.name}", (time.perf_counter() - t0) * 1000, 0.7
                )
        self.stats["miss"] += 1
        return None
