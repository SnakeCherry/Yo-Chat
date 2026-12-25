"""Say a name, press the thing with that name. A lookup in the accessibility table, no model.

Tiers, in order, each of which must be unambiguous:
  1. the whole name matches ("applied security" -> "Applied Security")
  2. every word you said is a word of one name ("applied security" -> "COMP3562 Applied Security 2025-26")
If a tier has several candidates the answer is a short list to choose from, never a guess.
"""

import re

from ..commands import element_name
from ..instant import Intent

PRESSABLE = {
    "AXButton", "AXLink", "AXTab", "AXMenuItem", "AXMenuButton", "AXPopUpButton",
    "AXCheckBox", "AXRadioButton", "AXDisclosureTriangle", "AXCell", "AXRow",
}
VERBS = r"(?:click|press|tap|select|choose|open|go to|pick)"
REQUEST = re.compile(
    rf"(?:please )?{VERBS}(?: on)?(?: the)? ([\w ’'\-.&:()]{{1,80}}?)(?: (?:button|link|tab|menu item|option|folder|module))?[.!]?",
    re.I,
)
COMPOUND = re.compile(r"\b(and|then|or|before|after|if|unless|not|never|don['’]t)\b", re.I)
FILLER = {"the", "a", "an", "my", "this", "that", "on", "to", "of"}
MAX_LISTED = 4


def words(text):
    return [w for w in re.findall(r"[\w]+", text.casefold()) if w not in FILLER]


def find(request, table):
    """An Intent for the one matching element, a clarify listing candidates, or None."""
    if not table or table.truncated or not (m := REQUEST.fullmatch(request.strip())):
        return None
    if COMPOUND.search(m[1]):
        return None
    want = words(m[1])
    if not want:
        return None
    candidates = [
        (i, element_name(e)) for i, e in table.elements.items()
        if e.get("role") in PRESSABLE and e.get("enabled", True) and element_name(e)
    ]
    exact = [(i, n) for i, n in candidates if words(n) == want]
    loose = [(i, n) for i, n in candidates if set(want) <= set(words(n))]
    for tier in (exact, loose):
        if len(tier) == 1:
            return Intent("element", text=str(tier[0][0]))
        if len(tier) > 1:
            names = list(dict.fromkeys(n for _, n in tier))
            if len(names) == 1:  # same label twice: a name cannot tell them apart, so leave it to the screen model
                return None
            shown = " · ".join(names[:MAX_LISTED]) + (" …" if len(names) > MAX_LISTED else "")
            return Intent("clarify", text=f"Several matches · {shown}. Say more of the name.")
    return None
