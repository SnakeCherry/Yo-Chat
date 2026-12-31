"""“Send this to my phone”: send the file being looked at with LocalSend's command line tool.

The file is the Finder selection, or the document of the front window. The phone's LocalSend name (or IP address)
is the one line in local/config/phone.txt.
"""

import asyncio
import re
import shutil
import subprocess
from pathlib import Path
from urllib.parse import unquote, urlsplit

REQUEST = re.compile(
    r"(?:(?:can|could|would) you )?(?:please )?(?:send|beam|share) "
    r"(?:(?:this|that|the|it|these|those)(?: (?:current |open |selected )?"
    r"(?:files?|documents?|photos?|pictures?|videos?|images?|pdf|song|one))? )?"
    r"(?:over )?to (?:my |the )?(?:phone|mobile)(?: please)?[.!?]*",
    re.I,
)
NO_FILE = "No file to send · select it in Finder or bring its window to the front"
# First line is the front app. Then one line per Finder item, or the front window's document address.
SCRIPT = """
on run
tell application "System Events"
  set front_ to first application process whose frontmost is true
  set found to bundle identifier of front_
end tell
if found is "com.apple.finder" then
  tell application "Finder"
    repeat with entry in (get selection)
      set found to found & linefeed & (URL of entry)
    end repeat
  end tell
else
  tell application "System Events"
    try
      set found to found & linefeed & (value of attribute "AXDocument" of (value of attribute "AXFocusedWindow" of front_))
    end try
  end tell
end if
return found
end run
"""


def files(found):
    """The local files named by SCRIPT's output. A web page or a terminal's folder is not one."""
    app, *addresses = found.strip().split("\n")
    paths = []
    for address in addresses:
        url = urlsplit(address.strip())
        if url.scheme != "file" or url.netloc not in ("", "localhost"):
            continue
        path = Path(unquote(url.path))
        # Folders are sent only when picked in Finder.
        if path.is_file() or (app == "com.apple.finder" and path.is_dir()):
            paths.append(path)
    return paths


def destination(root):
    try:
        lines = (root / "config/phone.txt").read_text().strip().splitlines()
    except OSError:
        return ""
    return lines[0].strip() if lines else ""


def program():
    # The app is not started from a shell, so its PATH may not include the Nix profile.
    nix = Path.home() / ".nix-profile/bin/localsend-cli"
    return str(nix) if nix.is_file() else shutil.which("localsend-cli")


async def run(*args, timeout):
    """(exit code, output, errors). The process is killed if this is cancelled or takes too long."""
    proc = await asyncio.create_subprocess_exec(
        *args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
    )
    try:
        out, err = await asyncio.wait_for(proc.communicate(), timeout)
    finally:
        if proc.returncode is None:
            proc.kill()
    return proc.returncode, out.decode(errors="replace"), err.decode(errors="replace")


async def job(s, root):
    to, tool = destination(root), program()
    if not tool:
        return await s.assistant_notice("Not sent: localsend-cli is not installed")
    if not to:
        return await s.assistant_notice("Not sent: put your phone's LocalSend name in local/config/phone.txt")
    try:
        code, found, _ = await run("/usr/bin/osascript", "-e", SCRIPT, timeout=30)
        paths = files(found) if code == 0 else []
        if not paths:
            return await s.assistant_notice(NO_FILE)
        label = paths[0].name[:60] if len(paths) == 1 else f"{len(paths)} items"
        await s.assistant_notice(f"Sending {label} to your phone…")
        code, _, err = await run(tool, "send", "--to", to, "--", *map(str, paths), timeout=600)
    except asyncio.TimeoutError:
        return await s.assistant_notice("Not sent: it took too long. Is LocalSend open on your phone?")
    except OSError as why:
        return await s.assistant_notice("Not sent: " + str(why)[:100])
    if code:
        why = (err.strip().splitlines() or ["LocalSend did not say why"])[-1].removeprefix("Error: ")
        return await s.assistant_notice("Not sent: " + why[:120])
    await s.assistant_notice(f"Sent {label} to your phone")
