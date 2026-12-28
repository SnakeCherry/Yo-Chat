import asyncio
from unittest.mock import AsyncMock, Mock

import pytest

from freefall.assistant import screen
from freefall.types import Frame


def button(name, x=10, role="AXButton", **kw):
    return dict(title=name, role=role, x=x, y=20, w=20, h=20, **kw)


def snapshot(*controls):
    return dict(app="Fixture", windows=[[0, 0, 200, 100]], frame=[200, 100], complete=True,
                elements=list(controls))


@pytest.fixture
def voice():
    session = Mock(state={}, target_app=None, stopping=False, frames_held=None, capabilities={"ax.query"})
    session.frame_hold.return_value = session.guard_tripped.return_value = False
    session.ring.newest.return_value = Frame(b"a", 200, 100, 0, seq=1)
    session.emit = AsyncMock()
    session.ax_snapshot = AsyncMock(return_value=snapshot(button("Next")))
    brain = Mock(elements=None, raw=AsyncMock(), timings=[Mock(extra={})])
    brain.interrupted.is_set.return_value = brain.killswitch.stopped = False
    return session, brain


def run(voice, phrase):
    steps = screen.parse(phrase)
    assert steps
    return asyncio.run(screen.run(*voice, steps))


@pytest.mark.parametrize("text", ["click Settings", "press enter", "type wait for Save", "click A then type B",
                                  "click A then click B then click C then click D"])
def test_leave_existing_commands_alone(text):
    assert not screen.parse(text)


def test_find_spatial_is_read_only(voice):
    s, b = voice
    s.ax_snapshot.return_value = snapshot(button("Profile"), button("Settings", 40))
    assert run(voice, "find the gear next to my profile") == []
    s.emit.assert_awaited_once()
    b.raw.assert_not_awaited()


def test_result_order_skips_navigation(voice):
    s, _ = voice
    s.ax_snapshot.return_value = snapshot(button("Search result B", 140, "AXLink"), button("Home", 10, "AXLink"),
                                          button("Search result A", 60, "AXLink"))
    assert run(voice, "click the second search result") == ["click 150 30"]


@pytest.mark.parametrize("reason", ["risk", "disabled", "secure", "duplicate", "partial", "stale", "hold", "stop"])
def test_fail_closed(voice, reason):
    s, b = voice
    obs = s.ax_snapshot.return_value
    if reason == "risk":
        obs["elements"][0]["title"] = "Delete"
    elif reason == "disabled":
        obs["elements"][0]["enabled"] = False
    elif reason == "secure":
        obs["elements"].append(button("Secret", secure=True))
    elif reason == "duplicate":
        obs["elements"].append(button("Other", 50))
    elif reason == "partial":
        obs["complete"] = False
    elif reason == "hold":
        s.frame_hold.return_value = "locked"
    elif reason == "stop":
        b.interrupted.is_set.return_value = True
    else:
        def change():
            s.ring.newest.return_value = Frame(b"changed", 200, 100, 1, seq=2)
            return obs
        s.ax_snapshot.side_effect = change
    with pytest.raises(screen.Unverified):
        run(voice, "click the button in the top left")
    b.raw.assert_not_awaited()


def test_requery_after_navigation(voice):
    s, b = voice
    s.ax_snapshot.side_effect = [snapshot(button("Next")), snapshot(button("Finish", 120))]

    async def transition(predicate, timeout):
        new = Frame(b"next", 200, 100, 1, seq=2)
        assert predicate(new)
        s.ring.newest.return_value = new
        return new

    s.ring.wait_for = transition
    assert run(voice, "click Next, then press Finish") == ["click 20 30", "click 130 30"]
    assert b.raw.await_count == 2


def test_denial_stops_chain(voice):
    s, b = voice
    b.timings[0].extra["verdict"] = "deny"
    run(voice, "click Next then click Finish")
    b.raw.assert_awaited_once()
    s.ax_snapshot.assert_awaited_once()


@pytest.mark.parametrize("text", ["click Next then click Finish if ready", "wait for Next then click A or B",
                                  "click Next then click Finish unless cancelled", "click Next\nthen click Finish"])
def test_never_dispatch_prefix_of_conditional_plan(text):
    assert not screen.parse(text)


def test_wait_pins_app_even_without_bundle_metadata(voice):
    s, b = voice
    obs = snapshot(button("Next"))
    s.ax_snapshot.side_effect = [obs, dict(obs, app="Different")]
    with pytest.raises(screen.Unverified, match="Application changed"):
        run(voice, "wait for Next then click Next")
    b.raw.assert_not_awaited()


def test_no_transition_no_second_click(voice):
    s, b = voice
    s.ring.wait_for = AsyncMock(return_value=None)
    with pytest.raises(screen.Unverified, match="No screen change"):
        run(voice, "click Next then click Finish")
    b.raw.assert_awaited_once()
