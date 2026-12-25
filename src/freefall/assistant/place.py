"""“Open Claude on the second monitor” / “move this window to the other screen”.

Owner-only and narrow: launch a named app (or take the front window), then set that one window's position and size
inside the chosen display. Uses System Events, so it needs the same Accessibility permission as the rest of Yo Chat.
"""

import asyncio
import re
import subprocess
from pathlib import Path

from . import ROOT, locate, login

WHICH = r"(second|2nd|other|another|external|secondary|next|main|primary|first|left|right|third|3rd)"
REQUEST = re.compile(
    rf"(?:please )?(?:(?:open|launch|bring up|pull up|show|put|move|send|take) (?:(?:the |my )?(?P<app>[\w .+&'-]{{1,60}}?) )?|(?P<this>move this window ))"
    rf"(?:on|to|onto|in) (?:my |the )?{WHICH}(?: one)? (?:monitor|screen|display)[.!?]*",
    re.I,
)
THIS = re.compile(r"^(?:this|the front|the current|that)(?: window)?$", re.I)
SCRIPT = """
on run argv
  set procName to item 1 of argv
  set dx to (item 2 of argv) as integer
  set dy to (item 3 of argv) as integer
  set dw to (item 4 of argv) as integer
  set dh to (item 5 of argv) as integer
  delay ((item 6 of argv) as real)
  tell application "System Events"
    if procName is "" then set procName to name of first process whose frontmost is true
    repeat 40 times
      if exists process procName then exit repeat
      delay 0.25
    end repeat
    tell process procName
      repeat 40 times
        if (count of windows) > 0 then exit repeat
        delay 0.25
      end repeat
      if (count of windows) is 0 then error "no window"
      try
        if value of attribute "AXFullScreen" of window 1 then
          set value of attribute "AXFullScreen" of window 1 to false
          delay 0.8
        end if
      end try
      set {w, h} to size of window 1
      if w > dw - 80 then set w to dw - 80
      if h > dh - 100 then set h to dh - 100
      set size of window 1 to {w, h}
      set position of window 1 to {dx + ((dw - w) div 2), dy + 40 + ((dh - 40 - h) div 2)}
      set frontmost to true
    end tell
  end tell
end run
"""


def displays():
    """Active displays as dicts with global point bounds, main first then left to right."""
    import Quartz

    err, ids, count = Quartz.CGGetActiveDisplayList(8, None, None)
    found = []
    for d in ids[:count]:
        b = Quartz.CGDisplayBounds(d)
        found.append({"main": bool(Quartz.CGDisplayIsMain(d)), "x": int(b.origin.x), "y": int(b.origin.y),
                      "w": int(b.size.width), "h": int(b.size.height)})
    return sorted(found, key=lambda d: (not d["main"], d["x"]))


def pick(which, ds):
    which = which.casefold()
    by_x = sorted(ds, key=lambda d: d["x"])
    others = [d for d in ds if not d["main"]]
    if which in ("main", "primary", "first"):
        return next((d for d in ds if d["main"]), None)
    if which == "left":
        return by_x[0]
    if which == "right":
        return by_x[-1]
    if which in ("third", "3rd"):
        return others[1] if len(others) > 1 else None
    return others[0] if others else None  # second, other, external, secondary, next


def parse(request):
    """(app or None for the front window, which display) or None."""
    m = REQUEST.fullmatch(request.strip())
    if not m or locate.COMPOUND.search(request):
        return None
    app = (m["app"] or "").strip()
    if m["this"] or not app or THIS.fullmatch(app):
        return (None, m.group(m.lastindex))
    return (app, m.group(m.lastindex))


def valid_app(name):
    return bool(re.fullmatch(r"[\w .+&'-]{1,60}", name)) and not name.startswith("-")


FIREFOX = "/Applications/Firefox.app/Contents/MacOS/firefox"


def resolve(router, phrase):
    """What "open <phrase>" means here: ("app", name) / ("url", https url) / ("folder", path), or None."""
    step = router.step("open " + phrase)
    if not step or step.kind != "open" or not step.text:
        return None
    text = step.text
    if text.startswith("https://"):
        return ("url", text)
    if text.startswith(("/", "~")):
        path = Path(text).expanduser()
        return ("folder", str(path)) if path.is_dir() else None
    return ("app", text) if valid_app(text) else None


TIMED = {"https://www.instagram.com/reels/": "Reels", "https://www.tiktok.com/": "TikTok"}


async def start_timer(s, dest, target):
    """The app owns the Reels/TikTok countdown; say which display it belongs on."""
    if dest and dest[0] == "url" and (site := TIMED.get(dest[1])):
        await s.emit("assistant.social.timer", site=site, x=str(target["x"]), y=str(target["y"]))


