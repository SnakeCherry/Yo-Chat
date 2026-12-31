import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall.assistant import ocr, voice_result
from freefall.types import Frame


def line(text, x=100, y=100):
    return {"line": text, "words": [
        dict(t=t, x=x + 60 * i, y=y, w=50, h=16) for i, t in enumerate(text.split())
    ]}


@pytest.mark.parametrize("request_text", [
    'Click on "when the system".', 'Click on, when the system?', 'Click on “When the System.”',
    "click the YouTube video beginning with When the system", "Click on when the system.",
])
def test_wrapped_title(request_text):
    data = {"lines": [line("When the"), line("System Stops Working", y=121)]}
    assert ocr.plan(data, request_text) == ("click", 155, 108, "When the System Stops Working")
    assert not ocr.matches(data, "when the system")  # unattended sign-in uses single lines


def test_columns_rows_duplicates_and_risk():
    data = {"lines": [line("When the"), line("System fails", x=500, y=122), line("System fails", y=270)]}
    assert not ocr.plan(data, "click when the system")
    data["lines"].extend([line("System fails", y=120), line("When the system works", y=400)])
    assert ocr.plan(data, "click when the system")[0] == "choose"
    assert not ocr.plan(data, 'click "when the system and then buy"')
    assert not ocr.plan({"lines": [line("Delete Account")]}, 'click "Account"')


@pytest.mark.parametrize("title", ["When the system fails", "When the systern fails"])
def test_link_corroborated_by_visible_prefix(monkeypatch, title):
    frame = Frame(b"", 800, 500, 0, meta={"display": 1})
    s = SimpleNamespace(
        capabilities={"ax.query"}, state={"frontmost_bundle": "org.mozilla.firefox"},
        ax_query=AsyncMock(return_value=[dict(role="AXLink", title="When the System Fails",
                                              x=45, y=45, w=160, h=25)]),
        displays={1: dict(origin=[0, 0], width_pt=1600, height_pt=1000)},
        ax_frame=[800, 500], ring=SimpleNamespace(newest=lambda: frame),
        stopping=False, guard_tripped=lambda: False, assistant_notice=AsyncMock(),
    )
    data = {"lines": [line(title), line("Click on When the System", y=450)]}
    monkeypatch.setattr(ocr, "read_screen", lambda: data)
    click = AsyncMock()
    monkeypatch.setattr(ocr, "click", click)

    async def run():
        voice_result.current.set(voice_result.VoiceResult())
        assert await ocr.handle(s, "Click on when the system.")
        click.assert_awaited_once()
        assert click.await_args.args[1] == 108

    asyncio.run(run())
