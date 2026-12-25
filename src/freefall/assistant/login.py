"""Owner-only Durham sign-in helper for "open Blackboard".

Runs only when Firefox is frontmost and its window title says it is a Microsoft sign-in page.
Already signed in means nothing happens. The password is read from the macOS Keychain at the moment
it is typed. It is never written to config, logs or captions. One attempt, no retries.

Layout is fixed (Blackboard opens full screen), so the two or three click targets are calibrated once
with `./scripts/assistant login calibrate` and kept in local/config/login.json.
"""

import asyncio
import json
import re
import subprocess
import threading
import time
from pathlib import Path

CONFIG = "config/login.json"
KEYS = {"return": 36, "tab": 48, "escape": 53}

DEFAULTS = {
    "account": "fkfz62@durham.ac.uk",
    "keychain_service": "yochat-durham",
    "keychain_account": "fkfz62",
    "twofa_command": ["/Users/karrison/Documents/Programming/go_programming/2FA/build/out/2FA"],
    "browser": "firefox",
    "signin_title": r"sign in|sign-in|log in|login",
    "clicks": {},  # account, no_app, method (optional): [x, y], valid while Firefox sits where it was calibrated
    "window": None,  # [x, y, w, h] of that Firefox window; unset means the main display
    "delays": {"page": 2.5, "after_click": 2.0, "after_code": 4.0, "find": 14},
    # Used only when Firefox is not where it was calibrated (for example on the second monitor).
    "texts": {
        "pick": "pick an account",
        "account": "fkfz62@durham.ac.uk",
        "password": "enter password",
        "no_app": "use my outlook mobile app right now",
        "methods": "verify your identity",
        "method": "verification code",
        "code": "enter code",
    },
}
TOLERANCE = 6  # points


class LoginStop(Exception):
    """Stop without retrying and say why."""


def load(root):
    path = Path(root) / CONFIG
    data = json.loads(path.read_text()) if path.is_file() else {}
    cfg = {**DEFAULTS, **data}
    cfg["delays"] = {**DEFAULTS["delays"], **data.get("delays", {})}
    cfg["texts"] = {**DEFAULTS["texts"], **data.get("texts", {})}
    return cfg


def save_clicks(root, clicks, window=None):
    path = Path(root) / CONFIG
    data = json.loads(path.read_text()) if path.is_file() else {}
    data["clicks"] = clicks
    if window:
        data["window"] = window
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    path.chmod(0o600)


def parse_code(output, account):
    """Pick the six-digit code from the block whose Label matches the account.

    The 2FA tool prints one `Label - / Issuer - / Your Code:` block per account, so line position
    is not reliable.
    """
    label = None
    for line in output.splitlines():
        if m := re.match(r"\s*Label\s*-\s*(.*)", line):
            label = m[1].strip()
        elif m := re.match(r"\s*Your Code:\s*(\d{6,8})\s*$", line):
            if label and label.casefold() == account.casefold():
                return m[1]
    return None


def seconds_left(now=None, period=30):
    return period - ((time.time() if now is None else now) % period)


class Mac:
    """Thin Quartz wrapper, kept apart so the sequence can be tested without a screen."""

    def __init__(self):
        import Quartz

        self.q = Quartz

    def can_read_titles(self):
        return bool(self.q.CGPreflightScreenCaptureAccess())

    def front(self):
        windows = self.q.CGWindowListCopyWindowInfo(
            self.q.kCGWindowListOptionOnScreenOnly | self.q.kCGWindowListExcludeDesktopElements, 0
        )
        owner = ""
        for w in windows or []:
            if w.get("kCGWindowLayer") != 0 or not w.get("kCGWindowOwnerName"):
                continue
            owner = owner or w["kCGWindowOwnerName"]
            if w["kCGWindowOwnerName"] != owner:
                break
            # Firefox also lists untitled helper windows in front of the page window.
            if w.get("kCGWindowName"):
                return owner, w["kCGWindowName"]
        return owner, ""

    def _firefox_windows(self, owner):
        windows = self.q.CGWindowListCopyWindowInfo(
            self.q.kCGWindowListOptionOnScreenOnly | self.q.kCGWindowListExcludeDesktopElements, 0
        )
        for w in windows or []:
            b = w.get("kCGWindowBounds") or {}
            if (w.get("kCGWindowLayer") == 0 and str(w.get("kCGWindowOwnerName", "")).casefold().startswith(owner)
                    and w.get("kCGWindowName") and b.get("Width", 0) > 200):
                yield [round(b["X"]), round(b["Y"]), round(b["Width"]), round(b["Height"])]

    def front_bounds(self, owner="firefox"):
        """[x, y, w, h] of the frontmost titled window when it belongs to `owner`, else None."""
        app, _ = self.front()
        if not app.casefold().startswith(owner):
            return None
        return next(self._firefox_windows(owner), None)

    def window_at(self, point, owner="firefox"):
        """The topmost `owner` window containing the point (used while calibrating from a terminal)."""
        for b in self._firefox_windows(owner):
            if b[0] <= point[0] <= b[0] + b[2] and b[1] <= point[1] <= b[1] + b[3]:
                return b
        return None

    def main_frame(self):
        b = self.q.CGDisplayBounds(self.q.CGMainDisplayID())
        return [round(b.origin.x), round(b.origin.y), round(b.size.width), round(b.size.height)]

    def find(self, phrase):
        """Global [x, y] of a phrase in the front Firefox window, found by reading its pixels, else None."""
        rect = self.front_bounds()
        if not rect:
            return None
        from . import ocr

        found = ocr.matches(ocr.read_region(rect), phrase)
        return [found[0][1], found[0][2]] if found else None

    def mouse(self):
        p = self.q.CGEventGetLocation(self.q.CGEventCreate(None))
        return [round(p.x), round(p.y)]

    def click(self, x, y):
        q = self.q
        for kind in (q.kCGEventMouseMoved, q.kCGEventLeftMouseDown, q.kCGEventLeftMouseUp):
            event = q.CGEventCreateMouseEvent(None, kind, (x, y), q.kCGMouseButtonLeft)
            q.CGEventPost(q.kCGHIDEventTap, event)
            time.sleep(0.05)

    def type(self, text):
        q = self.q
        for ch in text:
            for down in (True, False):
                event = q.CGEventCreateKeyboardEvent(None, 0, down)
                q.CGEventKeyboardSetUnicodeString(event, len(ch), ch)
                q.CGEventPost(q.kCGHIDEventTap, event)
            time.sleep(0.012)

    def press(self, name):
        for down in (True, False):
            q = self.q
            q.CGEventPost(q.kCGHIDEventTap, q.CGEventCreateKeyboardEvent(None, KEYS[name], down))


