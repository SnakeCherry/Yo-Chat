"""Find text on screen with Apple's built-in text recognition and click it. No language model.

Order of play for "click applied security": the accessibility table first (locate.py), then this, then the
screen model. Recognition is local (Vision, ~0.2 s). The screenshot is taken to a private temp file, read once and
deleted. A phrase that is on screen once is clicked. If it is there several times, each one gets a numbered badge
and the next "1", "two", ... picks it (Picks). Risky words are never clicked from OCR text alone.
"""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import tempfile
import sys
import threading
import time
from contextlib import suppress
from pathlib import Path

from .. import instant
from . import ROOT, context, locate, metrics, voice_result
from .vision_worker import worker

SWIFT = r'''
import Foundation
import Vision
import AppKit

func recognize(_ data: Data, _ w: Double, _ h: Double) throws -> Data {
guard let rep = NSBitmapImageRep(data: data), let image = rep.cgImage else { throw CocoaError(.fileReadCorruptFile) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
try VNImageRequestHandler(cgImage: image).perform([request])
var screen = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
if w > 0, h > 0 {
    screen = CGRect(x: 0, y: 0, width: w, height: h)
}
var lines: [[String: Any]] = []
for observation in request.results ?? [] {
    guard let candidate = observation.topCandidates(1).first else { continue }
    let text = candidate.string
    var words: [[String: Any]] = []
    text.enumerateSubstrings(in: text.startIndex..<text.endIndex, options: .byWords) { word, range, _, _ in
        guard let word = word, let box = try? candidate.boundingBox(for: range)?.boundingBox else { return }
        words.append(["t": word, "x": Double(box.minX * screen.width), "y": Double((1 - box.maxY) * screen.height),
                      "w": Double(box.width * screen.width), "h": Double(box.height * screen.height)])
    }
    lines.append(["line": text, "words": words])
}
let out: [String: Any] = ["screen": [Double(screen.width), Double(screen.height)], "lines": lines]
return try JSONSerialization.data(withJSONObject: out)
}

if CommandLine.arguments == [CommandLine.arguments[0], "--worker"] {
    while true {
        var fd = pollfd(fd: STDIN_FILENO, events: Int16(POLLIN), revents: 0)
        guard poll(&fd, 1, 30000) > 0, let line = readLine() else { break }
        autoreleasepool {
            let fields = line.split(separator: " ", maxSplits: 2)
            guard fields.count == 3, let w = Double(fields[0]), let h = Double(fields[1]),
                  let data = Data(base64Encoded: String(fields[2])),
                  let out = try? recognize(data, w, h) else { exit(2) }
            FileHandle.standardOutput.write(out + Data([10]))
        }
    }
} else {
    let args = CommandLine.arguments
    guard args.count == 2 || args.count == 4 else { exit(2) }
    let data = args[1] == "-" ? FileHandle.standardInput.readDataToEndOfFile() : FileManager.default.contents(atPath: args[1])
    guard let data else { exit(2) }
    let out = try recognize(data, args.count == 4 ? Double(args[2]) ?? 0 : 0, args.count == 4 ? Double(args[3]) ?? 0 : 0)
    FileHandle.standardOutput.write(out + Data([10]))
}
'''

# Words that must never be clicked on the strength of recognised text alone.
RISKY = re.compile(
    r"\b(delete|remove|erase|format|uninstall|pay|buy|purchase|order|checkout|send|submit|confirm|transfer|"
    r"sign out|log out|logout|password|passcode|unsubscribe|cancel subscription|empty trash)\b", re.I
)
MIN_CHARS = 3
# The app keeps at most 8 lasting drawings; fading ones are gone before anyone can answer.
MAX_PICKS = 8
PICK_SECONDS = 30
BADGE_GAP = 16  # points left of the text, so the number does not cover it
NUMBERS = {w: n for n, names in enumerate((
    "1 one won first 1st", "2 two to too second 2nd", "3 three third 3rd", "4 four for fourth 4th",
    "5 five fifth 5th", "6 six sixth 6th", "7 seven seventh 7th", "8 eight ate eighth 8th",
), 1) for w in names.split()}
ANSWER = re.compile(
    r"(?:(?:click|press|tap|select|choose|pick)(?: on)? )?(?:the )?(?:(?:number|option) )?(\w+)(?: one| option)?(?: please)?",
    re.I,
)
DISMISS = re.compile(r"(?:cancel|none(?: of (?:them|those))?|neither|never ?mind|no)", re.I)


