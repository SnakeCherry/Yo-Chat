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
            await ws.send(json.dumps({"type": "response.output_audio.delta", "delta": audio["audio"]}))

        backend = make_backend("local-voice", None)
        assert backend.url() == "ws://127.0.0.1:18766/v1/realtime"
        assert backend.max_fps == 0
        async with serve(server, "127.0.0.1", 0) as listener:
            port = listener.sockets[0].getsockname()[1]
            monkeypatch.setattr(backend, "url", lambda: f"ws://127.0.0.1:{port}")
            try:
                await backend.connect("private", [object()])
                assert not await backend.send_frame(None)
                await backend.send_audio(pcm, 24000)
                event = await anext(backend.events())
                assert event.kind == "audio_out" and event.audio == pcm
                agent = LiveAgent(None, backend, None, None)
                await agent._on_event(LiveEvent("tool_call", name="act"))
                assert not agent.tasks
            finally:
                await backend.close()
        auth, session, kind = received
        assert auth is None and kind == "input_audio_buffer.append"
        assert not session["tools"] and "private" not in session["instructions"]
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
    assert not outcome.facts("drive")
    preview = action_prompt("Open Notes", outcome.facts("dry-run"))
    assert "would open Notes" in preview
    outcome.record("Opened Notes")
    prompt = action_prompt("Open Notes", outcome.facts("drive"))
    assert "Opened Notes" in prompt and "Repeat exactly" not in prompt
    outcome.failure("timeout")
    failure = action_prompt("Open Notes", outcome.facts("drive"))
    assert "too long" in failure and "Opened Notes" not in failure
