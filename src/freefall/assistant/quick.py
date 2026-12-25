"""Everyday requests answered by looking them up, with no model and no Spark.

Most are another wording of a command that already exists, so they are rewritten to it. A few are answered
here: the time, date and battery, unmute, Wi-Fi, dark mode and timers.
"""

import asyncio
import datetime
import re
import subprocess

from . import download, instant

_A_BIT = r"(?: a (?:bit|little))?"
REWRITES = [(re.compile(rf"(?:please )?(?:{pattern})(?: please)?[.!?]*", re.I), to) for pattern, to in (
    (rf"(?:make it|turn (?:it|the volume)){_A_BIT} (?:louder|up){_A_BIT}|turn (?:up )?the volume up{_A_BIT}", "volume up"),
    (rf"(?:make it|turn (?:it|the volume)){_A_BIT} (?:quieter|down){_A_BIT}|make it softer", "volume down"),
    (r"(?:full[ -]?screen(?: it| this)?|make (?:it|this) full[ -]?screen|go full[ -]?screen)", "full screen this"),
    (r"minimi[sz]e", "minimise this"),
    (r"maximi[sz]e", "maximise this"),
)]
KEYS = [(re.compile(rf"(?:please )?{pattern}[.!?]*", re.I), keys) for pattern, keys in (
    (r"copy(?: this| that| it)?", ("cmd", "c")),
    (r"select (?:all|everything)(?: (?:the )?text)?", ("cmd", "a")),
)]
UNITS = {"second": 1, "minute": 60, "hour": 3600}
TIMER = re.compile(
    r"(?:please )?(?:set|start) (?:a |an )?(?:timer (?:for )?(\d{1,3}) (second|minute|hour)s?"
    r"|(\d{1,3})[ -](second|minute|hour) timer)[.!?]*", re.I)


# Apps whose window has no close button to press, so “close” means quit. A normal quit: unsaved work is asked about.
QUIT = (
    (re.compile(r"(?:please )?(?:close|quit|exit) da ?vinci(?: resolve)?[.!?]*", re.I),
     "com.blackmagic-design.DaVinciResolve", "DaVinci Resolve"),
)


def quit_app(bundle, name):
    script = f'if application id "{bundle}" is running then tell application id "{bundle}" to quit'
    try:
        _run("/usr/bin/osascript", "-e", script)
    except subprocess.TimeoutExpired:  # a save question keeps the request open
        return f"Asked {name} to quit · check it for a question"
    return f"Closed {name}"


def rewrite(text):
    for pattern, to in REWRITES:
        if pattern.fullmatch(text.strip()):
            return to
    return text


def video_fullscreen(text, title):
    """On a YouTube video, “full screen” means the video, not the browser window around it."""
    if text == "full screen this" and re.search(r"- YouTube\b", title):
        return "full screen this video"
    return text


def keys(request):
    for pattern, chord in KEYS:
        if pattern.fullmatch(request.strip()):
            return instant.Intent("press", keys=chord)
    return None


def _run(*args):
    done = subprocess.run(args, capture_output=True, text=True, timeout=10)
    if done.returncode:
        raise RuntimeError((done.stderr.strip().splitlines() or ["it did not work"])[-1][:100])
    return done.stdout


def answer(text, now=None):
    """A zero-argument action returning what to show, or None when this is not one of ours."""
    s = " ".join(text.casefold().replace("’", "'").split()).strip(" .!?")
    s = re.sub(r"^please | please$", "", s)
    now = now or datetime.datetime.now()
    for pattern, bundle, name in QUIT:
        if pattern.fullmatch(s):
            return lambda: quit_app(bundle, name)
    if s in ("what time is it", "what's the time", "what is the time", "tell me the time"):
        return lambda: f"It's {now:%H:%M}"
    if s in ("what's the date", "what is the date", "what's today's date", "what day is it", "what is today"):
        return lambda: f"{now:%A} {now.day} {now:%B %Y}"
    if s in ("what's the battery", "what's my battery", "battery", "battery level", "how much battery do i have"):
        def battery():
            found = re.search(r"(\d+)%; (\w+)", _run("/usr/bin/pmset", "-g", "batt"))
            return f"Battery {found[1]}% · {found[2]}" if found else "Could not read the battery"
        return battery
    if s in ("unmute", "unmute the sound", "unmute volume", "unmute the volume"):
        return lambda: _run("/usr/bin/osascript", "-e", "set volume without output muted") and "" or "Unmuted"
    if m := re.fullmatch(r"(?:turn )?(on|off) (?:the )?wi[ -]?fi|turn (?:the )?wi[ -]?fi (on|off)|wi[ -]?fi (on|off)", s):
        state = next(g for g in m.groups() if g)
        return lambda: _run("/usr/sbin/networksetup", "-setairportpower", "en0", state) and "" or f"Wi-Fi {state}"
    if m := re.fullmatch(r"(?:turn (on|off) )?(dark|light) mode(?: (on|off))?|switch to (dark|light) mode", s):
        dark = (m[2] or m[4]) == "dark"
        if "off" in (m[1], m[3]):
            dark = not dark
        script = f'tell application "System Events" to tell appearance preferences to set dark mode to {str(dark).lower()}'
        return lambda: _run("/usr/bin/osascript", "-e", script) and "" or ("Dark mode" if dark else "Light mode")
    return None


async def _ring(s, seconds, label):
    await asyncio.sleep(seconds)
    await asyncio.to_thread(download.notify_mac, f"Timer finished · {label}")
    await s.assistant_notice(f"Timer finished · {label}")


async def handle(s, text):
    """True when the request was answered here."""
    if m := TIMER.fullmatch(text.strip()):
        count, unit = int(m[1] or m[3]), (m[2] or m[4]).lower()
        label = f"{count} {unit}{'' if count == 1 else 's'}"
        # Kept apart from the cancellable side jobs: clearing a stuck task must not drop a running timer.
        timers = s.__dict__.setdefault("timers", set())
        task = asyncio.create_task(_ring(s, count * UNITS[unit], label))
        timers.add(task)
        task.add_done_callback(timers.discard)
        await s.assistant_notice(f"Timer set · {label}")
        return True
    action = answer(text)
    if not action:
        return False
    try:
        shown = await asyncio.to_thread(action)
    except Exception as why:
        shown = "Could not do that: " + str(why)[:100]
    await s.assistant_notice(shown)
    return True
