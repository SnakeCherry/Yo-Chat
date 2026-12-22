"""“Take a photo”: open Photo Booth if needed and press its own Take Photo menu item.

The menu item is clicked by name through System Events, so no key is sent to whatever happens to be in front.
Photo Booth shows its usual countdown. A new file in its library is what counts as success.
"""

import asyncio
import re
import subprocess
from pathlib import Path

REQUEST = re.compile(
    r"(?:please )?(?:open (?:up )?photo ?booth(?:,)? (?:and |then |and then ))?"
    r"(?:take|snap|capture) (?:(?:a|another|one more|my) )?(?:photo|picture|pic|selfie)(?: of me)?(?: (?:with|in|on) photo ?booth)?[.!?]*",
    re.I,
)
OTHER = r"(?:play|pause|resume|open|search|shazam|download|skip)\b.+"
JOIN = r"(?:,? (?:and then|and|then)|,) "


def split(text):
    """“Take a photo and play X” (either order) → the other command, to run alongside the photo. Else None."""
    text = text.strip().rstrip(".!?")
    if REQUEST.fullmatch(text):  # “open Photo Booth and take a photo” is one request
        return None
    for first in (True, False):
        for found in re.finditer(JOIN, text, re.I):
            left, right = text[: found.start()], text[found.end():]
            photo, other = (left, right) if first else (right, left)
            if REQUEST.fullmatch(photo) and re.fullmatch(OTHER, other, re.I):
                return other
    return None


# How speech recognition tends to write “Photo Booth”. Only rewritten straight after open, close or quit.
MISHEARD = re.compile(
    r"\b(open(?: up)?|close|quit|exit)( the)? (?:photo|foto)[ -]?(?:booth|boots?|both|books?|boo|bud|gram)\b", re.I)
CLOSE = re.compile(r"(?:please )?(?:close|quit|exit)(?: the)? Photo Booth(?: app)?[.!?]*", re.I)


def heard(text):
    return MISHEARD.sub(lambda m: f"{m[1]} Photo Booth", text)


async def close(s):
    """Quit Photo Booth if it is running. Nothing is lost: pictures are saved as they are taken."""
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/osascript", "-e", 'if application "Photo Booth" is running then tell application "Photo Booth" to quit',
        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        await asyncio.wait_for(proc.wait(), 10)
    finally:
        if proc.returncode is None:
            proc.kill()
    await s.assistant_notice("Photo Booth closed" if proc.returncode == 0 else "Could not close Photo Booth")


PICTURES = Path.home() / "Pictures/Photo Booth Library/Pictures"
SCRIPT = """
tell application "Photo Booth" to activate
tell application "System Events"
  tell process "Photo Booth"
    repeat 40 times
      repeat with barItem in menu bar items of menu bar 1
        try
          set entry to menu item "Take Photo" of menu 1 of barItem
          if enabled of entry then
            delay 1
            click entry
            return "clicked"
          end if
        end try
      end repeat
      delay 0.25
    end repeat
  end tell
end tell
error "Take Photo is not available. Is Photo Booth showing the camera in photo mode?"
end run
"""


def photos(folder=None):
    try:
        return {p.name for p in (folder or PICTURES).iterdir() if not p.name.startswith(".")}
    except OSError:
        return None  # not allowed to look, so success cannot be confirmed


async def press():
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/osascript", "-e", "on run\n" + SCRIPT, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), 30)
    finally:
        if proc.returncode is None:
            proc.kill()
    if proc.returncode:
        lines = err.decode(errors="replace").strip().splitlines() or ["Photo Booth did not respond"]
        raise RuntimeError(lines[-1].split("execution error: ")[-1][:120])


async def job(s, tries=12):
    before = await asyncio.to_thread(photos)
    await s.assistant_notice("Opening Photo Booth…")
    try:
        await press()
    except asyncio.CancelledError:
        raise
    except Exception as why:
        return await s.assistant_notice("No photo: " + str(why)[:120])
    if before is None:
        return await s.assistant_notice("Photo Booth is taking the photo")
    for _ in range(tries):  # three second countdown, then the file is written
        await asyncio.sleep(1)
        now = await asyncio.to_thread(photos)
        if now and now - before:
            return await s.assistant_notice("Photo saved in Photo Booth")
    await s.assistant_notice("I pressed Take Photo, but no new picture appeared")
