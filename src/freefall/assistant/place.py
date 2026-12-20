"""“Open Claude on the second monitor” / “move this window to the other screen”.

Owner-only and narrow: launch a named app (or take the front window), then set that one window's position and size
inside the chosen display. Uses System Events, so it needs the same Accessibility permission as the rest of Yo Chat.
"""

import asyncio
import re
import subprocess

from . import locate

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
  tell application "System Events"
    if procName is "" then set procName to name of first process whose frontmost is true
    tell process procName
      repeat 40 times
        if (count of windows) > 0 then exit repeat
        delay 0.25
      end repeat
      if (count of windows) is 0 then error "no window"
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


def move(app, target):
    if app:
        subprocess.run(["/usr/bin/open", "-a", app], check=True, timeout=15, capture_output=True)
    done = subprocess.run(
        ["/usr/bin/osascript", "-e", SCRIPT, app or "", str(target["x"]), str(target["y"]), str(target["w"]), str(target["h"])],
        capture_output=True, text=True, timeout=30,
    )
    if done.returncode != 0:
        raise RuntimeError((done.stderr or "move failed").strip().splitlines()[-1][:120])


async def job(s, router, request):
    notice = s.assistant_notice
    parsed = parse(request)
    if not parsed:
        return
    app_phrase, which = parsed
    app = None
    if app_phrase:
        step = router.shortcut("open " + app_phrase)
        if not step or step.kind != "open" or not valid_app(step.text) or step.text.startswith(("http:", "https:", "/", "~")):
            return await notice(f"I only know how to place apps, and “{app_phrase}” is not one I recognise.")
        app = step.text
    try:
        ds = await asyncio.to_thread(displays)
        target = pick(which, ds)
        if target is None:
            return await notice(f"No {which} display found · {len(ds)} connected")
        await notice(f"{'Moving' if not app else 'Opening ' + app + ' on'} the {which} display…")
        await asyncio.to_thread(move, app, target)
    except asyncio.CancelledError:
        raise
    except Exception as why:
        return await notice("Could not place the window: " + str(why)[:100] + " · needs Accessibility")
    await notice(f"{app or 'Window'} is on the {which} display")
