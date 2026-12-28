"""Small, explicit voice grammar shared by wake and push-to-talk."""

import re
from dataclasses import dataclass

from ..live import regions, spatial
from ..live.conditions import Condition, normal

ORDINAL = re.compile(r"(first|second|third|fourth|fifth) (button|link|search result)")


@dataclass(frozen=True)
class Target:
    name: str
    highlight: bool


def parse(text):
    parts = re.split(r",? (?:and )?then ", normal(text).rstrip(".!?"))
    if len(parts) > 3:
        return ()
    steps = []
    for part in parts:
        if match := re.fullmatch(r"wait for (.{1,100})", part):
            steps.append(Condition("for", match[1], 5))
        elif match := re.fullmatch(r"wait until (.{1,100}?) (appears|disappears|is enabled)", part):
            kind = {"appears": "for", "disappears": "gone", "is enabled": "enabled"}[match[2]]
            steps.append(Condition(kind, match[1], 5))
        elif match := re.fullmatch(r"(click|find|press) (?:the )?(.{1,100})", part):
            name = match[2]
            if len(parts) == 1 and not (
                spatial.parse(name) or regions.split_target(name)[1] or ORDINAL.fullmatch(name)
            ):
                return ()
            steps.append(Target(name, match[1] == "find"))
        else:
            return ()
    return tuple(steps)


async def point(name, elements, frame):
    label, area = regions.split_target(name)
    if not area and (request := spatial.parse(label)):
        hit = await spatial.locate(request, elements, frame)
        return hit[0].center if hit else None

    region = regions.scope(area, frame, elements) if area else regions.Region(0, 0, frame.width, frame.height)
    if not region:
        return None
    ordinal = ORDINAL.fullmatch(label)
    matches = []
    for el, center in regions.candidates(elements, region, frame):
        if ordinal:
            role = "AXButton" if ordinal[2] == "button" else "AXLink"
            if el.get("role") != role:
                continue
            if ordinal[2] == "search result" and not any(
                re.search(r"\bsearch result\b", normal(el.get(key))) for key in ("title", "label")
            ):
                continue
        elif label == "button" and area:
            if el.get("role") != "AXButton":
                continue
        elif not regions.named(el, label):
            continue
        matches.append((center, el))
    if ordinal:
        index = ("first", "second", "third", "fourth", "fifth").index(ordinal[1])
        matches.sort(key=lambda pair: pair[0][::-1])
        if len({xy for xy, _ in matches}) != len(matches):
            return None
        matches = matches[index:index + 1]
    if len(matches) == 1 and not spatial.blocked(matches[0][1]):
        return matches[0][0]
    return None
