"""Local microphone verification through the screen resolver and client acknowledgements."""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall import assistant
from freefall.assistant import metrics
from freefall.server import session
from test_assistant import router as router
from test_instant import ack, client, send, until


@pytest.mark.parametrize("phrase,queries,reply", [
    ("Click the gear icon.", 1, "The Mac acknowledged the click."),
    ("Wait until Settings is enabled then click Settings.", 2, "The Mac acknowledged the click."),
    ("Wait until Settings is enabled.", 1, "I verified the requested screen condition."),
    ("Find the gear icon.", 1, "I found the control and requested a highlight."),
    ("ambiguous", 1, None),
    ("refused", 1, None),
])
def test_local_voice_screen(router, monkeypatch, phrase, queries, reply):
    monkeypatch.setattr(assistant, "current", lambda *_: router)
    router.route = AsyncMock(side_effect=AssertionError("unexpected planner"))
    router.settings["timings"] = True
    heard = phrase if reply else "Click the gear icon."
    stt = SimpleNamespace(transcribe=AsyncMock(return_value=heard))
    monkeypatch.setattr(session, "make_stt", lambda *_: stt)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.add("ax.query")
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                task = asyncio.create_task(s.local_voice_command(agent, heard, b"\x40\x01" * 12000))
                button = dict(role="AXButton", title="Settings", x=50, y=30, w=20, h=20, enabled=True)
                buttons = [button, dict(button, x=85)] if phrase == "ambiguous" else [button]
                for _ in range(queries):
                    query = await until(ws, "ax.query")
                    await send(ws, "ax.result", query_id=query["query_id"], app="PrivateApp",
                               windows=[[0, 0, 128, 96]], complete=True, frame=[128, 96], elements=buttons)
                if phrase == "refused" or reply == "The Mac acknowledged the click.":
                    cmd = (await until(ws, "computer.commands"))["cmds"][0]
                    assert cmd["line"] == "click 60 40"
                    assert not task.done()
                    await ack(ws, cmd, ok=phrase != "refused", error="stale_target" if phrase == "refused" else None)
                result = await task
                await s.job
                if reply:
                    assert result == reply
                else:
                    assert isinstance(result, dict) and result["outcome"] == "failed", result
                router.route.assert_not_awaited()
                stt.transcribe.assert_awaited_once()
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 10))
    path = assistant.ROOT / "logs/timings.jsonl"
    assert all(secret not in path.read_text() for secret in ("Settings", "PrivateApp", "gear icon"))
    if reply == "The Mac acknowledged the click.":
        assert "local-voice acknowledged 1/1" in metrics.report(path)
