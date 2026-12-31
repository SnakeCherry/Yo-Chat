import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from freefall.assistant import download, ocr, voice_result


def test_file_completion_needs_original_identity_and_size(tmp_path):
    media = tmp_path / "example.mp4"
    media.write_bytes(b"test")
    before = media.stat()
    finished = tmp_path / "done.mp4"
    assert not download.verified_file(before, finished)
    finished.write_bytes(b"test")
    assert not download.verified_file(before, finished)
    finished.unlink()
    finished.hardlink_to(media)
    assert download.verified_file(before, finished)
    finished.write_bytes(b"t")
    assert not download.verified_file(before, finished)


@pytest.mark.parametrize("window,url,ready,verified", [
    ("a", "destination", True, True), ("b", "destination", True, False),
    ("a", "redirect", True, False), ("a", "start", True, False), ("a", "destination", False, False),
])
def test_click_is_never_replayed(monkeypatch, window, url, ready, verified):
    pin = ("a", "start", "destination", "Title")
    rect = (0, 0, 100, 100)

    async def links(session, phrase, pins):
        pins[rect] = pin
        return [rect]

    async def run():
        feedback = voice_result.VoiceResult()
        voice_result.current.set(feedback)
        session = SimpleNamespace(stopping=False, guard_tripped=lambda: False,
                                  ax_snapshot=AsyncMock(return_value=dict(window_token=window,
                                      page_token=url, page_ready=ready)))
        click = AsyncMock()
        monkeypatch.setattr(ocr, "click", click)
        monkeypatch.setattr(ocr, "browser_links", links)
        monkeypatch.setattr(ocr, "inside_link", lambda *_: True)
        monkeypatch.setattr(ocr.asyncio, "sleep", AsyncMock())
        assert await ocr.click_once(session, "Title", dict(x=1, y=1), pin)
        assert bool(feedback.report) is verified
        click.assert_awaited_once()

    asyncio.run(run())


def test_shortcut_readback_cannot_be_reused():
    cmd = SimpleNamespace(verb="press", args={"keys": ["cmd", "c"]})
    assert voice_result.change_report(cmd, {"change": "clipboard_changed"})
    for evidence in ("", "field_changed", "tab_changed", "progress"):
        assert not voice_result.change_report(cmd, {"change": evidence})


@pytest.mark.parametrize("interrupt", [True, False])
def test_late_proof_is_emitted_once_for_current_turn_only(interrupt):
    from freefall.live.local_voice import LocalVoice

    async def run():
        backend = LocalVoice()
        backend._send = AsyncMock()
        feedback = voice_result.VoiceResult()
        task = asyncio.get_running_loop().create_future()
        agent = SimpleNamespace(closed=False)
        session = SimpleNamespace(live=agent, mode="drive", local_voice_command=AsyncMock(return_value=(feedback, task)))
        await backend.reply(session, agent, "Play video")
        waiter = backend._late
        await asyncio.sleep(0)
        if interrupt:
            backend.invalidate_turn()
        feedback.report = "YouTube playback is advancing."
        task.set_result(True)
        await asyncio.gather(waiter, return_exceptions=True)
        assert backend._send.await_count == int(not interrupt)
        assert not task.cancelled()

    asyncio.run(run())


@pytest.mark.parametrize("values,expected", [([1, 1, 1], False), ([1, 2], True), ([3, None, 4], False)])
def test_mpv_progress_only_from_advancing_samples(monkeypatch, values, expected):
    from freefall.assistant import music
    import json
    from unittest.mock import Mock

    async def run():
        channel = object()
        session = SimpleNamespace(music_channel=channel, music_progress=asyncio.Event())
        reader = asyncio.StreamReader()
        for value in values:
            reader.feed_data(json.dumps(dict(event="property-change", name="time-pos", data=value)).encode() + b"\n")
        reader.feed_eof()
        writer = Mock(drain=AsyncMock())
        monkeypatch.setattr(asyncio, "open_connection", AsyncMock(return_value=(reader, writer)))
        await music.player_events(session, channel, [])
        assert session.music_progress.is_set() is expected

    asyncio.run(run())
