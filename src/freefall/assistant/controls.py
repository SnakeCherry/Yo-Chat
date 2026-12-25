"""Strict owner-only Mac actions. No generated scripts or unscoped typing."""

import asyncio
import json
import plistlib
import re
import time
from pathlib import Path
from urllib.parse import quote_plus

from ..instant import Intent


_apps = {}
_expires = 0.0


async def warm_catalog():
    if time.monotonic() >= _expires:
        await asyncio.to_thread(catalog)


def catalog():
    global _apps, _expires
    if time.monotonic() < _expires:
        return _apps
    found = {}
    for root in (
        Path("/Applications"),
        Path.home() / "Applications",
        Path("/System/Applications"),
        Path("/System/Applications/Utilities"),
        Path("/System/Library/CoreServices"),
    ):
        for path in (*root.glob("*.app"), *root.glob("*/*.app")):
            if path.parent.suffix == ".app":
                continue
            try:
                data = plistlib.loads((path / "Contents/Info.plist").read_bytes())
                bundle = data["CFBundleIdentifier"]
                if not re.fullmatch(r"[A-Za-z0-9.-]+", bundle) or data.get("LSBackgroundOnly"):
                    continue
                for label in (path.stem, data.get("CFBundleDisplayName"), data.get("CFBundleName")):
                    if isinstance(label, str) and label:
                        found.setdefault(label.casefold(), set()).add(bundle)
            except (ValueError, TypeError, OSError, KeyError, plistlib.InvalidFileException):
                continue
    _apps, _expires = found, time.monotonic() + 120
    return found


def ask(text):
    return Intent("clarify", text=text)


def allowed(query):
    return (
        len(query) <= 100
        and query.isprintable()
        and not re.search(
            r"\b(?:and then|then|and (?:open|type|send|click|delete|download)|password|passcode|secret|token|api key)\b",
            query,
            re.I,
        )
    )


def find(text, browser):
    options = {
        "next match": "next",
        "previous match": "previous",
        "close the find bar": "dismiss",
        "close find bar": "dismiss",
        "close find": "dismiss",
    }
    op = options.get(text.casefold(), "find")
    query = ""
    if op == "find":
        m = re.fullmatch(
            r"(?:find(?: (?:the )?(?:word|phrase|text))?|search (?:this|the) page for)(?: (.*))?", text, re.I
        )
        if not m:
            return
        query = re.sub(r"(?:^| )(?:on|in) (?:this |the )?page$", "", m[1] or "", flags=re.I).strip(' “”"')
        query = re.sub(r"^(?:on|in) (?:this |the )?page(?: for)?[ ,:]+", "", query, flags=re.I)
        if not allowed(query):
            return ask("Please give one short, non-private Find query.")
    if not browser:
        return ask("Bring the browser page to the front first.")
    return Intent("browser_find", text=browser, operation=op, query=query, keys=("cmd", "f"))


def youtube(router, text, browser):
    text = re.sub(r"^you ?tube search ", "search YouTube for ", text, flags=re.I)
    for op, pattern in (
        ("first", r"(?:play|click|open) (?:the )?(?:first|top) (?:video|result)"),
        ("selected", r"(?:play|click) (?:that|this|the) video"),
        ("pause", r"pause (?:this|the) video"),
        ("resume", r"(?:resume|play)(?: (?:this|the) video)?"),
        ("full", r"full ?screen (?:this|the) video"),
        ("skip", r"skip (?:this |the )?ad"),
    ):
        if re.fullmatch(pattern, text, re.I):
            if not browser and op in ("resume", "pause"):
                return
            if not browser:
                return ask("Bring the YouTube tab to the front.")
            return Intent("player", text=browser, operation=op, keys=("space",))
    m = re.fullmatch(
        r"(?:(?:open|launch|go (?:to|on)) you ?tube,? (?:and )?)?"
        r"(?:(play|search(?: for| up)?|type) (?:on |in )?you ?tube(?: for)?[ ,:]+(.+)"
        r"|(play|search(?: for| up)?|type) (.+?) (?:on|in|into) you ?tube"
        r"|(?:play|search(?: for| up)?|type) (.+))",
        text,
        re.I,
    )
    if not m:
        return
    if m[5] and not re.match(r"(?:open|launch|go (?:to|on)) you ?tube", text, re.I):
        return
    query = (m[2] or m[4] or m[5]).strip()
    if not allowed(query) or not query:
        return ask("Give a short YouTube title without private information.")
    play = (m[1] or m[3] or "").lower() == "play" or bool(m[5] and re.search(r"\bplay ", text[: m.start(5)], re.I))
    url = "https://www.youtube.com/results?search_query=" + quote_plus(query)
    if play:
        known = router.voice_action("play on YouTube " + query)
        if known and known.kind == "youtube" and "/watch?" in known.text:
            url = known.text
    return Intent("youtube", text=url, operation="play" if play else "search", query=query)


