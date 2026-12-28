from io import BytesIO
import math

import pytest
from PIL import Image, ImageDraw, ImageOps

from freefall.live.icons import detect
from freefall.types import Frame


def picture(kind, size=32, inverse=False, count=1):
    glyph = Image.new("L", (100, 100), 255)
    pen = ImageDraw.Draw(glyph)
    if kind == "search":
        pen.ellipse((5, 5, 71, 71), outline=0, width=9)
        pen.line((60, 60, 94, 94), fill=0, width=10)
    elif kind == "plus":
        pen.rectangle((45, 5, 55, 95), fill=0)
        pen.rectangle((5, 45, 95, 55), fill=0)
    elif kind == "gear":
        points = []
        for i in range(32):
            a = math.pi * (i - 0.5) / 16
            r = 47 if i % 4 < 2 else 36
            points.append((50 + r * math.cos(a), 50 + r * math.sin(a)))
        pen.polygon(points, fill=0)
        pen.ellipse((31, 31, 69, 69), fill=255)
    else:
        pen.ellipse((5, 5, 95, 95), outline=0, width=9)
    image = Image.new("L", (320, 180), 255)
    for i in range(count):
        image.paste(glyph.resize((size, size)), (40 + i * 160, 50))
    buf = BytesIO()
    (ImageOps.invert(image) if inverse else image).save(buf, "JPEG", quality=78)
    return Frame(buf.getvalue(), 320, 180, 0)


@pytest.mark.parametrize("kind", ["search", "gear", "plus"])
@pytest.mark.parametrize("size", [24, 32, 48])
@pytest.mark.parametrize("inverse", [True, False])
def test_local_detection(kind, size, inverse):
    hit, = detect(picture(kind, size, inverse), kind)
    assert math.dist(hit.center, (40 + size/2, 50 + size/2)) <= 2


@pytest.mark.parametrize("kind", ["search", "gear", "plus"])
def test_distractors_and_invalid_frames(kind):
    assert not detect(picture("circle"), kind)
    assert not detect(Frame(b"invalid", 320, 180, 0), kind)
    assert len(detect(picture(kind, count=2), kind)) == 2
