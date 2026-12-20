"""“Shazam this”: run the owner's Shortcut that recognises the music playing. No model, no new mic code."""

import asyncio
from contextlib import suppress
import json
import os
import re
import shutil
import sqlite3
import tempfile
import time
import traceback
from pathlib import Path

from . import ROOT

REQUEST = re.compile(
    r"(?:please )?(?:shazam(?: (?:this|that|it|the song|this song|that song|the music|what(?:'s| is) playing))?"
    r"|(?:what(?:'s| is| song is)|which song is|identify|recognise|recognize|name) (?:this|that|the|playing)(?: song| track| music)?(?: playing)?"
    r"|what(?:'s| is) this song|what song is (?:this|playing))[.!?]*", re.I
)
DEFAULT = "Shazam shortcut"
HISTORY = Path.home() / "Library/Group Containers/4GWDBCF5A4.group.com.shazam/com.shazam.mac.Shazam/ShazamDataModel.sqlite"


def latest_tag(db=HISTORY):
    """(timestamp, title, artist) of the newest entry in Shazam's own history, or None.
    Reads a throwaway copy so Shazam's database is never touched."""
    try:
        with tempfile.TemporaryDirectory() as folder:
            for suffix in ("", "-wal", "-shm"):
                if Path(str(db) + suffix).exists():
                    shutil.copy(str(db) + suffix, Path(folder) / (db.name + suffix))
            con = sqlite3.connect(f"file:{Path(folder) / db.name}?mode=ro", uri=True)
            try:
                row = con.execute(
                    "select ZDATE, ZTRACKNAME, ZSUBTITLE from ZSHTAGRESULTMO order by ZDATE desc limit 1"
                ).fetchone()
            finally:
                con.close()
        return (row[0], row[1] or "", row[2] or "") if row and row[0] is not None else None
    except (OSError, sqlite3.Error):
        return None


async def new_tag(before, tries=8):
    """Wait a few seconds for Shazam to record the match, then return "Title · Artist"."""
    for _ in range(tries):
        now = await asyncio.to_thread(latest_tag)
        if now and (before is None or now[0] > before[0]) and now[1]:
            return f"{now[1]} · {now[2]}" if now[2] else now[1]
        await asyncio.sleep(1)
    return None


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
        stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE,
    )
    try:
        _, err = await asyncio.wait_for(proc.communicate(), 90)
        if proc.returncode:
            raise RuntimeError("shortcuts exited %s: %s" % (proc.returncode, err.decode(errors="replace").strip()[:300]))
        return Path(out).read_text(errors="replace").strip() or ""
    finally:
        if proc.returncode is None:
            proc.kill()
        Path(out).unlink(missing_ok=True)


async def job(s):
    await s.assistant_notice("Listening for the song…")
    before = await asyncio.to_thread(latest_tag)
    try:
        result = await run_shortcut(shortcut_name())
        if result == "":
            result = await new_tag(before) or ""
    except asyncio.CancelledError:
        raise
    except Exception as why:
        log = ROOT / "logs/shazam.log"
        with suppress(OSError):
            log.parent.mkdir(parents=True, exist_ok=True)
            with log.open("a") as f:
                f.write(time.strftime("%F %T ") + "".join(traceback.format_exception(why)) + "\n")
        return await s.assistant_notice("Shazam failed: " + (str(why)[:100] or type(why).__name__) + " · see logs/shazam.log")
    if result is None:
        await s.assistant_notice(f"No Shortcut called “{shortcut_name()}”, so I opened Shazam.")
    elif result:
        await s.assistant_notice(result[:160])
    else:
        await s.assistant_notice("Shazam finished with no new match. See its notification.")
