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
            draw.line((32, 4, 32, 60), 255, stroke)
            draw.line((4, 32, 60, 32), 255, stroke)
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


def similarity(mask, kind):
    bits = int.from_bytes(silhouette(mask), "big")
    return max((bits & ref).bit_count() / (bits | ref).bit_count() for ref in templates(kind))