def keychain_password(cfg):
    done = subprocess.run(
        ["/usr/bin/security", "find-generic-password", "-s", cfg["keychain_service"], "-a", cfg["keychain_account"], "-w"],
        capture_output=True, text=True, timeout=10,
    )
    if done.returncode != 0 or not done.stdout.strip("\n"):
        raise LoginStop(
            f"No password in Keychain. Run: security add-generic-password -s {cfg['keychain_service']} "
            f"-a {cfg['keychain_account']} -w"
        )
    return done.stdout.rstrip("\n")


def twofa_code(cfg, run=subprocess.run, sleep=time.sleep, now=time.time):
    if seconds_left(now()) < 4:  # do not type a code that expires mid-entry
        sleep(seconds_left(now()) + 0.5)
    done = run(cfg["twofa_command"], capture_output=True, text=True, timeout=15)
    code = parse_code(done.stdout, cfg["account"])
    if not code:
        raise LoginStop("The 2FA tool did not list a code for " + cfg["account"])
    return code


def signed_out(mac, cfg):
    app, title = mac.front()
    return app.casefold().startswith(cfg["browser"]) and bool(re.search(cfg["signin_title"], title, re.I))


def require_signin_page(mac, cfg):
    if not signed_out(mac, cfg):
        raise LoginStop("Sign-in page is not in front, so I stopped.")


def same_place(a, b):
    return bool(a and b and all(abs(x - y) <= TOLERANCE for x, y in zip(a, b)))


def run(cfg, mac=None, sleep=time.sleep, password=keychain_password, code=twofa_code, say=print):
    """Returns True if it signed in, False if there was nothing to do. Raises LoginStop otherwise."""
    mac = mac or Mac()
    delays = cfg["delays"]
    if not getattr(mac, "can_read_titles", lambda: True)():
        raise LoginStop("This process lacks Screen Recording permission, so it cannot read window titles. "
                        "Run it from YoChat (voice), or allow your terminal in Privacy & Security.")
    sleep(delays["page"])
    # Firefox may still be redirecting to Microsoft, so give the sign-in page a few seconds to appear.
    for _ in range(int(delays.get("wait_for_signin", 10))):
        if signed_out(mac, cfg):
            break
        sleep(1)
    else:
        say("No sign-in needed")
        return False
    where = mac.front_bounds()
    if same_place(where, cfg.get("window") or mac.main_frame()):
        for needed in ("account", "no_app"):
            if needed not in cfg["clicks"]:
                raise LoginStop("Run ./scripts/assistant login calibrate first")
        run_fixed(cfg, mac, sleep, password, code, say)  # the fast path: fixed positions
    else:
        say("Firefox is not where it was calibrated, so reading the page")
        run_by_text(cfg, mac, sleep, password, code, say)
    sleep(delays["after_code"])
    if signed_out(mac, cfg):
        raise LoginStop("Still on the sign-in page. I did not retry.")
    say("Signed in")
    return True


