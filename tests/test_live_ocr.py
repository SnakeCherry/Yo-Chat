import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from freefall.assistant import ocr
from freefall.live.resolve import Resolver
from freefall.types import Frame


def screen():
    return {"lines": [{"line": "Watch later", "words": [
        dict(t="Watch", x=10, y=20, w=50, h=20),
        dict(t="later", x=70, y=20, w=40, h=20),
    ]}]}


@pytest.fixture
def setup(monkeypatch):
    frame = Frame(b"session", 200, 100, 0)
    reader = Mock(return_value=screen())
    monkeypatch.setattr(ocr, "read_frame", reader)
    grounder = AsyncMock()
    grounder.locate.return_value = (2, 3)
    resolver = Resolver(AsyncMock(return_value=[]), grounder, lambda: frame)
    return resolver, reader, frame


def find(resolver, target="Watch later"):
    return asyncio.run(resolver.find(target, wait_s=0))


def test_ax_first(setup):
    resolver, reader, _ = setup
    resolver.ax_query.return_value = [
        dict(role="AXButton", title=title, x=x, y=0, w=10, h=10)
        for x, title in enumerate(["Watch later today", "Watch later"])
    ]
    hit = find(resolver)
    assert hit.via == "ax" and hit.x == 6
    reader.assert_not_called()


def test_local_before_models(setup):
    resolver, reader, frame = setup
    resolver.chooser = AsyncMock()
    resolver.ax_query.return_value = [dict(role="AXButton", title="Home", x=0, y=0, w=1, h=1)]
    hit = find(resolver)
    reader.assert_called_once_with(frame)
    assert (hit.via, hit.x, hit.y, hit.label) == ("ocr", 60, 30, "Watch later")
    assert resolver.stats["ocr"] == 1
    assert hit.current(frame) and not hit.current(Frame(b"changed", 200, 100, 1))
    resolver.chooser.decide.assert_not_called()
    resolver.grounder.locate.assert_not_called()


@pytest.mark.parametrize("target", ["Delete account", "Watch then open", "ab"])
def test_skip_unsafe_or_short(setup, target):
    resolver, reader, _ = setup
    find(resolver, target)
    reader.assert_not_called()


@pytest.mark.parametrize("issue", ["duplicate", "failure", "changed", "outside", "risky_line"])
def test_fallback(setup, issue):
    resolver, reader, frame = setup
    if issue == "duplicate":
        reader.return_value["lines"] *= 2
    elif issue == "failure":
        reader.side_effect = OSError()
    elif issue == "changed":
        resolver.frame = Mock(side_effect=[frame, None, None])
        assert find(resolver) is None
        return
    elif issue == "outside":
        frame.width = 30
    else:
        reader.return_value["lines"][0]["line"] = "Delete Watch later"
    assert find(resolver).via.startswith("grounder:")


def test_disabled_target(setup):
    resolver, reader, _ = setup
    resolver.ax_query.return_value = [dict(role="AXButton", title="Watch later", enabled=False)]
    assert find(resolver) is None
    reader.assert_not_called()
    resolver.grounder.locate.assert_not_called()


def test_live_ref_rejected_after_frame_change(setup):
    from freefall.live.agent import LiveAgent

    resolver, _, frame = setup
    session = Mock()
    session.ring.newest.return_value = frame
    agent = LiveAgent(session, Mock(), resolver, None)
    ref = agent._ref(find(resolver))
    assert asyncio.run(agent._resolve_line(f"click @{ref}")) == ("click 60 30", None)
    session.ring.newest.return_value = Frame(b"new", 200, 100, 1)
    line, error = asyncio.run(agent._resolve_line(f"click @{ref}"))
    assert line is None and "screen changed" in error
    assert asyncio.run(agent._resolve_line("click 60 30"))[0] is None


def test_duplicate_names_require_disambiguation(setup):
    resolver, reader, _ = setup
    resolver.ax_query.return_value = [
        dict(role="AXButton", title="Watch later", x=x, y=0, w=10, h=10)
        for x in (0, 80)
    ]
    reader.return_value["lines"] *= 2
    assert find(resolver).via.startswith("grounder:")
    resolver.ax_query.return_value[1]["layer"] = "menu"
    assert find(resolver).x == 85


@pytest.mark.parametrize("change", ["jpeg", "display", "hold_generation", "expiry", "width"])
def test_cache_requires_same_capture_and_fresh_text(setup, change):
    resolver, reader, frame = setup

    async def run():
        async def lookup():
            return await resolver.find("Watch later", wait_s=0)

        assert (await lookup()).via == "ocr"
        frame.seq += 1
        assert (await lookup()).via == "ocr"
        assert reader.call_count == 1 and resolver.stats["ocr_cache"] == 1
        if change == "jpeg":
            frame.jpeg = b"different"
        elif change == "width":
            frame.width += 1
        elif change == "expiry":
            key, _, data = resolver._ocr_entry
            resolver._ocr_entry = key, 0, data
        else:
            frame.meta[change] = 2
        assert (await lookup()).via == "ocr"
        assert reader.call_count == 2
        resolver.frame = lambda: None
        assert await lookup() is None
        assert resolver._ocr_entry is None

    asyncio.run(run())


def test_same_image_after_capture_restart_invalidates_reference(setup):
    resolver, _, frame = setup
    hit = find(resolver)
    frame.meta["hold_generation"] = 1
    assert not hit.current(frame)
