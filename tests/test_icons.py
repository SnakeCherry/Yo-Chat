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


def control(title, x, y, **kwargs):
    return dict(title=title, x=x, y=y, w=24, h=24, role="AXButton", **kwargs)


def test_spatial_directions_and_ties():
    from freefall.live.spatial import nearest, Box

    anchor = Box(80, 80, 20, 20)
    boxes = [Box(x, y, 20, 20) for x, y in [(45, 80), (115, 80), (80, 45), (80, 115)]]
    for relation, expected in zip(("left of", "right of", "above", "below"), boxes):
        assert nearest(boxes, anchor, relation) == expected
    assert nearest(boxes, anchor, "beside") is None
    assert nearest([Box(280, 80, 20, 20)], anchor, "near") is None
    assert nearest([anchor], anchor, "next to") is None


def test_anchor_alias_and_local_pixels():
    import asyncio
    from freefall.live import spatial

    request = spatial.parse("the little gear next to my profile picture")
    frame = picture("gear", count=2)
    avatar = control("Avatar", 90, 54)
    def run(*elements):
        return asyncio.run(spatial.locate(request, elements, frame))

    assert run() is None
    assert run(avatar, control("Profile", 150, 54)) is None
    box, via = run(avatar)
    assert via == "icon" and box.center[0] < 80
    assert run(avatar, control("Locked", 44, 54, enabled=False)) is None
    assert run(avatar, control("Settings", 125, 54, enabled=False)) is None
    box, via = run(avatar, control("Settings", 125, 54))
    assert via == "ax_spatial" and box.x == 125


def test_resolver_without_inference_and_stale_reference():
    import asyncio
    from unittest.mock import AsyncMock, Mock
    from freefall.live.agent import LiveAgent
    from freefall.live.resolve import Resolver

    frame = picture("gear", count=2)
    session = Mock()
    session.ring.newest.return_value = frame
    ax = AsyncMock(return_value=[control("Avatar", 90, 54)])
    model = AsyncMock()
    resolver = Resolver(ax, model, session.ring.newest)
    agent = LiveAgent(session, Mock(), resolver, None)
    line, error = asyncio.run(agent._resolve_line('click @"gear next to my profile picture"'))
    assert error is None and line == "click 56 66"
    session.ring.newest.return_value = picture("search")
    assert asyncio.run(agent._resolve_line("click @t1"))[0] is None
    assert asyncio.run(agent._resolve_line("click 56 66"))[0] is None
    model.locate.assert_not_called()


def test_ambiguous_icons_never_fall_through_to_a_guess():
    import asyncio
    from unittest.mock import AsyncMock
    from freefall.live.resolve import Resolver

    frame = picture("plus", count=2)
    model = AsyncMock()
    resolver = Resolver(None, model, lambda: frame)
    assert asyncio.run(resolver.find("plus icon")) is None
    model.locate.assert_not_called()


@pytest.mark.parametrize("width", [10, 12, 14])
def test_round_progress_ring_is_not_a_gear(width):
    image = Image.new("L", (64, 64), 255)
    ImageDraw.Draw(image).ellipse((6, 6, 56, 56), outline=0, width=width)
    buf = BytesIO()
    image.save(buf, "JPEG")
    assert not detect(Frame(buf.getvalue(), 64, 64, 0), "gear")


def test_cache_per_image_and_ax_shortcut(monkeypatch):
    import asyncio
    from unittest.mock import AsyncMock, Mock
    from freefall.live import spatial
    from freefall.live.resolve import Resolver

    scan = Mock(wraps=detect)
    monkeypatch.setattr(spatial, "detect", scan)
    frame = picture("gear")
    query = AsyncMock(return_value=[control("Settings", 40, 50)])
    resolver = Resolver(query, None, lambda: frame)
    assert asyncio.run(resolver.find("gear icon")).via == "ax_spatial"
    scan.assert_not_called()
    query.return_value = []
    for _ in range(2):
        assert asyncio.run(resolver.find("gear icon")).via == "icon"
    assert scan.call_count == 1
    frame = picture("gear", inverse=True)
    assert asyncio.run(resolver.find("gear icon")).via == "icon"
    assert scan.call_count == 2


def test_capture_pause_during_detection_discards_result(monkeypatch):
    import asyncio
    from freefall.live import spatial
    from freefall.live.resolve import Resolver

    current = picture("gear")

    def pause(frame, kind):
        nonlocal current
        current = None
        return detect(frame, kind)

    monkeypatch.setattr(spatial, "detect", pause)
    resolver = Resolver(None, None, lambda: current)
    assert asyncio.run(resolver.find("gear icon")) is None
    assert resolver.stats["miss"] == 1