def launch(dest):
    """Open the destination so that it is the front window. Returns the delay to let a new window appear."""
    kind, value = dest
    if kind == "app":
        subprocess.run(["/usr/bin/open", "-a", value], check=True, timeout=15, capture_output=True)
        return "", 0.3
    if kind == "url":
        # A new window, so only this site moves and the tabs in your other Firefox windows stay put.
        if Path(FIREFOX).exists():
            subprocess.Popen([FIREFOX, "--new-window", value], stdin=subprocess.DEVNULL,
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
        else:
            subprocess.run(["/usr/bin/open", "-a", "Firefox", value], check=True, timeout=15, capture_output=True)
        return "firefox", 1.6
    subprocess.run(["/usr/bin/open", value], check=True, timeout=15, capture_output=True)
    return "", 1.0


def move(process, target, settle=0.3):
    done = subprocess.run(
        ["/usr/bin/osascript", "-e", SCRIPT, process, str(target["x"]), str(target["y"]), str(target["w"]),
         str(target["h"]), str(settle)],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "move failed").strip().splitlines()[-1][:120])


def place(dest, target):
    """dest None moves the window already in front."""
    if dest is None:
        return move("", target, 0.0)
    process, settle = launch(dest)
    move(dest[1] if dest[0] == "app" else process, target, settle)


OPEN = re.compile(r"(?:please )?(?:open|launch|bring up|pull up)(?: up)? (?:the |my )?(.{1,60}?)[.!?]*", re.I)


def plan(router, request):
    """Clauses in order: ("open", phrase) or ("place", phrase|None, which). Needs at least one placing clause."""
    parts = router.vocab.join.split(request.strip())
    if not 1 <= len(parts) <= 4:
        return None
    steps, placed = [], False
    for part in (p.strip() for p in parts):
        if found := parse(part):
            steps.append(("place", *found))
            placed = True
        elif m := OPEN.fullmatch(part):
            steps.append(("open", m[1].strip()))
        else:
            return None
    return steps if placed else None


def plain_open(dest):
    kind, value = dest
    if kind == "app":
        subprocess.run(["/usr/bin/open", "-a", value], check=True, timeout=15, capture_output=True)
    elif kind == "url":
        subprocess.run(["/usr/bin/open", "-a", "Firefox", value], check=True, timeout=15, capture_output=True)
    else:
        subprocess.run(["/usr/bin/open", value], check=True, timeout=15, capture_output=True)


def is_blackboard(router, dest):
    return bool(dest and dest[0] == "url" and dest[1] == router.websites.get("blackboard") and login.configured(ROOT))


async def open_step(s, router, phrase):
    dest = resolve(router, phrase)
    if dest is None:
        await s.assistant_notice(f"I can open apps, saved sites and folders, and “{phrase}” is none of those.")
        return False
    await asyncio.to_thread(plain_open, dest)
    if (shown := pick("main", await asyncio.to_thread(displays))) is not None:
        await start_timer(s, dest, shown)
    if is_blackboard(router, dest):
        await login.job(s, ROOT)  # finishes here, where its click positions are valid, before anything else moves
    return True


async def place_step(s, router, phrase, which):
    dest = None
    if phrase:
        dest = resolve(router, phrase)
        if dest is None:
            await s.assistant_notice(f"I can place apps, saved sites and folders, and “{phrase}” is none of those.")
            return False
    ds = await asyncio.to_thread(displays)
    target = pick(which, ds)
    if target is None:
        await s.assistant_notice(f"No {which} display found · {len(ds)} connected")
        return False
    name = phrase or "window"
    if is_blackboard(router, dest):
        await asyncio.to_thread(launch, dest)
        await login.job(s, ROOT)
        dest = None
    await s.assistant_notice(f"Putting {name} on the {which} display…")
    await asyncio.to_thread(place, dest, target)
    await start_timer(s, dest, target)
    await s.assistant_notice(f"{name.capitalize()} is on the {which} display")
    return True


async def job(s, router, request):
    steps = plan(router, request)
    if not steps:
        return
    try:
        for step in steps:
            ok = await (open_step(s, router, step[1]) if step[0] == "open" else place_step(s, router, step[1], step[2]))
            if not ok:
                return
    except asyncio.CancelledError:
        raise
    except Exception as why:
        login.record(ROOT, "Placing failed: " + str(why)[:200])
        await s.assistant_notice("Could not do that: " + str(why)[:100] + " · placing needs Accessibility")
