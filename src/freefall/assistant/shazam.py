"""“Shazam this”: run the owner's Shortcut that recognises the music playing. No model, no new mic code."""

import asyncio
import json
import os
import re
import tempfile
from pathlib import Path

from . import ROOT

REQUEST = re.compile(
    r"(?:please )?(?:shazam(?: (?:this|that|it|the song|this song|that song|the music|what(?:'s| is) playing))?"
    r"|(?:what(?:'s| is| song is)|which song is|identify|recognise|recognize|name) (?:this|that|the|playing)(?: song| track| music)?(?: playing)?"
    r"|what(?:'s| is) this song|what song is (?:this|playing))[.!?]*", re.I
)
DEFAULT = "Shazam shortcut"


def shortcut_name():
    try:
        return json.loads((ROOT / "config/settings.json").read_text()).get("shazam_shortcut") or DEFAULT
    except (OSError, ValueError):
        return DEFAULT


async def run_shortcut(name):
    """Runs the Shortcut and returns any text it outputs, None if it does not exist (Shazam.app is opened).
    Cancelling the task kills the Shortcut, so "Chat, stop" ends listening."""
    lister = await asyncio.create_subprocess_exec("/usr/bin/shortcuts", "list", stdout=asyncio.subprocess.PIPE)
    listed = (await asyncio.wait_for(lister.communicate(), 15))[0].decode().splitlines()
    if name not in listed:
        await asyncio.create_subprocess_exec("/usr/bin/open", "-a", "Shazam")
        return None
    fd, out = tempfile.mkstemp(suffix=".txt")
    os.close(fd)
    proc = await asyncio.create_subprocess_exec(
        "/usr/bin/shortcuts", "run", name, "--output-path", out, "--output-type", "public.plain-text",
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        await asyncio.wait_for(proc.wait(), 90)
        return Path(out).read_text(errors="replace").strip() or ""
    finally:
        if proc.returncode is None:
            proc.kill()
        Path(out).unlink(missing_ok=True)


async def job(s):
    await s.assistant_notice("Listening for the song…")
    try:
        result = await run_shortcut(shortcut_name())
    except asyncio.CancelledError:
        raise
    except Exception:
        return await s.assistant_notice("Shazam shortcut failed. Run it once from the Shortcuts app.")
    if result is None:
        await s.assistant_notice(f"No Shortcut called “{shortcut_name()}”, so I opened Shazam.")
    elif result:
        await s.assistant_notice(result[:160])
    else:
        await s.assistant_notice("Shazam finished. See its notification.")
