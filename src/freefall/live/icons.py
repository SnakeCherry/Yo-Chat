"""Local monochrome glyph detection on the session's existing image."""

import math
import re
from dataclasses import dataclass
from functools import lru_cache
from io import BytesIO

from PIL import Image, ImageDraw


@dataclass(frozen=True)
class Box:
    x: int
    y: int
    w: int
    h: int

    @property
    def center(self):
        return self.x + self.w // 2, self.y + self.h // 2


# Compare tight, 32-pixel silhouettes. The masks are generated locally.
def silhouette(mask):
    return mask.crop(mask.getbbox()).resize((32, 32), Image.Resampling.BOX).point(
        lambda v: 255 if v >= 128 else 0
    ).convert("1").tobytes()


@lru_cache(maxsize=3)
def templates(kind):
    masks = []
    for stroke in (4, 6, 8):
        image = Image.new("L", (64, 64))
        draw = ImageDraw.Draw(image)
        if kind == "plus":
            draw.line((31, 4, 31, 59), 255, stroke)
            draw.line((4, 31, 59, 31), 255, stroke)
        elif kind == "search":
            draw.ellipse((4, 4, 46, 46), outline=255, width=stroke)
            draw.line((40, 40, 59, 59), 255, stroke)
        elif kind == "gear":
            for tooth in range(8):
                angle = tooth * math.pi / 4
                draw.line((32, 32, 32 + 29 * math.cos(angle), 32 + 29 * math.sin(angle)), 255, 11)
            draw.ellipse((9, 9, 55, 55), fill=255)
            draw.ellipse((24 - stroke, 24 - stroke, 40 + stroke, 40 + stroke), fill=0)
        else:
            raise ValueError("unsupported icon")
        masks.append(int.from_bytes(silhouette(image), "big"))
    return masks


def toothed(mask):
    # Compare the outer radius of adjacent spokes. A thick circular ring
    # can score highly against a gear silhouette but has no teeth.
    w, h = mask.size
    radii = []
    for i in range(32):
        theta = math.pi * i / 16
        dx, dy = math.cos(theta), math.sin(theta)
        for r in range(18, 6, -1):
            x = round((w - 1) * (0.5 + dx * r / 32))
            y = round((h - 1) * (0.5 + dy * r / 32))
            if 0 <= x < w and 0 <= y < h and mask.getpixel((x, y)):
                radii.append(r)
                break
    return len(radii) == 32 and sum(abs(radii[i] - radii[i-2]) >= 2 for i in range(32)) >= 12


def similarity(mask, kind):
    bits = int.from_bytes(silhouette(mask), "big")
    return max((bits & ref).bit_count() / (bits | ref).bit_count() for ref in templates(kind))


def components(mask):
    """Join touching foreground runs, including diagonal strokes. Bound work on photos."""
    pixels = mask.tobytes()
    parents = []
    runs = []
    prior = []

    def root(i):
        while i != parents[i]:
            parents[i] = parents[parents[i]]
            i = parents[i]
        return i

    for y in range(mask.height):
        start = y * mask.width
        row = []
        left = 0
        for match in re.finditer(b"\xff+", pixels[start:start + mask.width]):
            if len(runs) >= 24000:
                raise ValueError("screen too complex")
            x, end = match.span()
            i = len(runs)
            parents.append(i)
            runs.append((x, y, end))
            row.append((x, end, i))
            while left < len(prior) and prior[left][1] < x:
                left += 1
            j = left
            while j < len(prior) and prior[j][0] <= end:
                parents[root(prior[j][2])] = root(i)
                j += 1
        prior = row
    boxes = {}
    for i, (x, y, end) in enumerate(runs):
        key = root(i)
        l, t, r, _ = boxes.get(key, (x, y, end, y))
        boxes[key] = min(l, x), t, max(r, end), y + 1
    for l, t, r, b in boxes.values():
        w, h = r - l, b - t
        if 14 <= min(w, h) and max(w, h) <= 80 and 0.85 <= w / h <= 1.18:
            yield Box(l, t, w, h)


def detect(frame, kind):
    """Return all strong hits or none on incomplete scans. Never capture a display."""
    try:
        with Image.open(BytesIO(frame.jpeg), formats=["JPEG"]) as image:
            if image.size != (frame.width, frame.height) or image.width * image.height > 4_000_000:
                return []
            gray = image.convert("L")
        hits = []
        for dark in (True, False):
            mask = gray.point(lambda v: 255 if (v < 128) == dark else 0)
            for n, box in enumerate(components(mask)):
                if n >= 384:
                    return []
                x, y, w, h = box.x, box.y, box.w, box.h
                crop = mask.crop((x, y, x + w, y + h))
                if similarity(crop, kind) >= 0.72 and (kind != "gear" or toothed(crop)):
                    hits.append(box)
        return hits
    except (OSError, ValueError, Image.DecompressionBombError):
        return []
