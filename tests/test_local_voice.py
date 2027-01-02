import asyncio
import json

from websockets.asyncio.server import serve

from freefall.live import make_backend
from freefall.live.agent import LiveAgent
from freefall.live.base import LiveEvent
from freefall.live.local_voice import DirectConnection


def test_local_voice(monkeypatch):
    async def run():
        received = []
        pcm = b"\x01\x00" * 480

        async def server(ws):
            received.append(ws.request.headers.get("Authorization"))
            received.append(json.loads(await ws.recv())["session"])
            await ws.send('{"type":"session.updated"}')
            audio = json.loads(await ws.recv())
            received.append(audio["type"])
            await ws.recv()
            await ws.send(json.dumps({"type": "response.output_audio_transcript.delta", "delta": "Hello"}))
            await ws.send(json.dumps({"type": "response.output_audio.delta", "delta": audio["audio"]}))
            await ws.send(json.dumps({"type": "response.done"}))

        backend = make_backend("local-voice", None, voice="Serena")
        assert backend.url() == "ws://127.0.0.1:18766/v1/realtime"
        assert backend.max_fps == 0
        async with serve(server, "127.0.0.1", 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            monkeypatch.setattr(backend, "url", lambda: f"ws://127.0.0.1:{port}")
            try:
                await backend.connect("private", [object()])
                assert not await backend.send_frame(None)
                await backend.send_audio(pcm, 24000)
                await backend.respond("hello", None)
                events = backend.events()
                assert (await anext(events)).text == "Hello"
                event = await anext(events)
                assert event.kind == "audio_out" and event.audio == pcm
                agent = LiveAgent(None, backend, None, None)
                await agent._on_event(LiveEvent("tool_call", name="act"))
                assert not agent.tasks
            finally:
                await backend.close()
        auth, session, kind = received
        assert auth is None and kind == "input_audio_buffer.append"
        assert not session["tools"] and "private" not in session["instructions"]
        assert session["audio"]["output"]["voice"] == "Serena"
        assert session["audio"]["input"]["turn_detection"]["create_response"] is False
        for side in ("input", "output"):
            assert session["audio"][side]["format"]["rate"] == 24000

    asyncio.run(run())


def test_refuses_redirect():
    error = ValueError("redirect")
    assert DirectConnection("ws://127.0.0.1").process_redirect(error) is error


def test_action_reply_distinguishes_success_preview_failure_and_silence():
    from freefall.assistant.voice_result import VoiceResult
    from freefall.live.local_voice import action_prompt

    outcome = VoiceResult()
    outcome.kind, outcome.target = "open", "Notes"
    assert "couldn't verify" in outcome.facts("drive")
    preview = action_prompt("Open Notes", outcome.facts("dry-run"))
    assert "would open Notes" in preview
    outcome.record("Opened Notes")
    prompt = action_prompt("Open Notes", outcome.facts("drive"))
    assert "Opened Notes" not in prompt and "Repeat exactly" in prompt
    assert "Opened Notes" not in action_prompt("Open Notes", {"result": "Opened Notes"})
    outcome.failure("timeout")
    failure = action_prompt("Open Notes", outcome.facts("drive"))
    assert "too long" in failure and "Opened Notes" not in failure


def test_confirmation_audio_must_match_the_actual_result(monkeypatch):
    from freefall.live.base import LiveEvent
    from freefall.live.local_voice import LocalVoice
    from freefall.live.openai import OpenAIRealtimeBackend

    async def check(words, extra=b"", end="turn_complete"):
        async def events(self):
            yield LiveEvent("transcript_out", text=words)
            yield LiveEvent("audio_out", audio=b"audio")
            yield LiveEvent("audio_out", audio=extra)
            yield LiveEvent(end)

        monkeypatch.setattr(OpenAIRealtimeBackend, "events", events)
        backend = LocalVoice()
        backend._required_line = "That didn't run."
        backend._responses.append((backend.turn, backend._required_line))
        result = [event async for event in backend.events()]
        if end == "turn_complete":
            assert result[0].text == "That didn't run."
        return [event.audio for event in result if event.kind == "audio_out"]

    assert asyncio.run(check("I closed Firefox.")) == []
    assert asyncio.run(check("That didn't run.", b"x" * (48000 * 12))) == []
    assert asyncio.run(check("That didn't run.", end="interrupted")) == []
    assert asyncio.run(check("That didn't run.")) == [b"audio"]


def test_missed_open_is_not_sent_to_chat():
    from types import SimpleNamespace
    from unittest.mock import AsyncMock
    from freefall.live.local_voice import LocalVoice

    backend = LocalVoice()
    backend._send = AsyncMock()
    agent = SimpleNamespace(closed=False)
    session = SimpleNamespace(local_voice_command=AsyncMock(return_value=None), live=agent)
    asyncio.run(backend.reply(session, agent, "Open YouTube."))
    assert "couldn't verify" in backend._required_line
    assert backend._send.await_args.args[0]["response"]["conversation"] == "none"



def test_unverified_action_and_unknown_target_get_exact_replies():
    from freefall.assistant.voice_result import VoiceResult

    outcome = VoiceResult()
    outcome.record("Requested · Safari")
    assert "couldn't confirm" in outcome.facts("drive")
    outcome.record("Unknown destination. Try its full name.")
    assert "couldn't identify" in outcome.facts("drive")


def test_action_evidence_is_bound_to_operation_and_mode():
    from freefall.assistant.voice_result import control_report
    from freefall.instant import Intent

    for kind, op, via, expected in [
        ("open", "activate", "app-open", "active"),
        ("named_window", "close", "ax-window", "closed"),
        ("youtube", "play", "youtube-progress", "advancing"),
        ("player", "seek", "youtube-seek", "position"),
        ("player", "pause", "youtube-player", "paused"),
        ("browser_find", "find", "ax-find", "find bar"),
        ("press", "volume", "core-audio", "35 percent"),
    ]:
        intent = Intent(kind, operation=op, keys=("volumeup",))
        observed = {"verified": "true", "via": via, "volume_percent": "35"}
        assert expected in control_report(intent, observed, "drive")
        assert not control_report(intent, observed, "dry-run")
        assert not control_report(intent, dict(observed, via="other"), "drive")
        assert not control_report(intent, dict(observed, verified="false"), "drive")
        assert not control_report(Intent("sequence"), observed, "drive")


def test_captions_never_prove_completion_or_override_failures():
    from freefall.assistant.voice_result import VoiceResult

    for kind in ("screen", "type", "press", "sequence", "browser", "edit", "song", "unknown"):
        feedback = VoiceResult()
        feedback.kind = kind
        feedback.record("Done")
        assert not feedback.changed.is_set()
        assert "couldn't verify" in feedback.facts("drive")
        feedback.report = "Verified."
        assert feedback.facts("guide")["outcome"] == "guidance only"
        feedback.failure("denied")
        assert feedback.facts("drive")["outcome"] == "failed"


def test_chat_and_stale_audio(monkeypatch):
    from freefall.live.local_voice import LocalVoice
    from freefall.live.openai import OpenAIRealtimeBackend
    from freefall.live.voice_guard import missed_command

    for request in ["Actually close it", "Explain gravity and open YouTube", "Abre Safari", "打开浏览器"]:
        assert missed_command(request)
    assert not missed_command("How does gravity work?")

    async def events(self):
        for line in ["The window closed.", "I've opened YouTube.", "Mass attracts mass."]:
            yield LiveEvent("transcript_out", text=line)
            yield LiveEvent("audio_out", audio=line.encode())
            yield LiveEvent("turn_complete")

    async def run():
        backend = LocalVoice()
        backend.turn = 3
        backend._responses.extend([(1, "The window closed."), (3, None), (3, None)])
        monkeypatch.setattr(OpenAIRealtimeBackend, "events", events)
        return [event.audio async for event in backend.events() if event.kind == "audio_out"]

    assert asyncio.run(run()) == [b"Mass attracts mass."]


def test_chat_starts_before_turn_end_without_replaying_audio(monkeypatch):
    from freefall.live.local_voice import LocalVoice
    from freefall.live.openai import OpenAIRealtimeBackend

    async def run():
        resume = asyncio.Event()

        async def events(self):
            yield LiveEvent("transcript_out", text="Mass attracts mass.")
            yield LiveEvent("audio_out", audio=b"first")
            await resume.wait()
            yield LiveEvent("transcript_out", text=" This is gravity.")
            yield LiveEvent("audio_out", audio=b"second")
            yield LiveEvent("turn_complete")

        monkeypatch.setattr(OpenAIRealtimeBackend, "events", events)
        backend = LocalVoice()
        backend._responses.append((backend.turn, None))
        stream = backend.events()
        assert (await anext(stream)).text == "Mass attracts mass."
        assert (await asyncio.wait_for(anext(stream), 1)).audio == b"first"
        resume.set()
        assert [ev.audio async for ev in stream if ev.kind == "audio_out"] == [b"second"]

    asyncio.run(run())
