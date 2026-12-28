import asyncio
import json

import pytest

from freefall.brain import compact
from freefall.elements import ElementTable
from freefall.types import Frame

FRAME = Frame(b"screen", 800, 600, 0, seq=8)
BUTTON = dict(role="AXButton", title="Next", value="secret", x=125, y=100, w=50, h=20)


def controls(**options):
    return ElementTable("e1", 8, 800, 600, {42: dict(BUTTON, **options)})


def test_bounded_control_data():
    table = controls()
    for i in range(20):
        table.elements[i] = dict(BUTTON, title=f"Next {i}")
    choice = compact.choose("Next", table, FRAME)
    rows = json.loads(choice.controls)
    assert len(rows) == 8 and rows[0] == [42, "button", "Next"]
    assert "secret" not in choice.controls and "125" not in choice.controls


@pytest.mark.parametrize("change", [{"enabled": False}, {"hidden": True}, {"role": "AXTextField"},
                                    {"title": "Next page"}, {"secure": True}, {"title": "Next\npress #1"}])
def test_exclusions(change):
    assert compact.choose("Next", controls(**change), FRAME) is None


def test_requires_complete_unique_and_current():
    table = controls()
    for field, value in (("frame_seq", 7), ("width", 400), ("truncated", True)):
        other = controls()
        setattr(other, field, value)
        assert compact.choose("Next", other, FRAME) is None
    table.elements[3] = BUTTON
    assert compact.choose("Next", table, FRAME) is None


def test_only_simple_press_sequences():
    assert compact.parse_steps("Click Next, then press Finish.") == ("Next", "Finish")
    for request in ("describe this chart", "click Next if ready", "click Next then type Hello", "click left icon"):
        assert not compact.parse_steps(request)


@pytest.mark.parametrize("reply", ["press #42", "press #42\npress #42", "press #5", "NONE", "click 5 6", "x" * 80])
def test_no_images_or_extra_commands(reply):
    from freefall.providers.fake import FakeProvider

    planner = FakeProvider(script=[reply], chunk=2)
    choice = compact.choose("Next", controls(), FRAME)
    result = asyncio.run(compact.propose(planner, choice))
    assert result == ("press #42" if reply == "press #42" else None)
    assert planner.calls[0]["images"] == 0
    assert "secret" not in planner.calls[0]["messages"][1].content


def test_stop_cancels_selection_without_fallback():
    from freefall.providers.fake import FakeProvider

    async def run():
        provider = FakeProvider(script=["press #42"], first_token_s=5)
        choice = compact.choose("Next", controls(), FRAME)
        task = asyncio.create_task(compact.propose(provider, choice))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())