def rank(query, entries):
    def words(s):
        return set(re.findall(r"\w+", s.casefold())) - {"official", "video", "audio", "hd", "4k", "lyrics"}

    wanted = words(query)
    scores = {}
    for e in entries:
        if not isinstance(e, dict) or e.get("is_live") or e.get("live_status") in ("is_live", "is_upcoming"):
            continue
        vid = e.get("id", "")
        title = e.get("title") or ""
        if not isinstance(vid, str) or not re.fullmatch(r"[\w-]{11}", vid, re.ASCII) or not isinstance(title, str):
            continue
        tokens = words(title)
        if (
            tokens & {"sponsored", "playlist", "advertisement"}
            or not wanted
            or not wanted <= tokens | words(str(e.get("channel", "")))
        ):
            continue
        if (tokens - wanted) & {"instrumental", "piano", "cover", "remix", "live", "karaoke", "slowed", "sped"}:
            continue
        scores[vid] = 4 * len(wanted & tokens) + 2 * int("official" in title.casefold()) - 0.2 * len(tokens - wanted)
    ordered = sorted(scores, key=scores.get, reverse=True)
    if len(ordered) > 1 and scores[ordered[0]] - scores[ordered[1]] < 0.5:
        return "ambiguous"
    return ordered[0] if ordered else None


async def lookup(query):
    binary = next(
        (
            p / "yt-dlp"
            for p in (Path.home() / ".local/bin", Path("/opt/homebrew/bin"), Path("/usr/local/bin"))
            if (p / "yt-dlp").is_file()
        ),
        None,
    )
    if not binary or not allowed(query):
        return None
    proc = None
    try:
        proc = await asyncio.create_subprocess_exec(
            str(binary),
            "--ignore-config",
            "--no-plugin-dirs",
            "--flat-playlist",
            "--skip-download",
            "--socket-timeout",
            "3",
            "--retries",
            "0",
            "--dump-single-json",
            "--",
            "ytsearch5:" + query,
            stdin=asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
        )
        data, _ = await asyncio.wait_for(proc.communicate(), 5)
        return rank(query, json.loads(data)["entries"]) if not proc.returncode else None
    except (TimeoutError, OSError, ValueError, KeyError, TypeError):
        return None
    finally:
        if proc and proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
            await proc.wait()


def match(router, request, browser, front):
    text = re.sub(r"^(?:(?:can|could|would) you )?(?:please )?", "", request, flags=re.I)
    text = re.sub(r"(?:,? please)?[.!?]*$", "", text, flags=re.I)
    if not text or not text.isprintable():
        return
    action = youtube(router, text, browser) or find(text, browser)
    if action:
        return action
    s = text.casefold().replace("minimize", "minimise").replace("maximize", "maximise")
    if s in ("exit fullscreen", "exit full screen", "leave full screen"):
        s = "unfull this"
    s = re.sub(r"^mini mise ", "minimise ", s)
    if re.fullmatch(r"(?:minimise|unfull screen) (?:(?:the|this) )?video", s):
        s = "unfull this"
    s = re.sub(r"^maxi mise ", "maximise ", s)
    s = re.sub(r"^(?:focus|bring up|show me) ", "switch to ", s)
    s = re.sub(r"^start ", "launch ", s)
    if m := re.fullmatch(r"bring (.+) back", s):
        s = "restore " + m[1]
    if m := re.fullmatch(r"(?:move|tile|snap) (.+?) (?:to (?:the )?)?(left|right)", s):
        s = m[2] + " " + m[1]
    if re.fullmatch(
        r"(?:close|restore|open|switch to) (?:the |a )?(?:new |last |current |previous |closed )?(?:tab|find bar)", s
    ):
        return
    m = re.fullmatch(
        r"(open|launch|switch to|close|hide|restore|unhide|minimise|maximise|fill|full ?screen|unfull|left|right|quit) (.+)",
        s,
    )
    if not m:
        return
    verb, name = m.groups()
    name = re.sub(r"^(?:my|the) ", "", name)
    if name.endswith(" window") and name not in router.names:
        name = name[:-7]
    if verb in ("open", "launch", "switch to") and name == "youtube" and name not in router.websites:
        return Intent("youtube", text="https://www.youtube.com/")
    if verb in ("open", "launch", "switch to") and (
        name in router.folders
        or name in router.websites
        or name in ("downloads", "documents", "desktop", "movies", "pictures")
    ):
        return
    if verb == "quit":
        return ask("Quit is separate from closing a window. Use the app’s Quit menu.")
    if name in ("that", "it", "previous", "previous app", "last", "last app"):
        bundle = "recent"
    elif name in ("this", "current", "front", "window", "this app", "this application", "current app"):
        bundle = front
    else:
        canonical = router.names.get(name, name)
        ids = catalog().get(canonical.casefold(), set())
        if len(ids) > 1:
            return ask("Several apps match. Please specify the full app name.")
        if not ids:
            if verb == "switch to":
                return ask("Which running app do you mean?")
            if verb in ("open", "launch"):
                if name in router.names or name in router.websites or name in router.folders:
                    return
                if re.fullmatch(r"[\w '-]{1,60}", name) and not re.search(
                    r"\b(?:and|or|then|first|next|last|selected|new|link|item|tab|page|folder)\b", name
                ):
                    return Intent("open", text=name)
                return
            return ask("Which installed app or window do you mean?")
        bundle = next(iter(ids))
    if not bundle:
        return ask("Bring the intended window to the front.")
    op = {
        "launch": "open",
        "switch to": "switch",
        "full screen": "fullscreen",
        "fill": "maximise",
        "unhide": "restore",
    }.get(verb, verb)
    if op == "open":
        if bundle == "recent":
            return ask("Please name the app to open.")
        return Intent("open", text=router.names.get(name, name), operation="activate", query=bundle)
    chord = {
        "close": ("cmd", "w"),
        "minimise": ("cmd", "m"),
        "hide": ("cmd", "h"),
        "fullscreen": ("control", "cmd", "f"),
        "unfull": ("control", "cmd", "f"),
        "maximise": ("fn", "control", "up"),
        "left": ("fn", "control", "left"),
        "right": ("fn", "control", "right"),
    }
    return Intent("named_window", text=bundle, operation=op, keys=chord.get(op, ("cmd", "grave")))

