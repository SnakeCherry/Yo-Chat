import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest
from freefall.assistant import openwhispr as ow
from freefall.server import session
from freefall.live.local_voice import LocalVoice


@pytest.mark.parametrize("running", [True, False])
def test_openwhispr_owns_insertion(monkeypatch, running):
    async def run():
        state = [ow.START if running else None]
        presses = []

        def menu(pid=None):
            return (42, state[0], state[0]) if state[0] else None

        def press(title):
            presses.append(title)
            state[0] = ow.STOP if title == ow.START else ow.START

        async def launch(*args):
            assert args == ("/usr/bin/open", "-g", "/Applications/OpenWhispr.app")
            state[0] = ow.START
            return SimpleNamespace(wait=AsyncMock(return_value=0))

        monkeypatch.setattr(ow, "menu_item", menu)
        monkeypatch.setattr(ow, "press", press)
        monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)
        recognizer = SimpleNamespace(transcribe=AsyncMock(side_effect=["Close Firefox.", "Stop transcribing."]))
        monkeypatch.setattr(session, "make_stt", lambda *_: recognizer)
        s = SimpleNamespace(cfg=SimpleNamespace(stt="whisper-local"), assistant_notice=AsyncMock(),
                            emit=AsyncMock(), insert_answer=AsyncMock())
        q = asyncio.Queue()
        for _ in range(2):
            q.put_nowait(b"\x40\x01" * 12000)
        await session.Session.dictate_openwhispr(s, "/Applications/OpenWhispr.app", q, lambda: True)
        assert presses == [ow.START, ow.STOP]
        assert recognizer.transcribe.await_count == 2
        s.insert_answer.assert_not_awaited()
        assert "is listening" in s.assistant_notice.await_args_list[0].args[0]

    asyncio.run(asyncio.wait_for(run(), 3))


def test_never_toggle_an_existing_recording(monkeypatch):
    monkeypatch.setattr(ow, "menu_item", lambda pid=None: (42, ow.STOP, 1))
    press = Mock()
    monkeypatch.setattr(ow, "press", press)

    async def run():
        recorder = ow.Recorder()
        with pytest.raises(ow.Unavailable, match="already listening"):
            await recorder.start("unused", lambda: True)
        await recorder.stop()
        press.assert_not_called()

    asyncio.run(run())


def test_voice_shutdown_waits_for_cleanup():
    async def run():
        backend = LocalVoice()
        closed = asyncio.Event()

        async def dictate(agent, recording):
            try:
                await recording.get()
            finally:
                await asyncio.sleep(0)
                closed.set()

        agent = SimpleNamespace(tasks=set())
        backend.start_dictation(SimpleNamespace(dictate_continuously=dictate), agent)
        await asyncio.sleep(0)
        await backend.close()
        assert closed.is_set() and not agent.tasks

    asyncio.run(run())


def test_installed_app_gets_live_dictation_and_manual_stop(monkeypatch):
    async def run():
        path = "/Applications/OpenWhispr.app"
        monkeypatch.setattr(ow, "application", lambda: path)
        start = AsyncMock()
        monkeypatch.setattr(ow.Recorder, "start", start)
        monkeypatch.setattr(ow, "wait_item", AsyncMock(return_value=(42, ow.START, 1)))
        monkeypatch.setattr(session, "make_stt", lambda *_: SimpleNamespace(transcribe=AsyncMock()))
        press = Mock()
        monkeypatch.setattr(ow, "press", press)
        agent = SimpleNamespace(closed=False)
        s = SimpleNamespace(state={}, cfg=SimpleNamespace(stt="whisper-local"), live=agent, mode="drive",
                            owner=True, local=False, target_app=None, private_capture=False, consent=True,
                            stopping=False, frames_held=False, guard_tripped=lambda: False,
                            turn_busy=lambda: False, pending_prompt=lambda: None,
                            emit=AsyncMock(), assistant_notice=AsyncMock(), insert_answer=AsyncMock())
        s.dictate_openwhispr = session.Session.dictate_openwhispr.__get__(s)
        await session.Session.dictate_continuously(s, agent, asyncio.Queue())
        start.assert_awaited_once()
        assert start.await_args.args[0] == path
        press.assert_not_called()
        s.insert_answer.assert_not_awaited()

    asyncio.run(asyncio.wait_for(run(), 3))
