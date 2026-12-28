"""Small, untrusted control lists for explicit shared-app press requests."""

import json
import re
from dataclasses import dataclass

from ..commands import element_role

ROLES = {"AXButton", "AXLink", "AXTab", "AXMenuItem", "AXMenuButton", "AXRadioButton", "AXCheckBox"}
STEP = re.compile(r"(?:please )?(?:click|press|tap|select) (?:on )?(?:the )?([\w '’.-]{1,64})", re.I)
UNSUPPORTED = re.compile(r"\b(and|or|if|not|unless|before|after|then|except|above|below|next to|left|right)\b", re.I)


def parse_steps(task):
    parts = re.split(r",?\s+(?:and )?then\s+", task.strip().rstrip(".!"), flags=re.I)
    if len(parts) > 4:
        return ()
    steps = []
    for part in parts:
        match = STEP.fullmatch(part)
        if not match or UNSUPPORTED.search(match[1]):
            return ()
        steps.append(match[1].strip())
    return tuple(steps)


@dataclass(frozen=True)
class Choice:
    target: str
    number: int
    controls: str


def choose(target, table, frame):
    """Keep native IDs. Never promote a partial match to a press."""
    if not table or table.truncated or table.frame_seq != frame.seq or not table.fits(frame.width, frame.height):
        return None
    words = set(target.casefold().split())
    matches, related = [], []
    for n, el in table.elements.items():
        if el.get("role") not in ROLES or el.get("hidden") or el.get("secure"):
            continue
        name = (el.get("title") or el.get("label") or "").strip()
        if not name or len(name) > 64 or not name.isprintable():
            continue
        row = [n, element_role(el), name]
        if name.casefold() == target.casefold():
            if el.get("enabled") is False:
                return None
            matches.append(row)
        elif el.get("enabled", True) and words.intersection(name.casefold().split()):
            related.append(row)
    if len(matches) != 1:
        return None
    controls = json.dumps(matches + related[:7], ensure_ascii=False, separators=(",", ":"))
    return Choice(target, matches[0][0], controls)
