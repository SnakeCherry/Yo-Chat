"""Pause and resume the mpv.app that plays your local songs, whichever window is in front.

mpv.app has no accessible Pause button and no control socket, so the window-based pause cannot work on it. Like the
assistant's own background mpv, it is paused by stopping the process (SIGSTOP) and resumed by continuing it (SIGCONT).
Only your own processes named exactly "mpv" are touched.
"""

import os
import re
import signal
import subprocess

COMMAND = re.compile(
    r"(pause|resume|unpause|continue|play)(?: (?:the )?(?:music|song|track|playback|audio|it))?[.!?]*", re.I
)


def pids():
    done = subprocess.run(["/usr/bin/pgrep", "-u", str(os.getuid()), "-x", "mpv"], capture_output=True, text=True, timeout=5)
    return [int(p) for p in done.stdout.split() if p.isdigit() and int(p) != os.getpid()]


def is_stopped(pid):
    done = subprocess.run(["/bin/ps", "-o", "stat=", "-p", str(pid)], capture_output=True, text=True, timeout=5)
    return done.stdout.strip().startswith("T")


def apply(word, list_pids=pids, stopped=is_stopped, kill=os.kill):
    """"paused", "resumed", or None when there is nothing for this command to do (so it can fall through)."""
    found = list_pids()
    if not found:
        return None
    if word.lower() == "pause":
        running = [p for p in found if not stopped(p)]
        for pid in running:
            kill(pid, signal.SIGSTOP)
        return "paused" if running else "already paused"
    frozen = [p for p in found if stopped(p)]
    for pid in frozen:
        kill(pid, signal.SIGCONT)
    return "resumed" if frozen else None
