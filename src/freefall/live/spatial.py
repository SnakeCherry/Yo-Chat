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