def number(text):
    """The choice a reply names ("1", "number two", "the third one"), else None."""
    m = ANSWER.fullmatch(text.strip(" .!?,"))
    return NUMBERS.get(m[1].casefold()) if m else None


_build_lock = threading.Lock()


def binary():
    with _build_lock:
        return _binary()


def _binary():
    exe = ROOT / "runtime/ocr-find"
    stamp = exe.with_suffix(".sha")
    digest = hashlib.sha256(SWIFT.encode()).hexdigest()
    if exe.is_file() and stamp.is_file() and stamp.read_text() == digest:
        return exe
    exe.parent.mkdir(parents=True, exist_ok=True)
    source = exe.with_suffix(".swift")
    source.write_text(SWIFT)
    done = subprocess.run(["/usr/bin/swiftc", "-O", str(source), "-o", str(exe)], capture_output=True, text=True, timeout=240)
    if done.returncode != 0:
        raise RuntimeError("swiftc failed: " + (done.stderr.strip().splitlines() or [""])[-1])
    stamp.write_text(digest)
    return exe


def read_frame(frame):
    """Recognise only the supplied session image, in frame pixels."""
    if sys.platform != "darwin" or not frame.jpeg or min(frame.width, frame.height) <= 0:
        return None
    return worker.read(binary(), frame.jpeg, frame.width, frame.height, 3)


def read_region(rect=None):
    """Recognised text for the main display, or for rect=(x, y, w, h) in global points (any display).
    Region results carry data["origin"] so matches() reports global coordinates."""
    exe = binary()
    folder = ROOT / "cache/tmp"
    folder.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(suffix=".png", dir=folder)
    os.close(fd)
    try:
        if rect:
            x, y, w, h = (int(v) for v in rect)
            subprocess.run(["/usr/sbin/screencapture", "-x", "-R", f"{x},{y},{w},{h}", "-t", "png", name], check=True, timeout=10)

        else:
            subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "png", name], check=True, timeout=10)
            w = h = 0
        data = worker.read(exe, Path(name).read_bytes(), w, h, 20)
        data["origin"] = (x, y) if rect else (0, 0)
        return data
    finally:
        Path(name).unlink(missing_ok=True)


def read_screen():
    return read_region(None)


def norm(text):
    return re.sub(r"[^\w]+", " ", text.casefold()).split()


def wrapped_titles(lines, phrase):
    """Join only aligned, closely spaced title lines. Click the first line."""
    want = norm(phrase)
    for first in lines:
        prefix = norm(first["line"])
        if not first["words"] or not prefix or len(prefix) >= len(want) or want[:len(prefix)] != prefix:
            continue
        a = first["words"][0]
        for second in lines:
            if not second["words"]:
                continue
            b = second["words"][0]
            if not (0.6 * a["h"] <= b["h"] <= 1.6 * a["h"]
                    and abs(a["x"] - b["x"]) <= a["h"]
                    and 0.7 * a["h"] <= b["y"] - a["y"] <= 2.1 * a["h"]):
                continue
            title = first["line"] + " " + second["line"]
            if norm(title)[:len(want)] == want and not RISKY.search(title):
                yield title, first["words"]
                break


