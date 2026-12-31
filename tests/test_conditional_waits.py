import asyncio
from contextlib import nullcontext
from unittest.mock import AsyncMock, Mock

import pytest

from freefall.live.agent import LiveAgent
from freefall.live import conditions


def snapshot(name="Continue", **fields):
    return dict(app="Finder", windows=[[0, 0, 400, 300]], complete=True,
                elements=[dict(title=name, role="AXButton", **fields)])


@pytest.fixture
def agent(monkeypatch):
    monkeypatch.setattr(conditions, "POLL", 0.001)
    s = Mock(stopping=False, frames_held=None, capabilities={"ax.query"})
    s.guard_tripped.return_value = False
    s.live_turn.side_effect = lambda: nullcontext(True)
    s.ax_snapshot = AsyncMock(return_value=snapshot())
    s.live_act = AsyncMock(return_value=["press enter (ok)"])
    return LiveAgent(s, Mock(), Mock(elements=None), None)


@pytest.mark.parametrize("line", ['wait_for "Continue"', 'wait_window "Finder"', 'wait_text "CONTINUE"',
                                  'wait_gone "Uploading"'])
def test_wait_then_act(agent, line):
    result = asyncio.run(agent.tool_act([line, "press enter"]))
    assert result["ok"]
    agent.s.live_act.assert_awaited_once_with(["press enter"])


def test_explicit_enabled(agent):
    agent.s.ax_snapshot.side_effect = [None, snapshot(), snapshot(enabled=False), snapshot(enabled=True)]
    assert asyncio.run(agent.tool_act(['wait_enabled "Continue"']))["ok"]
    assert agent.s.ax_snapshot.await_count == 4


def test_change_captures_before_dispatch(agent):
    agent.s.ax_snapshot.side_effect = [snapshot(value="0"), snapshot(value="1")]
    assert asyncio.run(agent.tool_act(["press enter", 'wait_change "Continue"']))["ok"]
    assert agent.s.ax_snapshot.await_count == 2


@pytest.mark.parametrize("reply", [None, dict(snapshot(), complete=False), dict(snapshot(), elements=[]),
                                   dict(snapshot(), windows=[]), snapshot("Uploading")])
def test_failed_check_stops_remaining_actions(agent, reply):
    agent.s.ax_snapshot.return_value = reply
    result = asyncio.run(agent.tool_act(["press enter", 'wait_gone "Uploading" 12', "press enter"]))
    assert not result["ok"] and len(result["done"]) == 1
    assert agent.s.live_act.await_count == 1


def test_preflight(agent):
    assert not asyncio.run(agent.tool_act(["press enter", 'wait_for "Next" 10001']))["ok"]
    agent.s.live_act.assert_not_called()


def test_capture_hold_during_query(agent):
    async def hold():
        agent.s.frames_held = ("paused", 0)
        return snapshot()
    agent.s.ax_snapshot.side_effect = hold
    assert not asyncio.run(agent.tool_act(['wait_for "Continue"', "press enter"]))["ok"]
    agent.s.live_act.assert_not_called()


def test_cancel(agent):
    async def run():
        task = asyncio.create_task(agent.tool_act(['wait_for "Done"', "press enter"]))
        await asyncio.sleep(0)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
    asyncio.run(run())
    agent.s.live_act.assert_not_called()


def test_motion_during_query_wakes_fresh_ax_not_authority(agent, monkeypatch):
    from freefall.capture.ring import FrameRing
    from freefall.types import Frame

    monkeypatch.setattr(conditions, "POLL", 10)
    s = agent.s
    s.ring = FrameRing()

    async def query():
        if s.ax_snapshot.await_count == 1:
            s.ring.push(Frame(b"x", 20, 20, 1))
            return snapshot(enabled=False)
        return snapshot(enabled=True)

    s.ax_snapshot.side_effect = query
    asyncio.run(conditions.Condition("enabled", "continue", 1).verify(agent.resolver, s))
    assert s.ax_snapshot.await_count == 2


def test_unchanged_frame_does_not_trigger_query(agent, monkeypatch):
    from freefall.capture.ring import FrameRing
    from freefall.types import Frame

    monkeypatch.setattr(conditions, "POLL", 10)
    s = agent.s
    s.ring = FrameRing()

    async def query():
        s.ring.push(Frame(b"x", 20, 20, 1, changed=False))
        return snapshot(enabled=False)

    s.ax_snapshot.side_effect = query
    with pytest.raises(conditions.Unverified, match="timed out"):
        asyncio.run(conditions.Condition("enabled", "continue", .03).verify(agent.resolver, s))
    assert s.ax_snapshot.await_count == 1
    assert not s.ring._waiters
