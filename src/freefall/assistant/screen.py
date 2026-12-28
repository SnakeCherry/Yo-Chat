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
