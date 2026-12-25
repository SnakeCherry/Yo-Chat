"""“Rebuild yourself”: run scripts/Rebuild.command, detached, after a yes.

The script quits this app and reopens it, so it must outlive its parent: new session, output to logs/rebuild.log.
"""

import re
import subprocess
from pathlib import Path

from . import ROOT

REQUEST = re.compile(
    r"(?:please )?(?:rebuild|re-?compile)(?: (?:yourself|your ?self|yo chat|chat|the app|freefall|the assistant))?[.!?]*", re.I
)


def script():
    path = ROOT.parent / "scripts/Rebuild.command"
    return path if path.is_file() and not path.is_symlink() else None


async def run(s):
    path = script()
    if not path:
        return await s.assistant_notice("scripts/Rebuild.command not found")
    log = ROOT / "logs/rebuild.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    await s.assistant_notice("Rebuilding · Yo Chat will quit and reopen in about a minute")
    with log.open("ab") as out:
        subprocess.Popen(
            ["/bin/sh", str(path)], cwd=path.parent.parent, stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT,
            start_new_session=True, close_fds=True,
        )
