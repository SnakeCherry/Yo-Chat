"""Mock service ownership and opt-in local installation checks."""

import asyncio
import os
import time
from unittest.mock import Mock

import pytest

from freefall.assistant import services as svc, spark_environment
from freefall.audio.stt import LocalWhisper


def test_launch_only_what_is_missing(monkeypatch, tmp_path):
    monkeypatch.setattr(svc, "ROOT", tmp_path)
    available = {svc.SPARK_PORT}
    monkeypatch.setattr(svc, "listening", available.__contains__)
    spawn = Mock(side_effect=lambda *a, **kw: Mock(poll=Mock(return_value=None)))
    monkeypatch.setattr(svc.subprocess, "Popen", spawn)
    warm = Mock()
    monkeypatch.setattr(svc, "start_warmup", warm)
    manager = svc.Supervisor()
    manager.tick()
    manager.tick()
    assert spawn.call_count == 1
    assert "/v1/audio/transcriptions" in spawn.call_args.args[0]
    whisper = manager.children[svc.SPEECH_PORT]
    available.clear()
    manager.tick()
    ssh = manager.children[svc.SPARK_PORT]
    assert spawn.call_count == 2
    command = spawn.call_args.args[0]
    assert command[-1] == "spark" and "BatchMode=yes" in command
    assert "127.0.0.1:8002:127.0.0.1:8002" in command
    ssh.poll.return_value = 1
    manager.tick()
    assert spawn.call_count == 2
    manager.retry.clear()
    manager.tick()
    assert spawn.call_count == 3
    replacement = manager.children[svc.SPARK_PORT]
    manager.close()
    ssh.terminate.assert_not_called()
    warm.assert_called_once_with(whisper)
    replacement.terminate.assert_called_once()
    whisper.terminate.assert_called_once()


def test_speech_config():
    args = svc.commands()[svc.SPEECH_PORT]
    assert args[args.index("--max-context") + 1] == "0"
    assert "--no-context" not in args
    assert spark_environment()["FREEFALL_WHISPER_LOCAL_BASE_URL"] == "http://127.0.0.1:18178/v1"


@pytest.mark.skipif(os.environ.get("FREEFALL_CHECK_SERVICES") != "1", reason="Requires local assistant setup")
def test_installed_whisper():
    if svc.listening(svc.SPEECH_PORT):
        pytest.skip("Whisper port already in use")
    proc = svc.launch()
    try:
        for _ in range(100):
            if svc.listening(svc.SPEECH_PORT):
                break
            time.sleep(0.1)
        assert svc.listening(svc.SPEECH_PORT)
        # The real client sends only generated silence. No microphone or screenshots.
        text = asyncio.run(LocalWhisper("", svc.SPEECH_URL, "en").transcribe(bytes(32000), 16000))
        assert isinstance(text, str)
    finally:
        proc.stdin.close()
        proc.wait(timeout=10)
    assert not svc.listening(svc.SPEECH_PORT)


def test_cold_start_connection_retry(monkeypatch):
    import httpx

    attempts = []

    def handler(request):
        assert str(request.url) == svc.SPEECH_URL + "/audio/transcriptions"
        attempts.append(request)
        if len(attempts) == 1:
            raise httpx.ConnectError("warming")
        return httpx.Response(200, json={"text": "open Gmail"})

    local = LocalWhisper("", svc.SPEECH_URL)
    monkeypatch.setattr(local, "_client", lambda: httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    assert asyncio.run(local.transcribe(bytes(32000), 16000)) == "open Gmail"
    assert len(attempts) == 2


def test_warmup_uses_only_synthetic_silence(monkeypatch):
    from unittest.mock import AsyncMock

    transcribe = AsyncMock(return_value="ignore this")
    monkeypatch.setattr(LocalWhisper, "transcribe", transcribe)
    svc.warm_speech(Mock(poll=Mock(return_value=None)))
    transcribe.assert_awaited_once_with(bytes(32000), 16000)


def test_local_only_startup(tmp_path, monkeypatch):
    from freefall.assistant import health

    (tmp_path / "spark-disabled").touch()
    monkeypatch.setattr(svc, "ROOT", tmp_path)
    monkeypatch.setattr(health, "ROOT", tmp_path)
    assert set(svc.Supervisor().commands) == {svc.SPEECH_PORT}
    monitor = health.Health(Mock())
    assert monitor.state["ssh"] == "disabled"
    assert not asyncio.run(monitor.wait("spark", 1))


def test_hung_spark_does_not_delay_local_refresh(monkeypatch, tmp_path):
    from freefall.assistant import health

    monkeypatch.setattr(health, "ROOT", tmp_path)
    monkeypatch.setattr(health, "listeners", lambda: {})
    monitor = health.Health(Mock())
    counts = {"speech": 0, "local": 0, "spark": 0}

    async def probe(session, key, port, entry):
        counts[key] += 1
        if key == "spark":
            await asyncio.Event().wait()
        monitor.state[key] = "ready"
        monitor.updated[key] = time.monotonic()

    async def go():
        monitor.probe = probe
        task = asyncio.create_task(monitor.watch(Mock(platform="macos")))
        try:
            for _ in range(90):
                if min(counts["speech"], counts["local"]) >= 2:
                    break
                await asyncio.sleep(0.05)
            assert counts == {"speech": 2, "local": 2, "spark": 1}
        finally:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    asyncio.run(go())


def test_upstream_whisper_health_uses_inference_route(monkeypatch):
    from freefall.assistant import health

    monkeypatch.setattr(health, "owns", lambda *args: True)
    client = Mock()
    client.get.return_value.json.return_value = {"status": "ok"}
    client.options.return_value.is_success = True
    factory = Mock()
    factory.return_value.__enter__ = Mock(return_value=client)
    factory.return_value.__exit__ = Mock(return_value=False)
    monkeypatch.setattr(health.httpx, "Client", factory)
    assert health.check(svc.SPEECH_PORT, None, "", None) == "ready"
    client.options.assert_called_once_with(svc.SPEECH_URL + "/audio/transcriptions")
    client.options.return_value.is_success = False
    assert health.check(svc.SPEECH_PORT, None, "", None) == "wrong route"
