import asyncio
from io import BytesIO
from unittest.mock import AsyncMock, Mock

import pytest
from PIL import Image

from freefall.live.regions import Region, scope
from freefall.types import Frame


def screen(color="white"):
    buf = BytesIO()
    Image.new("RGB", (801, 601), color).save(buf, "JPEG")
    return Frame(buf.getvalue(), 801, 601, 1, seq=42)


CONTROL = dict(title="Library", role="AXButton", x=720, y=10, w=60, h=20)


@pytest.mark.parametrize("name", ["top", "bottom", "left", "right", "top left", "bottom left", "top right", "bottom right"])
def test_projection(name):
    f = screen()
    region = scope(name, f, [])
    tile = region.crop(f)
    assert tile.seq == f.seq and tile.t == f.t and not tile.meta
    assert region.project((0, 0)) == (region.left, region.top)
    assert region.project((tile.width-1, tile.height-1)) == (region.right-1, region.bottom-1)
    assert region.project((-1, 0)) is None
    assert region.project((tile.width, 0)) is None


def test_anchor_clip_and_failure():
    f = screen()
    assert scope("around library", f, [CONTROL]) == Region(645, 0, 801, 105)
    for elements in ([], [CONTROL, CONTROL], [dict(CONTROL, secure=True)], [dict(CONTROL, x=-5)]):
        assert scope("around library", f, elements) is None
    assert scope("anywhere", f, []) is None
    assert Region(-1, 0, 40, 40).crop(f) is None
    assert Region(0, 0, 40, 40).crop(Frame(b"broken", 801, 601, 1)) is None
    assert Region(0, 0, 40, 40).crop(Frame(f.jpeg, 800, 600, 1)) is None
