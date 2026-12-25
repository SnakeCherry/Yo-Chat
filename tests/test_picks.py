"""“Click X” with several X on screen: numbered badges, then “1” clicks the first."""

import asyncio

import pytest

from freefall import instant
from freefall.assistant import ocr
from freefall.commands import Command, parse_line


def line(y):
    return {"line": "Digital Humanities", "words": [{"t": "Digital", "x": 100, "y": y, "w": 60, "h": 14},
                                                    {"t": "Humanities", "x": 170, "y": y, "w": 90, "h": 14}]}


def screen(*ys):
    return {"lines": [line(y) for y in ys]}


@pytest.mark.parametrize("text,n", [("1", 1), ("One.", 1), ("number two", 2), ("the third one", 3),
                                    ("click 2", 2), ("option 4 please", 4), ("To.", 2)])
def test_spoken_numbers(text, n):
    assert ocr.number(text) == n


@pytest.mark.parametrize("text", ["open Gmail", "play one", "one more time", "9", "click digital humanities"])
def test_other_speech_is_not_a_number(text):
    assert ocr.number(text) is None


class Frame:
    width, height, meta = 720, 450, {"display": 1}


class Session:
    displays = {1: {"origin": [0, 0], "width_pt": 1440, "height_pt": 900}}
    stopping = False
    draws = True

    def __init__(self):
        self.drawn, self.said = [], []
        self.ring = self
        self.picks = ocr.Picks(self)

    def newest(self):
        return Frame()

    async def fresh(self):
        pass

    async def draw_lines(self, lines):
        for text in lines:
            assert isinstance(parse_line(text, width=720, height=450), Command), text
        self.drawn += lines
        return [f"{t} (ok)" if self.draws else f"{t} (not drawn: paused)" for t in lines]

    async def assistant_notice(self, text):
        self.said.append(text)

    def turn_busy(self):
        return False

    def guard_tripped(self):
        return False

    def side_job(self, coro):
        return asyncio.ensure_future(coro)


@pytest.fixture
def page(monkeypatch):
    state = {"data": screen(100, 300, 500), "clicks": []}

    async def click(x, y):
        state["clicks"].append((x, y))

    monkeypatch.setattr(ocr, "read_screen", lambda: state["data"])
    monkeypatch.setattr(ocr, "click", click)
    return state


def run(*replies, s=None, before=None):
    s = s or Session()

    async def go():
        assert await ocr.handle(s, "Click on Digital Humanities.")
        if before:
            before()
        return [await s.picks.reply(r) for r in replies]

    return s, asyncio.run(go())


def test_numbers_each_match_then_clicks_the_chosen_one(page):
    s, handled = run("one")
    assert handled == [True] and page["clicks"] == [(180, 107)]
    assert [t.split()[:2] for t in s.drawn[:3]] == [["step", "1"], ["step", "2"], ["step", "3"]]
    assert s.drawn[0].split()[2:4] == [str(v) for v in instant.pointer_in_frame(84, 107, Frame(), s.displays)]
    assert s.drawn[3:] == [f"erase @yc-pick{n}" for n in (1, 2, 3)]
    assert s.said[0].endswith("Which one? Say 1 to 3.") and not s.picks.waiting


def test_out_of_range_asks_again_and_other_speech_drops_the_question(page):
    s, handled = run("7", "open Gmail", "1")
    assert handled == [True, False, False] and not page["clicks"]
    assert "Say a number from 1 to 3" in s.said


def test_cancel(page):
    s, handled = run("never mind")
    assert handled == [True] and not page["clicks"] and s.drawn[-1].startswith("erase")


def test_no_click_when_the_page_moved(page):
    s, _ = run("2", before=lambda: page.update(data=screen(60, 260, 460)))
    assert not page["clicks"] and "screen changed" in s.said[-1]


def test_falls_back_when_nothing_can_be_drawn(page):
    s = Session()
    s.draws = False
    run(s=s)
    assert not s.picks.waiting and "Say more of the name" in s.said[-1]


def test_at_most_eight_badges(page):
    page["data"] = screen(*range(50, 850, 80))
    s, _ = run()
    assert len(s.picks.places) == 8 and "first 8 of 10" in s.said[-1]


def test_our_click_is_tagged_so_it_does_not_pause_the_app():
    """The Mac app treats an untagged click as the user taking over, and pauses."""
    from types import SimpleNamespace

    from freefall.act.quartz import OUR_TAG
    from freefall.assistant import login

    posted = []
    quartz = SimpleNamespace(
        kCGEventMouseMoved=5, kCGEventLeftMouseDown=1, kCGEventLeftMouseUp=2, kCGMouseButtonLeft=0,
        kCGMouseEventClickState=1, kCGEventSourceUserData=42, kCGHIDEventTap=0,
        CGEventCreateMouseEvent=lambda *a: {},
        CGEventSetIntegerValueField=lambda event, field, value: event.__setitem__(field, value),
        CGEventPost=lambda tap, event: posted.append(event),
    )
    mac = login.Mac.__new__(login.Mac)
    mac.q = quartz
    mac.click(10, 20)
    assert [e[42] for e in posted] == [OUR_TAG] * 3
