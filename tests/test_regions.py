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


@pytest.fixture
def live():
    from freefall.live.resolve import Resolver
    from freefall.live.agent import LiveAgent

    session = Mock()
    session.ring.newest.return_value = screen()
    session.emit = AsyncMock()
    resolver = Resolver(AsyncMock(return_value=[CONTROL]), AsyncMock(), session.ring.newest)
    resolver.grounder.locate.return_value = (10, 20)
    return LiveAgent(session, Mock(), resolver, AsyncMock())


def test_local_first(live):
    hit = asyncio.run(live.tool_find("Library", "top right"))
    assert hit["via"] == "region_ax"
    live.resolver.ax_query.return_value = [dict(CONTROL, enabled=False)]
    reply = asyncio.run(live.tool_check('Is "Library" enabled?', "top right"))
    assert reply["answer"] == "no"
    assert not asyncio.run(live.tool_find("Library", "top right"))["found"]
    live.resolver.grounder.locate.assert_not_called()
    live.decider.decide.assert_not_called()


def test_region_projection_and_cache(live):
    r = live.resolver
    for _ in range(2):
        hit = asyncio.run(r.find("badge in the bottom right corner"))
        assert (hit.x, hit.y) == (410, 320)
    r.grounder.locate.assert_awaited_once()
    tile = r.grounder.locate.await_args.args[1]
    assert (tile.width, tile.height) == (401, 301)
    assert r.stats["region_cache"] == 1
    live.s.ring.newest.return_value = screen("blue")
    assert not hit.current(r.frame())
    assert asyncio.run(r.find_region("badge", "bottom right")).via == "region_grounder"


def test_no_silent_full_frame_retry(live):
    r = live.resolver
    assert asyncio.run(r.find_region("badge", "around Missing")) is None
    r.grounder.locate.assert_not_called()
    r.grounder.locate.return_value = (401, 0)
    assert asyncio.run(r.find_region("badge", "bottom right")) is None
    r.grounder.locate.assert_awaited_once()


def test_discard_changed_screen(live):
    async def move(target, tile):
        live.s.ring.newest.return_value = screen("blue")
        return (5, 5)

    live.resolver.grounder.locate.side_effect = move
    assert asyncio.run(live.resolver.find_region("badge", "right")) is None


def test_scoped_and_global_checks(live):
    live.decider.decide.return_value = [Mock(probability=0.9)]
    assert asyncio.run(live.tool_check("Is it red?", "around Library"))["ok"]
    tile, = live.decider.decide.await_args.kwargs["images"]
    assert (tile.width, tile.height) == (156, 105)
    asyncio.run(live.tool_check("Is it red?"))
    assert live.decider.decide.await_args.kwargs["images"] == [live.s.ring.newest()]


def test_cached_check_is_scoped_to_one_frame(live):
    live.decider.decide.return_value = [Mock(probability=0.9)]
    for _ in range(2):
        assert asyncio.run(live.tool_check("Is it blue?", "bottom"))["ok"]
    live.decider.decide.assert_awaited_once()
    live.s.ring.newest.return_value = screen("red")
    asyncio.run(live.tool_check("Is it blue?", "bottom"))
    assert live.decider.decide.await_count == 2


def test_held_frame_cannot_reach_verifier(live):
    live.resolver.frame = lambda: None
    assert not asyncio.run(live.tool_check("Is it blue?", "bottom"))["ok"]
    live.decider.decide.assert_not_called()


def test_grounder_cannot_select_disabled_control(live):
    live.resolver.ax_query.return_value = [dict(CONTROL, enabled=False)]
    live.resolver.grounder.locate.return_value = (340, 18)
    assert asyncio.run(live.resolver.find_region("folder symbol", "top right")) is None


def test_stale_verification_fails(live):
    async def change(*args, **kwargs):
        live.s.ring.newest.return_value = screen("blue")
        return [Mock(probability=0.99)]

    live.decider.decide.side_effect = change
    assert not asyncio.run(live.tool_check("Is it white?", "top"))["ok"]


def test_live_ordinal_never_guesses_or_calls_grounder(live):
    resolver = live.resolver
    resolver.ax_query.return_value = [CONTROL, dict(CONTROL, x=20)]
    hit = asyncio.run(resolver.find("the second button"))
    assert hit and (hit.x, hit.y) == (750, 20)
    assert asyncio.run(resolver.find("third button")) is None
    resolver.grounder.locate.assert_not_awaited()
