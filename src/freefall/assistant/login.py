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

from ..act.quartz import OUR_TAG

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

    def title_of(self, owner="firefox"):
        """Title of that app's frontmost window, even when another app is on top of it."""
        for w in self.q.CGWindowListCopyWindowInfo(
            self.q.kCGWindowListOptionOnScreenOnly | self.q.kCGWindowListExcludeDesktopElements, 0
        ) or []:
            if (w.get("kCGWindowLayer") == 0 and w.get("kCGWindowName")
                    and str(w.get("kCGWindowOwnerName", "")).casefold().startswith(owner)):
                return w["kCGWindowName"]
        return ""

    def activate(self, owner="firefox"):
        subprocess.run(["/usr/bin/open", "-a", owner.title()], check=False, timeout=10)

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

    def see(self, *phrases):
        """One read of the middle of the front window, where the sign-in box sits, for several phrases at once."""
        rect = self.front_bounds()
        if not rect:
            return [None] * len(phrases)
        from . import ocr

        x, y, w, h = rect
        data = ocr.read_region((x + w // 4, y + h // 4, w // 2, h // 2))
        found = [ocr.matches(data, phrase) for phrase in phrases]
        return [[f[0][1], f[0][2]] if f else None for f in found]

    def mouse(self):
        p = self.q.CGEventGetLocation(self.q.CGEventCreate(None))
        return [round(p.x), round(p.y)]

    def click(self, x, y):
        q = self.q
        for kind in (q.kCGEventMouseMoved, q.kCGEventLeftMouseDown, q.kCGEventLeftMouseUp):
            event = q.CGEventCreateMouseEvent(None, kind, (x, y), q.kCGMouseButtonLeft)
            if kind != q.kCGEventMouseMoved:
                q.CGEventSetIntegerValueField(event, q.kCGMouseEventClickState, 1)
            # Marked as ours: an untagged click reads as the user taking over, which pauses Yo Chat.
            q.CGEventSetIntegerValueField(event, q.kCGEventSourceUserData, OUR_TAG)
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


def in_place(where, saved, main):
    """With a saved window, it must match. Without one, any window filling most of the main display counts:
    the menu bar and Dock mean it is never exactly the size of the screen."""
    if saved:
        return same_place(where, saved)
    if not where or not main:
        return False
    x, y, w, h = where
    mx, my, mw, mh = main
    return abs(x - mx) <= TOLERANCE and 0 <= y - my <= 60 and w >= mw * 0.95 and h >= mh * 0.85


def run(cfg, mac=None, sleep=time.sleep, password=keychain_password, code=twofa_code, say=print):
    """Returns True if it signed in, False if there was nothing to do. Raises LoginStop otherwise."""
    mac = mac or Mac()
    delays = cfg["delays"]
    if not getattr(mac, "can_read_titles", lambda: True)():
        raise LoginStop("This process lacks Screen Recording permission, so it cannot read window titles. "
                        "Run it from YoChat (voice), or allow your terminal in Privacy & Security.")
    # Firefox may still be redirecting to Microsoft, so give the sign-in page a few seconds to appear.
    covered = False  # the sign-in page is open, but a recorder or another app is on top of it
    for _ in range(int(delays.get("wait_for_signin", 10)) * 5):
        if signed_out(mac, cfg):
            break
        title = getattr(mac, "title_of", lambda owner: "")(cfg["browser"])
        covered = bool(re.search(cfg["signin_title"], title, re.I))
        if covered:
            say(f"Bringing Firefox in front of {mac.front()[0]}")
            mac.activate(cfg["browser"])
        sleep(0.2)
    else:
        if covered:
            raise LoginStop(f"The sign-in page is open, but {mac.front()[0]} stays in front, so I did not type.")
        seen = getattr(mac, "title_of", lambda owner: "")(cfg["browser"])
        say(f"Gave up waiting: in front {mac.front()[0]}, Firefox shows “{seen[:60]}”")
        say("No sign-in needed")
        return False
    where = mac.front_bounds()
    if in_place(where, cfg.get("window"), mac.main_frame()):
        for needed in ("account", "no_app"):
            if needed not in cfg["clicks"]:
                raise LoginStop("Run ./scripts/assistant login calibrate first")
        run_fixed(cfg, mac, sleep, password, code, say)  # the fast path: fixed positions
    else:
        say("Firefox is not where it was calibrated, so reading the page")
        run_by_text(cfg, mac, sleep, password, code, say)
    end, away = time.monotonic() + delays["after_code"], 0
    while time.monotonic() < end and away < 3:
        away = 0 if signed_out(mac, cfg) or not mac.front()[1] else away + 1
        sleep(0.2)
    if signed_out(mac, cfg):
        raise LoginStop("Still on the sign-in page. I did not retry.")
    say("Signed in")
    return True


def look(mac, *phrases):
    see = getattr(mac, "see", None)
    return see(*phrases) if see else [mac.find(phrase) for phrase in phrases]


def wait_for(cfg, mac, sleep, text, seconds):
    """Check the page until the words are on it. No fixed pause: each screen read is itself the interval.
    Returns their position, or None after about `seconds`."""
    for _ in range(max(1, int(seconds / 0.5))):
        require_signin_page(mac, cfg)
        if pos := look(mac, text)[0]:
            return pos
        sleep(0.05)
    return None


def choose_account(cfg, mac, sleep, say, fixed=None):
    """Fixed position first, then the position read off the page. The password is typed only once the
    password page is actually showing, because a lost click would otherwise send it nowhere useful."""
    t = cfg["texts"]
    for _ in range(int(cfg["delays"].get("find", 14) / 0.5)):  # the title appears before the page has drawn
        require_signin_page(mac, cfg)
        password_page, account_list = look(mac, t["password"], t["pick"])
        if password_page:
            return
        if account_list:
            break
        sleep(0.05)
    else:
        raise LoginStop("The sign-in page showed neither the account list nor a password box")
    say("Choosing account")
    if fixed:
        mac.click(*fixed)
        if wait_for(cfg, mac, sleep, t["password"], 3):
            return
        say("First click missed, clicking the account name")
    if pos := wait_for(cfg, mac, sleep, t["account"], 3):
        mac.click(*pos)
        if wait_for(cfg, mac, sleep, t["password"], 6):
            return
    raise LoginStop("Clicking your account did nothing, so I did not type your password. "
                    "Check that Yo Chat is allowed under Accessibility.")


def until_shown(cfg, mac, sleep, phrase, limit, say):
    """Carry on the moment the next page shows `phrase`. `limit` is the old fixed pause, so this is never
    a longer wait, and a phrase that is never recognised just behaves as the pause did."""
    end = time.monotonic() + limit
    while time.monotonic() < end:  # no title check here: it can blink between pages, and nothing is sent
        if look(mac, phrase)[0]:
            return
        sleep(0.05)
    if limit:
        say(f"Waited the full pause, did not read “{phrase}”")


def run_fixed(cfg, mac, sleep, password, code, say):
    delays, clicks = cfg["delays"], cfg["clicks"]
    choose_account(cfg, mac, sleep, say, clicks["account"])
    require_signin_page(mac, cfg)
    say("Entering password")
    mac.type(password(cfg))
    mac.press("return")
    until_shown(cfg, mac, sleep, cfg["texts"]["no_app"], delays["page"] + 1, say)
    require_signin_page(mac, cfg)
    say("Choosing another way to verify")
    mac.click(*clicks["no_app"])
    until_shown(cfg, mac, sleep, cfg["texts"]["method" if "method" in clicks else "code"], delays["after_click"], say)
    if "method" in clicks:
        require_signin_page(mac, cfg)
        mac.click(*clicks["method"])
        until_shown(cfg, mac, sleep, cfg["texts"]["code"], delays["after_click"], say)
    require_signin_page(mac, cfg)
    say("Entering 2FA code")
    mac.type(code(cfg))
    mac.press("return")


def run_by_text(cfg, mac, sleep, password, code, say):
    """Same sequence, but each target is found by its words on screen, wherever the window is. It waits for
    each page to appear instead of using fixed delays, and clicks nothing it cannot read."""
    t, limit = cfg["texts"], cfg["delays"].get("find", 14)

    choose_account(cfg, mac, sleep, say)
    require_signin_page(mac, cfg)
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


def opens_blackboard(step):
    return step.kind == "open" and "blackboard." in str(step.text).casefold()


def blackboard_last(steps):
    """Put Blackboard after anything else being opened, so its sign-in page is the tab in front."""
    return tuple(sorted(steps, key=opens_blackboard))


def configured(root):
    return bool(load(root)["clicks"].get("account")) and bool(load(root)["clicks"].get("no_app"))


def allowed(s):
    """Same trust gate as downloads, minus the held-frames check: sign-in pages hold frames by design."""
    return (s.owner and not s.local and not s.target_app and not s.private_capture
            and s.mode in ("drive", "background") and (s.mode != "drive" or s.consent)
            and not s.stopping and not s.guard_tripped())


def record(root, message):
    """Which step the sign-in reached, in local/logs/login.log. Step names only."""
    try:
        path = Path(root) / "logs/login.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a") as out:
            out.write(f"{time.strftime('%m-%d %H:%M:%S')} {message}\n")
    except OSError:
        pass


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

    def say(message, **_):
        messages.append(message)
        record(root, message)

    try:
        await asyncio.to_thread(run, load(root), sleep=sleep, say=say)
    except asyncio.CancelledError:
        cancelled.set()
        raise
    except LoginStop as why:
        record(root, f"Stopped: {why}")
        return await notice(str(why))
    except Exception as why:
        record(root, f"Failed: {type(why).__name__}")
        return await notice("Sign-in helper failed. See ./scripts/assistant login run")
    if messages and messages[-1] in ("Signed in", "No sign-in needed"):
        await notice("Blackboard: " + messages[-1].lower())
