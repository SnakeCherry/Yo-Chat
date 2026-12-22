"""Find text on screen with Apple's built-in text recognition and click it. No language model.

Order of play for "click applied security": the accessibility table first (locate.py), then this, then the
screen model. Recognition is local (Vision, ~0.2 s). The screenshot is taken to a private temp file, read once and
deleted. Only an unambiguous phrase on screen is clicked, and risky words are never clicked from OCR text alone.
"""

import asyncio
import hashlib
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path

from . import ROOT, locate

SWIFT = r'''
import Foundation
import Vision
import AppKit

guard CommandLine.arguments.count == 2 || CommandLine.arguments.count == 4, let data = FileManager.default.contents(atPath: CommandLine.arguments[1]),
      let rep = NSBitmapImageRep(data: data), let image = rep.cgImage else { fputs("no image\n", stderr); exit(2) }
let request = VNRecognizeTextRequest()
request.recognitionLevel = .accurate
request.usesLanguageCorrection = false
try VNImageRequestHandler(cgImage: image).perform([request])
var screen = NSScreen.screens.first?.frame ?? CGRect(x: 0, y: 0, width: 1440, height: 900)
if CommandLine.arguments.count == 4, let w = Double(CommandLine.arguments[2]), let h = Double(CommandLine.arguments[3]), w > 0, h > 0 {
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
print(String(data: try JSONSerialization.data(withJSONObject: out), encoding: .utf8)!)
'''

# Words that must never be clicked on the strength of recognised text alone.
RISKY = re.compile(
    r"\b(delete|remove|erase|format|uninstall|pay|buy|purchase|order|checkout|send|submit|confirm|transfer|"
    r"sign out|log out|logout|password|passcode|unsubscribe|cancel subscription|empty trash)\b", re.I
)
REQUEST = locate.REQUEST
MIN_CHARS = 3


def binary():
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
            args = [str(exe), name, str(w), str(h)]
        else:
            subprocess.run(["/usr/sbin/screencapture", "-x", "-m", "-t", "png", name], check=True, timeout=10)
            args = [str(exe), name]
        done = subprocess.run(args, capture_output=True, text=True, timeout=20, check=True)
        data = json.loads(done.stdout)
        data["origin"] = (x, y) if rect else (0, 0)
        return data
    finally:
        Path(name).unlink(missing_ok=True)


def read_screen():
    return read_region(None)


def norm(text):
    return re.sub(r"[^\w]+", " ", text.casefold()).split()


def matches(data, phrase):
    """(tier, centre_x, centre_y, line) for each place the phrase is on screen. Tier 1: the line is the phrase."""
    want = [w for w in norm(phrase) if w not in locate.FILLER]
    found = []
    if not want:
        return found
    for entry in data["lines"]:
        words = [(n, w) for w in entry["words"] for n in norm(w["t"]) if n not in locate.FILLER]
        names = [n for n, _ in words]
        for i in range(len(names) - len(want) + 1):
            if names[i:i + len(want)] != want:
                continue
            boxes = [w for _, w in words[i:i + len(want)]]
            x0, y0 = min(b["x"] for b in boxes), min(b["y"] for b in boxes)
            x1, y1 = max(b["x"] + b["w"] for b in boxes), max(b["y"] + b["h"] for b in boxes)
            ox, oy = data.get("origin", (0, 0))
            found.append((1 if len(names) == len(want) else 2, round((x0 + x1) / 2 + ox), round((y0 + y1) / 2 + oy), entry["line"]))
    best = min((t for t, *_ in found), default=None)
    return [m for m in found if m[0] == best]


def plan(data, request):
    """What to do with a spoken request: ("click", x, y, label) / ("say", message) / None to pass it on."""
    m = REQUEST.fullmatch(request.strip())
    if not m or locate.COMPOUND.search(m[1]) or len(m[1].strip()) < MIN_CHARS:
        return None
    if RISKY.search(m[1]):
        return None
    found = matches(data, m[1])
    if not found:
        return None
    if len(found) > 1:
        return ("say", f"“{m[1].strip()}” appears {len(found)} times on screen. Say more of the name.")
    _, x, y, line = found[0]
    return ("click", x, y, line)


async def handle(s, text):
    """True when the request was handled here, False to carry on to the screen model."""
    if not (m := REQUEST.fullmatch(text.strip())) or RISKY.search(m[1]) or locate.COMPOUND.search(m[1]):
        return False
    try:
        data = await asyncio.to_thread(read_screen)
    except Exception:
        return False
    decision = plan(data, text)
    if not decision:
        return False
    if decision[0] == "say":
        await s.assistant_notice(decision[1])
        return True
    if s.stopping or s.guard_tripped():
        return True
    from .login import Mac

    await asyncio.to_thread(Mac().click, decision[1], decision[2])
    await s.assistant_notice("Clicked “" + m[1].strip() + "”")
    return True