# These chords are independently allowlisted by the signed app and bound to
# the foreground bundle. JSON can name these actions but cannot supply keys.
EXTRA = {
    "close tab": "cmd+w", "hard refresh": "cmd+shift+r", "browser downloads": "cmd+shift+j",
    "history": "cmd+y", "bookmark": "cmd+d", "private window": "cmd+shift+p",
    "new window": "cmd+n", "new chat": "cmd+n", "save": "cmd+s", "save as": "cmd+shift+s",
    "cut": "cmd+x", "rename": "return", "duplicate": "cmd+d", "quick look": "space",
    "get info": "cmd+i", "parent folder": "cmd+up", "new folder": "cmd+shift+n",
    "escape": "escape", "enter": "return", "screenshot": "cmd+shift+3", "lock screen": "control+cmd+q",
    "hide others": "cmd+option+h", "show desktop": "f11", "next desktop": "control+right",
    "previous desktop": "control+left", "print": "cmd+p", "preferences": "cmd+comma",
    "bold": "cmd+b", "italic": "cmd+i", "underline": "cmd+u", "paste plain": "cmd+shift+v",
    "slightly louder": "volumeup", "slightly quieter": "volumedown",
}
FINDER = {"rename", "duplicate", "quick look", "get info", "parent folder", "new folder"}


def extra(request, browser, front):
    label = request.casefold().rstrip(" .!?")
    if label.startswith("quit "):
        target = label[5:]
        if target not in ("this", "this app", "current app", "this application"):
            matches = catalog().get(target, set())
            if len(matches) != 1 or front not in matches:
                return ask("Bring the app you want to quit to the front.")
        if front:
            return Intent("press", text=front, operation="quit", keys=("cmd", "q"))
    if label == "open downloads folder":
        return Intent("open", text="Downloads")
    if label == "copy link":
        if not browser:
            return ask("Bring the browser page to the front.")
        return Intent("sequence", steps=tuple(Intent("browser", text=browser, keys=("cmd", k)) for k in ("l", "c")))
    if label == "browser downloads" and not browser:
        return Intent("open", text="Downloads")
    if label in ("centre window", "other monitor") and front:
        return Intent("named_window", text=front, operation="centre" if label.startswith("centre") else "monitor",
                      keys=("fn", "control", "down"))
    if m := re.fullmatch(r"(?:set |turn )?(?:the )?volume (?:to |at )?(100|[0-9]{1,2})(?: ?%| percent)?", label):
        return Intent("press", operation="volume", text=front or "", keys=("volumeup",), query=m[1])
    if re.match(r"^(?:set |turn )?(?:the )?volume (?:to |at )?\d", label):
        return ask("Choose a volume between 0 and 100.")
    if label not in EXTRA:
        return
    if not front:
        return ask("Bring the intended application to the front.")
    if label in FINDER and front != "com.apple.finder":
        return ask("Bring Finder to the front first.")
    if label in ("close tab", "hard refresh", "history", "private window", "browser downloads", "bookmark") and not browser:
        return ask("Bring the browser to the front.")
    if label == "new chat" and front not in ("com.openai.chat", "com.openai.codex"):
        return ask("Bring ChatGPT to the front.")
    chord = EXTRA[label]
    if browser == "org.mozilla.firefox":
        chord = {"history": "cmd+shift+h", "browser downloads": "cmd+j"}.get(label, chord)
    elif browser and label == "private window":
        chord = "cmd+shift+n"
    return Intent("press", text=front, operation=label.replace(" ", "_"), keys=tuple(chord.split("+")))
