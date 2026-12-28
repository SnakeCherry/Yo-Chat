"""Explicit scope for Live vision. All rectangles use screenshot pixels."""

import re
from dataclasses import dataclass
from io import BytesIO

from PIL import Image

from ..types import Frame


@dataclass(frozen=True)
class Region:
    left: int
    top: int
    right: int
    bottom: int

    def contains(self, point):
        x, y = point
        return self.left <= x < self.right and self.top <= y < self.bottom

    def project(self, point):
        x, y = point
        if type(x) is int and type(y) is int and 0 <= x < self.right-self.left and 0 <= y < self.bottom-self.top:
            return x + self.left, y + self.top
        return None

    def crop(self, frame):
        if not (0 <= self.left < self.right <= frame.width and 0 <= self.top < self.bottom <= frame.height):
            return None
        if frame.width * frame.height > 16_000_000:
            return None
        try:
            with Image.open(BytesIO(frame.jpeg), formats=["JPEG"]) as im:
                if im.size != (frame.width, frame.height):
                    return None
                tile = im.crop((self.left, self.top, self.right, self.bottom))
                buf = BytesIO()
                tile.save(buf, "JPEG", quality=85)
                return Frame(buf.getvalue(), tile.width, tile.height, frame.t, seq=frame.seq)
        except (OSError, ValueError, Image.DecompressionBombError):
            return None


def normal(text):
    return " ".join(text.casefold().split())


def box(el, frame):
    x, y, w, h = (el.get(k) for k in ("x", "y", "w", "h"))
    if not all(type(v) is int for v in (x, y, w, h)):
        return None
    if min(x, y) < 0 or min(w, h) <= 0 or x+w > frame.width or y+h > frame.height:
        return None
    return Region(x, y, x+w, y+h)


def named(el, target):
    return any(isinstance(v := el.get(k), str) and normal(v) == normal(target) for k in ("title", "label", "placeholder"))


def scope(name, frame, elements):
    name = normal(name)
    w, h = frame.width, frame.height
    if name.startswith("around "):
        anchors = [e for e in elements if named(e, name[7:])]
        if len(anchors) != 1 or anchors[0].get("secure") or anchors[0].get("hidden") or anchors[0].get("subrole") == "AXSecureTextField":
            return None
        anchor = box(anchors[0], frame)
        if not anchor:
            return None
        pad = max(32, min(w, h) // 8)
        region = Region(max(0, anchor.left-pad), max(0, anchor.top-pad),
                        min(w, anchor.right+pad), min(h, anchor.bottom+pad))
        if (region.right-region.left)*(region.bottom-region.top) > w*h*0.65:
            return None
        return region
    if not re.fullmatch(r"(?:(?:top|bottom) )?(?:left|right)|top|bottom", name):
        return None
    return Region(w//2 if "right" in name else 0, h//2 if "bottom" in name else 0,
                  w//2 if "left" in name else w, h//2 if "top" in name else h)


def candidates(elements, region, frame):
    for el in elements:
        rect = box(el, frame)
        if rect is None or el.get("hidden") or el.get("secure") or el.get("subrole") == "AXSecureTextField":
            continue
        x, y = (rect.left + rect.right)//2, (rect.top + rect.bottom)//2
        if region.left <= x < region.right and region.top <= y < region.bottom:
            yield el, (x, y)


def split_target(text):
    match = re.fullmatch(r"(.+?) in the ((?:(?:top|bottom)[ -])?(?:left|right)|top|bottom)(?: corner| half)?", text, re.I)
    if match:
        return match[1], match[2].replace("-", " ")
    return text, ""
