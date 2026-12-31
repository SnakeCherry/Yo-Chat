"""Small, explicit voice grammar shared by wake and push-to-talk."""

import re
from dataclasses import dataclass

from .ocr import RISKY
from ..live import regions, spatial
from ..live.conditions import Condition, Unverified, normal, observe
from ..live.resolve import frame_key


@dataclass(frozen=True)
class Target:
    name: str
    highlight: bool


def parse(text):
    if len(text) > 420 or not text.isprintable():
        return ()
    text = normal(text).rstrip(".!?")
    if not text.startswith(("click ", "find ", "press ", "wait ")):
        return ()
    parts = re.split(r",? (?:and )?then ", text)
    if len(parts) > 3:
        return ()
    steps = []
    for part in parts:
        if re.search(r"\b(?:if|unless|except|before|after|or|not|never|don['’]t|then)\b|[;,]", part):
            return ()
        if match := re.fullmatch(r"wait for (.{1,100})", part):
            steps.append(Condition("for", match[1], 5))
        elif match := re.fullmatch(r"wait until (.{1,100}?) (appears|disappears|is enabled)", part):
            kind = {"appears": "for", "disappears": "gone", "is enabled": "enabled"}[match[2]]
            steps.append(Condition(kind, match[1], 5))
        elif match := re.fullmatch(r"(click|find|press) (?:the )?(.{1,100})", part):
            name = match[2]
            if len(parts) == 1 and not (
                spatial.parse(name) or regions.split_target(name)[1] or regions.ORDINAL.fullmatch(name)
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

    return regions.select(label, area, elements, frame)


async def run(session, brain, steps):
    """Only dispatch coordinates from a current, scoped AX observation."""
    lines = []
    bundle = session.state.get("frontmost_bundle")
    app = None
    previous = None
    origin = session.ring.newest()

    def check(obs=None):
        nonlocal app
        if obs:
            if app and app != obs["app"]:
                raise Unverified("Application changed during voice command.")
            app = obs["app"]
        frame = session.ring.newest()
        if (not frame or not origin or session.frame_hold(origin) or session.frame_hold(frame) or session.stopping or session.guard_tripped()
                or brain.interrupted.is_set() or brain.killswitch.stopped
                or (not session.target_app and session.state.get("frontmost_bundle") != bundle)):
            raise Unverified("Screen or focus changed. Repeat the command.")
        return frame

    if any(isinstance(step, Target) and not step.highlight and RISKY.search(step.name) for step in steps):
        raise Unverified("This command needs manual review.")
    for step in steps:
        check()
        if isinstance(step, Condition):
            await step.verify(brain, session, check=check)
            check()
            continue
        if previous is not None:
            changed = await session.ring.wait_for(lambda f: f.seq > previous.seq and f.changed, timeout=3)
            if not changed:
                raise Unverified("No screen change after the click.")
        frame = check()
        obs = await observe(session)
        check(obs)
        if obs.get("frame") != [frame.width, frame.height] or obs.get("complete") is not True:
            raise Unverified("The app changed or its control list is incomplete.")
        xy = await point(step.name, obs["elements"], frame)
        current = check()
        if current is not frame and frame_key(current) != frame_key(frame):
            raise Unverified("The screen changed while locating the control.")
        if not xy:
            raise Unverified("No unique available control matched.")
        x, y = xy
        if step.highlight:
            await session.emit("ink.draw", shape="circle", params=dict(x=x-14, y=y-14, w=28, h=28),
                               color="#4285ff", ttl_ms=900)
            continue
        for el in obs["elements"]:
            rect = regions.box(el, frame)
            if not rect or not rect.contains(xy) or el.get("hidden"):
                continue
            if spatial.blocked(el) or any(
                RISKY.search(normal(el.get(k))) for k in ("title", "label", "help", "placeholder", "dialog", "ancestor")
            ):
                raise Unverified("This control needs manual review.")
        lines.append(f"click {x} {y}")
        await brain.raw([lines[-1]])
        result = brain.timings[-1].extra
        if result.get("error") or result.get("verdict") == "deny":
            break
        if result.get("skipped") or result.get("repeat_skipped") or brain.timings[-1].dispatched_t is None:
            raise Unverified("The screen click was not dispatched.")
        previous = current
    return lines
