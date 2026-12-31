"""Resolve voice follow-ups against a window verified by this live client."""

import re
from dataclasses import dataclass

from . import controls


@dataclass(frozen=True)
class Window:
    reference: str
    name: str
    expires: float


def followup(router, text):
    """Match a complete utterance. Never rewrite quoted, negated or compound commands."""
    phrase = router.strip(text).casefold().strip(" .!?,")
    phrase = re.sub(r"^(?:actually|instead|on second thought|now|then)[, ]+", "", phrase)
    phrase = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", phrase)
    phrase = re.sub(r"(?:,? please| instead| again)$", "", phrase)
    if re.fullmatch(r"bring (?:it|that|that window) back", phrase):
        phrase = "restore it"
    if not re.fullmatch(
        r"(?:close|hide|restore|unhide|minimi[sz]e|maximi[sz]e|switch to|full ?screen|"
        r"(?:move|tile|snap)) (?:it|that|that window|that app)(?: to the (?:left|right))?", phrase
    ):
        return None
    phrase = re.sub(r"\bthat(?: window| app)?\b", "it", phrase)
    intent = controls.match(router, phrase, None, None)
    if intent and intent.kind == "named_window" and intent.text == "recent":
        return intent
    return None