def occurrences(data, phrase, *, wrap=True):
    """Every place the phrase is on screen, in reading order. Tier 1: the line is the phrase."""
    want = [w for w in norm(phrase) if w not in locate.FILLER]
    found = []
    if not want:
        return found
    ox, oy = data.get("origin", (0, 0))
    for entry in data["lines"]:
        words = [(n, w) for w in entry["words"] for n in norm(w["t"]) if n not in locate.FILLER]
        names = [n for n, _ in words]
        for i in range(len(names) - len(want) + 1):
            if names[i:i + len(want)] != want:
                continue
            boxes = [w for _, w in words[i:i + len(want)]]
            x0, y0 = min(b["x"] for b in boxes), min(b["y"] for b in boxes)
            x1, y1 = max(b["x"] + b["w"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
            found.append({"tier": 1 if len(names) == len(want) else 2, "x": round((x0 + x1) / 2 + ox),
                          "y": round((y0 + y1) / 2 + oy), "left": round(x0 + ox), "line": entry["line"]})
    if wrap and len(want) > 1:
        for title, boxes in wrapped_titles(data["lines"], phrase):
            left = min(b["x"] for b in boxes)
            right = max(b["x"] + b["w"] for b in boxes)
            y = boxes[0]["y"] + boxes[0]["h"] / 2
            found.append({"tier": 2, "x": round((left + right) / 2 + ox), "y": round(y + oy),
                          "left": round(left + ox), "line": title})
    return sorted(found, key=lambda m: (m["y"], m["x"]))


def matches(data, phrase):
    """(tier, centre_x, centre_y, line) for the best places the phrase is on screen: whole lines if any."""
    found = occurrences(data, phrase, wrap=False)
    best = min((m["tier"] for m in found), default=None)
    return [(m["tier"], m["x"], m["y"], m["line"]) for m in found if m["tier"] == best]


def safe_phrase(request):
    m = locate.request_match(request)
    if not m or locate.COMPOUND.search(m[1]) or RISKY.search(m[1]):
        return None
    phrase = m[1].strip()
    return phrase if len(phrase) >= MIN_CHARS else None


def plan(data, request):
    """Return a unique click, a choice of matches, or None."""
    phrase = safe_phrase(request)
    if not phrase:
        return None
    return decision_for(phrase, occurrences(data, phrase))


def decision_for(phrase, found):
    if not found or any(RISKY.search(m["line"]) for m in found):
        return None
    if len(found) > 1:
        return ("choose", phrase, found)
    return ("click", found[0]["x"], found[0]["y"], found[0]["line"])


async def click(x, y):
    from .login import Mac

    await asyncio.to_thread(Mac().click, x, y)


class Picks:
    """The numbered badges on screen, waiting for the user to say which one."""

    def __init__(self, s):
        self.s = s
        self.phrase = None
        self.places = []
        self.ids = []
        self.timer = None

    @property
    def waiting(self):
        return bool(self.places)

    async def offer(self, phrase, found):
        """Badge each place and ask. False when nothing could be drawn."""
        await self.clear()
        places, lines = [], []
        try:
            await self.s.fresh()
            frame = self.s.ring.newest()
            for place in found:
                at = instant.pointer_in_frame(max(place["left"] - BADGE_GAP, 2), place["y"], frame, self.s.displays)
                if not at or len(places) == MAX_PICKS:
                    continue
                places.append(place)
                n = len(places)
                lines.append(f"step {n} {at[0]} {at[1]} @yc-pick{n} color=red keep")
            if not places:
                return False
            self.ids = [f"yc-pick{n}" for n in range(1, len(places) + 1)]
            drawn = await self.s.draw_lines(lines)
        except Exception:
            drawn = []
        if len(drawn) != len(lines) or not all(line.endswith(" (ok)") for line in drawn):
            await self.clear()
            return False
        self.phrase, self.places = phrase, places
        self.timer = asyncio.get_running_loop().call_later(
            PICK_SECONDS, lambda: self.s.side_job(self.clear()))
        count = len(places)
        shown = f"first {count} of {len(found)}" if count < len(found) else str(count)
        await self.s.assistant_notice(f"“{phrase}”: {shown} matches. Which one? Say 1 to {count}.")
        return True

    async def clear(self):
        """Forget the question and take the badges off the screen."""
        if self.timer:
            self.timer.cancel()
        ids, self.ids, self.places, self.timer = self.ids, [], [], None
        if ids:
            with suppress(Exception):  # they may already be gone (Esc, drawing turned off)
                await self.s.draw_lines([f"erase @{i}" for i in ids])

    async def reply(self, text):
        """True when the text answered the question. Anything else drops the question and runs as usual."""
        if not self.waiting:
            return False
        if DISMISS.fullmatch(text.strip(" .!?,")):
            await self.clear()
            await self.s.assistant_notice("Cancelled")
            return True
        if (n := number(text)) is None:
            await self.clear()
            return False
        if n > len(self.places):
            await self.s.assistant_notice(f"Say a number from 1 to {len(self.places)}")
            return True
        place, phrase = self.places[n - 1], self.phrase
        await self.clear()
        if self.s.turn_busy():
            await self.s.assistant_notice("Another task is running. Say “click” again afterwards.")
            return True
        try:  # the page may have scrolled or changed since the badges went up
            now = occurrences(await asyncio.to_thread(read_screen), phrase)
        except Exception:
            now = []
        near = [m for m in now if abs(m["x"] - place["x"]) <= 12 and abs(m["y"] - place["y"]) <= 12]
        if len(near) != 1 or RISKY.search(near[0]["line"]) or near[0]["line"] != place["line"]:
            await self.s.assistant_notice(f"The screen changed. Say “click {phrase}” again.")
            return True
        if self.s.stopping or self.s.guard_tripped():
            return True
        if not await click_once(self.s, phrase, near[0], place.get("pin")):
            return True
        await self.s.assistant_notice(f"Click sent to “{phrase}” number {n}")
        return True


async def browser_links(s, phrase, pins=None):
    # Only query from a speech task. Typed requests can own the socket receive loop.
    if ("ax.query" not in getattr(s, "capabilities", ())
            or not (voice_result.current.get() or asyncio.current_task() is getattr(s, "transcription", None))
            or not context.browser(s.state.get("frontmost_bundle"))):
        return []
    want = norm(phrase)
    if not want:
        return []
    snapshot = {}
    if pins is not None and hasattr(s, "ax_snapshot") and voice_result.current.get():
        snapshot = await s.ax_snapshot() or {}
        nodes = snapshot.get("elements")
    else:
        nodes = await s.ax_query()
    frame = s.ring.newest()
    if not frame or s.ax_frame != [frame.width, frame.height]:
        return []
    links = []
    for node in nodes or ():
        if node.get("role") != "AXLink" or not locate.available(node):
            continue
        name = locate.element_name(node)
        if norm(name)[:len(want)] != want or RISKY.search(name):
            continue
        x, y, w, h = (node.get(k) for k in ("x", "y", "w", "h"))
        if all(isinstance(v, (int, float)) for v in (x, y, w, h)) and w > 0 and h > 0:
            rect = (x, y, x + w, y + h)
            links.append(rect)
            if pins is not None and snapshot.get("window_token") and snapshot.get("page_token"):
                pins[rect] = (snapshot["window_token"], snapshot["page_token"], node.get("link_token"), name)
    return links


def inside_link(s, place, links):
    point = instant.pointer_in_frame(place["x"], place["y"], s.ring.newest(), s.displays)
    return point and any(x <= point[0] < right and y <= point[1] < bottom
                         for x, y, right, bottom in links)


async def click_once(s, phrase, place, pin):
    feedback = voice_result.current.get()
    if pin:
        pins = {}
        links = await browser_links(s, phrase, pins)
        matches = [rect for rect in links if inside_link(s, place, [rect])]
        if len(matches) != 1 or pins.get(matches[0]) != pin or not pin[2]:
            await s.assistant_notice("The link changed. Please choose it again.")
            return False
    if s.stopping or s.guard_tripped():
        return False
    if feedback and feedback.turn is not None and getattr(getattr(s.live, "backend", None), "turn", None) != feedback.turn:
        return False
    await click(place["x"], place["y"])
    if feedback and pin and pin[2] and pin[2] != pin[1]:
        for _ in range(5):
            await asyncio.sleep(0.18)
            if s.stopping or s.guard_tripped():
                break
            snapshot = await s.ax_snapshot() or {}
            if snapshot.get("window_token") != pin[0]:
                break
            if snapshot.get("page_ready") is True and snapshot.get("page_token") == pin[2]:
                feedback.report = "The selected link's destination is visible."
                break
    return True


async def handle(s, text):
    """True when the request was handled here, False to carry on to the screen model."""
    if not (phrase := safe_phrase(text)):
        return False
    front = getattr(s, "state", {}).get("frontmost_bundle")
    links = []
    pins = {}
    with suppress(TimeoutError, ValueError):
        links = await browser_links(s, phrase, pins)
    try:
        started = time.monotonic()
        data = await asyncio.to_thread(read_screen)
        if timing := metrics.voice.get():
            timing.router.record("Voice", ocr_ms=(time.monotonic()-started)*1000)
    except Exception:
        return False
    if front != getattr(s, "state", {}).get("frontmost_bundle"):
        await s.assistant_notice("The active app changed. Please repeat the click.")
        return True
    # The app may still be showing the microphone transcript over the page.
    found = [m for m in occurrences(data, phrase) if norm(m["line"]) != norm(text)]
    if links:
        frame = s.ring.newest()
        if not frame or s.ax_frame != [frame.width, frame.height]:
            await s.assistant_notice("The screen changed. Please repeat the click.")
            return True
        # Ignore unrelated mentions (e.g. the voice caption) outside matching links.
        found = [m for m in found if inside_link(s, m, links)]
        if not found and len(links) == 1 and len(norm(phrase)) >= 3:
            # AX supplies the full title when Vision loses its last word.
            prefix = norm(phrase)[:-1]
            found = [m for m in occurrences(data, " ".join(prefix)) if inside_link(s, m, links)
                     and norm(m["line"])[:len(prefix)] == prefix and not RISKY.search(m["line"])]
            if len(found) != 1:
                found = []
        if not found or (len(links) > 1 and len(found) == 1):
            await s.assistant_notice("I couldn't identify one visible link. Say more of the title.")
            return True
    if pins:
        for place in found:
            choices = [rect for rect in links if inside_link(s, place, [rect])]
            if len(choices) != 1 or choices[0] not in pins:
                await s.assistant_notice("I couldn't identify one visible link. Say more of the title.")
                return True
            place["pin"] = pins[choices[0]]
    decision = decision_for(phrase, found)
    if not decision:
        if context.browser(front) and re.match(r"^(?:please )?click\b", text, re.I) and (
                not getattr(s, "health", None) or not s.health.ready("spark")):
            await s.assistant_notice("I couldn't find a safe match on screen. Say more of the title.")
            return True
        return False
    if s.stopping or s.guard_tripped():
        return True
    if decision[0] == "choose":
        _, phrase, found = decision
        if feedback := voice_result.current.get():
            feedback.report = "Which match do you mean? Say the number or more of the title."
        if not await s.picks.offer(phrase, found):
            if feedback:
                feedback.report = "There are several matches. Say more of the title."
            await s.assistant_notice(f"“{phrase}” appears {len(found)} times on screen. Say more of the name.")
        return True
    if not await click_once(s, phrase, found[0], found[0].get("pin")):
        return True
    await s.assistant_notice("Click sent to “" + phrase + "”")
    return True
