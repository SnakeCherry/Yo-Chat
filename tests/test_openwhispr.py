import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from test_assistant import router as router
from test_instant import client, send, until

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
        recorder = ow.Recorder()
        await recorder.start("/Applications/OpenWhispr.app", lambda: True)
        assert presses == [ow.START] and recorder.pid == 42

    asyncio.run(asyncio.wait_for(run(), 3))


def test_never_toggle_an_existing_recording(monkeypatch):
    monkeypatch.setattr(ow, "menu_item", lambda pid=None: (42, ow.STOP, 1))
    press = Mock()
    monkeypatch.setattr(ow, "press", press)

    async def run():
        recorder = ow.Recorder()
        await recorder.start("unused", lambda: True)
        assert recorder.pid == 42
        press.assert_not_called()

    asyncio.run(run())


def test_voice_shutdown_waits_for_cleanup():
    async def run():
        backend = LocalVoice()
        closed = asyncio.Event()

        async def dictate(agent):
            try:
                await asyncio.Event().wait()
            finally:
                await asyncio.sleep(0)
                closed.set()

        agent = SimpleNamespace(tasks=set())
        backend.start_dictation(SimpleNamespace(dictate_openwhispr=dictate), agent)
        await asyncio.sleep(0)
        await backend.close()
        assert closed.is_set() and not agent.tasks

    asyncio.run(run())


def test_function_key_handoff(router, monkeypatch):
    monkeypatch.setattr(session.assistant, "current", lambda *_: router)
    recognizer = SimpleNamespace(transcribe=AsyncMock(return_value="Transcribe this."))
    monkeypatch.setattr(session, "make_stt", lambda *_: recognizer)
    monkeypatch.setattr(ow, "application", lambda: "/Applications/OpenWhispr.app")
    state = [ow.START]
    monkeypatch.setattr(ow, "menu_item", lambda pid=None: (42, state[0], state[0]))
    press = Mock(side_effect=lambda _: state.__setitem__(0, ow.STOP))
    monkeypatch.setattr(ow, "press", press)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            backend = LocalVoice()
            backend._send = AsyncMock()
            agent = SimpleNamespace(backend=backend, closed=False, tasks=set())
            s.live = agent
            try:
                pcm = b"\x40\x01" * 12000
                backend._utterance = pcm
                await backend.reply(s, agent, "Transcribe this.")
                pause = await until(ws, "assistant.dictation", action="pause")
                press.assert_not_called()
                await send(ws, "assistant.dictation.paused", id=pause["id"])
                await until(ws, "live.transcript", role="agent")
                press.assert_called_once_with(ow.START)
                await backend.send_audio(pcm, 24000)
                backend._send.assert_not_awaited()
                recognizer.transcribe.assert_awaited_once()
                state[0] = ow.START  # User stopped recording via OpenWhispr's shortcut.
                await until(ws, "assistant.dictation", action="resume", id=pause["id"])
                await asyncio.sleep(0)
                await backend.send_audio(pcm, 24000)
                backend._send.assert_awaited_once()
                press.assert_called_once()
            finally:
                s.live = None
                await backend.close()

    asyncio.run(asyncio.wait_for(run(), 6))