def run_fixed(cfg, mac, sleep, password, code, say):
    delays, clicks = cfg["delays"], cfg["clicks"]
    say("Choosing account")
    mac.click(*clicks["account"])
    sleep(delays["page"])
    require_signin_page(mac, cfg)
    say("Entering password")
    mac.type(password(cfg))
    mac.press("return")
    sleep(delays["page"] + 1)
    require_signin_page(mac, cfg)
    say("Choosing another way to verify")
    mac.click(*clicks["no_app"])
    sleep(delays["after_click"])
    if "method" in clicks:
        require_signin_page(mac, cfg)
        mac.click(*clicks["method"])
        sleep(delays["after_click"])
    require_signin_page(mac, cfg)
    say("Entering 2FA code")
    mac.type(code(cfg))
    mac.press("return")


def run_by_text(cfg, mac, sleep, password, code, say):
    """Same sequence, but each target is found by its words on screen, wherever the window is. It waits for
    each page to appear instead of using fixed delays, and clicks nothing it cannot read."""
    t, limit = cfg["texts"], cfg["delays"].get("find", 14)

    def wait_for(text, seconds=limit):
        for _ in range(max(1, int(seconds / 0.5))):
            require_signin_page(mac, cfg)
            if pos := mac.find(text):
                return pos
            sleep(0.5)
        return None

    if mac.find(t["pick"]):
        say("Choosing account")
        pos = wait_for(t["account"], 5)
        if not pos:
            raise LoginStop(f"Could not find “{t['account']}” on the page")
        mac.click(*pos)
    if not wait_for(t["password"]):
        raise LoginStop(f"Did not reach the password page (looked for “{t['password']}”)")
    say("Entering password")
    mac.type(password(cfg))
    mac.press("return")
    done = set()
    for _ in range(int(limit / 0.5)):
        require_signin_page(mac, cfg)
        if mac.find(t["code"]):
            break
        for name in ("no_app", "method"):
            if name in done or (name == "method" and not mac.find(t["methods"])):
                continue
            if pos := mac.find(t[name]):
                say("Choosing another way to verify")
                mac.click(*pos)
                done.add(name)
                sleep(1.0)
                break
        else:
            sleep(0.5)
    else:
        raise LoginStop(f"Did not reach the code page (looked for “{t['code']}”)")
    say("Entering 2FA code")
    mac.type(code(cfg))
    mac.press("return")


def calibrate(root, mac=None, ask=input, say=print, sleep=time.sleep, seconds=8):
    mac = mac or Mac()
    cfg = load(root)
    clicks = dict(cfg["clicks"])
    window = None
    steps = (
        ("account", f"the account row ({cfg['account']}) on 'Pick an account'"),
        ("no_app", "the link 'I can't use my Outlook mobile app right now' on 'Approve sign in request'"),
        ("method", "the 'verification code' option on the next page, if there is one (type s to skip)"),
    )
    say("Open Blackboard while signed out, full screen, so each page is on screen as you reach it.")
    for key, what in steps:
        answer = ask(f"Get {what} on screen. Press Return here, then hover over it within {seconds} seconds: ")
        if key == "method" and answer.strip().lower() == "s":
            clicks.pop("method", None)
            continue
        for n in range(seconds, 0, -1):
            say(f"  {n}", end="\r", flush=True)
            sleep(1)
        clicks[key] = mac.mouse()
        window = window or mac.window_at(clicks[key])
        say(f"  {key}: {clicks[key]}")
    save_clicks(root, clicks, window)
    say(f"  Firefox window: {window or 'not seen, assuming the main display'}")
    say("Saved to " + str(Path(root) / CONFIG))


OPEN_BLACKBOARD = re.compile(r"(?:please )?open (?:the )?black[\s-]*board[.!?]*", re.I)


def configured(root):
    return bool(load(root)["clicks"].get("account")) and bool(load(root)["clicks"].get("no_app"))


def allowed(s):
    """Same trust gate as downloads, minus the held-frames check: sign-in pages hold frames by design."""
    return (s.owner and not s.local and not s.target_app and not s.private_capture
            and s.mode in ("drive", "background") and (s.mode != "drive" or s.consent)
            and not s.stopping and not s.guard_tripped())


async def job(s, root):
    """Background task after "open Blackboard". Cancelling it (Chat, stop) ends the sequence within a quarter second."""
    notice = s.assistant_notice
    cancelled = threading.Event()

    def sleep(seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            if cancelled.is_set() or s.stopping:
                raise LoginStop("Stopped")
            time.sleep(min(0.25, max(0.0, end - time.monotonic())))

    messages = []
    try:
        await asyncio.to_thread(run, load(root), sleep=sleep, say=messages.append)
    except asyncio.CancelledError:
        cancelled.set()
        raise
    except LoginStop as why:
        return await notice(str(why))
    except Exception:
        return await notice("Sign-in helper failed. See ./scripts/assistant login run")
    if messages and messages[-1] in ("Signed in", "No sign-in needed"):
        await notice("Blackboard: " + messages[-1].lower())
