"""Verified prerequisites for compound local microphone requests."""

import re

from .. import instant
from . import controls

EDITORS = {"com.apple.Notes", "com.apple.TextEdit", "com.apple.iWork.Pages"}


async def editor_request(router, text):
    match = re.fullmatch(r"(?:please )?((?:open|launch) .+?)[, ]+(?:and then|and|then) type (.+)", text, re.I)
    if not match:
        return None
    await controls.warm_catalog()
    launch = controls.match(router, match[1], None, None)
    body = match[2]
    if (not launch or launch.operation != "activate" or launch.query not in EDITORS
            or not controls.allowed(body) or not body.strip()):
        return instant.Intent("clarify", text="Open an editor and focus the field before asking me to type.")
    return instant.Intent("sequence", steps=(launch, instant.Intent("type", text=body)))


def supports(step, previous):
    if step.kind == "type":
        return previous is not None and previous.operation == "activate" and previous.query in EDITORS
    if step.kind == "open":
        return step.web_request or step.operation == "activate"
    if step.kind in ("scroll", "repeat"):
        return True
    if step.kind == "press":
        return step.keys in (("volumeup",), ("volumedown",))
    if step.kind == "media":
        return step.keys == ("space",)
    return step.kind in ("browser", "edit") and step.keys in {
        ("cmd", "a"), ("cmd", "c"),
        ("pageup",), ("pagedown",), ("home",), ("end",), ("control", "tab"), ("control", "shift", "tab"),
    }


async def run(session, brain, steps, lines, feedback):
    """Re-run the ordinary gate for every step. Never replay a mutation."""
    if (session.mode != "drive" or session.target_app or session.private_capture or session.local
            or not session.owner or len(lines) != len(steps)
            or not all(supports(step, steps[i - 1] if i else None) for i, step in enumerate(steps))
            or any(step.kind == "type" for step in steps) and "assistant.pinnedInsertion" not in session.capabilities):
        feedback.report = "I can't verify every step. Please ask for one action at a time."
        return False
    sink = brain.executor
    for i, (step, line) in enumerate(zip(steps, lines)):
        if session.guard_tripped() or session.stopping or brain.interrupted.is_set():
            return False
        if feedback.turn is not None and (feedback.agent is not session.live
                                          or getattr(session.live.backend, "turn", None) != feedback.turn):
            return False
        sink.required_window = None
        if step.kind == "type":
            ref = getattr(sink, "window_ref", None)
            if not isinstance(ref, str) or not re.fullmatch(r"voice-window-[a-fA-F0-9-]{36}", ref):
                return False
            sink.required_window = ref
        sink.browser_bundle = step.text if step.kind == "browser" else None
        sink.edit_bundle = step.text if step.kind in ("edit", "media") else None
        sink.scoped_kind = step.kind
        sink.voice_intent = step
        sink.local_control = brain.gate.local_control = step if step.operation else None
        sink.control_report = ""
        sink.visible_web_url = None
        start = len(brain.timings)
        await brain.raw([line], stop_on_error=True)
        if len(brain.timings) != start + 1:
            return False
        result = brain.timings[-1].extra
        if result.get("error") or result.get("verdict") == "deny":
            return False
        proof = sink.control_report
        if step.web_request and sink.visible_web_url == step.text:
            proof = "The requested address is visible."
        if not proof:
            return False
        feedback.completed.append(proof)
        feedback.report = " ".join(feedback.completed)
    return True
