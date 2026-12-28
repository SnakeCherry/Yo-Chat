"""Resolve explicit spatial descriptions without guessing from shared words."""

import asyncio
import math
import re
from dataclasses import dataclass

from .icons import Box, detect

ALIASES = {
    "gear": {"gear", "cog", "settings", "preferences"},
    "search": {"search", "magnifying glass"},
    "plus": {"plus", "add"},
    "profile": {"profile", "profile picture", "avatar", "account picture"},
}
RELATION = re.compile(r"\s+(?:to the )?(left of|right of|above|below|next to|beside|near)\s+")


def label(text):
    text = " ".join(text.casefold().split())
    text = re.sub(r"^(?:the |my |little |small )+", "", text)
    return re.sub(r" (?:icon|button)$", "", text)


def canonical(name):
    return next((key for key, names in ALIASES.items() if name in names), name)


@dataclass(frozen=True)
class Request:
    target: str
    relation: str = ""
    anchor: str = ""


def parse(text):
    text = " ".join(text.casefold().split())
    parts = RELATION.split(text, maxsplit=1)
    target = canonical(label(parts[0]))
    if len(parts) == 3:
        return Request(target, parts[1], canonical(label(parts[2])))
    if target in ("gear", "search", "plus") and (
        text.endswith(" icon") or label(text) in ("gear", "cog", "magnifying glass", "plus")
    ):
        return Request(target)
    return None


def nearest(boxes, anchor, relation):
    """Require edge separation and cross-axis alignment for directional words."""
    ranked = []
    for box in set(boxes):
        dx, dy = (a - b for a, b in zip(box.center, anchor.center))
        gap_x = abs(dx) - (box.w + anchor.w) / 2
        gap_y = abs(dy) - (box.h + anchor.h) / 2
        if gap_x < 0 and gap_y < 0:
            continue
        if relation in ("left of", "right of"):
            if (dx > 0) != (relation == "right of") or gap_x < 0 or gap_y > 4:
                continue
        if relation in ("above", "below"):
            if (dy > 0) != (relation == "below") or gap_y < 0 or gap_x > 4:
                continue
        distance = math.hypot(max(0, gap_x), max(0, gap_y))
        if relation in ("next to", "beside", "near") and distance > 2 * max(24, min(anchor.w, anchor.h)):
            continue
        ranked.append((distance, box))
    ranked.sort(key=lambda pair: pair[0])
    if not ranked or (len(ranked) > 1 and ranked[1][0] - ranked[0][0] <= max(4, ranked[0][0] * 0.2)):
        return None
    return ranked[0][1]


def bounds(el, frame):
    coords = [el.get(k) for k in ("x", "y", "w", "h")]
    if not all(type(v) is int for v in coords):
        return None
    x, y, w, h = coords
    if min(x, y) < 0 or min(w, h) <= 0 or x + w > frame.width or y + h > frame.height:
        return None
    return Box(x, y, w, h)


def matches(el, name):
    return any(canonical(label(v)) == name for key in ("title", "label", "help", "placeholder")
               if isinstance(v := el.get(key), str) and v.strip())


def blocked(el):
    return el.get("enabled") is False or el.get("secure") or el.get("subrole") == "AXSecureTextField"


def contains(box, point):
    x, y = point
    return box.x <= x < box.x + box.w and box.y <= y < box.y + box.h


class IconCache:
    """Per-session, one frame, at most three kinds. Store boxes, never images."""

    def __init__(self):
        self.key = None
        self.hits = {}

    async def lookup(self, frame, key, kind):
        if key != self.key:
            self.key = key
            self.hits.clear()
        if kind not in self.hits:
            hits = await asyncio.to_thread(detect, frame, kind)
            if key != self.key:
                return []
            self.hits[kind] = hits
        return self.hits[kind]


async def locate(request, elements, frame, cache=None, key=None):
    if not request.target or (request.relation and not request.anchor):
        return None
    visible = [(el, box) for el in elements if not el.get("hidden") and (box := bounds(el, frame))]
    anchor = None
    if request.relation:
        anchors = {box for el, box in visible if not blocked(el) and matches(el, request.anchor)}
        if len(anchors) != 1:
            return None
        anchor = anchors.pop()

    named = [(el, box) for el, box in visible if matches(el, request.target)]
    via = "ax_spatial"
    if named:
        boxes = {box for el, box in named if not blocked(el) and el.get("role") not in
                 ("AXTextArea", "AXSearchField", "AXTextField", "AXComboBox")}
    elif request.target in ("gear", "search", "plus"):
        via = "icon"
        if cache is not None and key is not None:
            boxes = set(await cache.lookup(frame, key, request.target))
        else:
            boxes = set(await asyncio.to_thread(detect, frame, request.target))
    else:
        return None
    if anchor:
        hit = nearest(boxes, anchor, request.relation)
    else:
        hit = boxes.pop() if len(boxes) == 1 else None
    if not hit or any(blocked(el) and contains(box, hit.center) for el, box in visible):
        return None
    return hit, via
