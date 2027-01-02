"""Checkout-local assistant. No real model, audio, desktop or network."""

import asyncio
import json
import shutil
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from freefall import assistant, instant
from freefall.providers.openai_compatible import OpenAICompatibleProvider
from test_brain import make
from test_instant import client, send, ack, until


@pytest.fixture
def router(monkeypatch, tmp_path):
    shutil.copytree(assistant.ROOT.parent / "scripts/assistant-defaults", tmp_path / "config")
    for d in ("runtime", "logs"):
        (tmp_path / d).mkdir()
    monkeypatch.setattr(assistant, "ROOT", tmp_path)
    monkeypatch.setattr(assistant, "_version", None)
    monkeypatch.setattr(assistant, "_cache", None)
    monkeypatch.setattr(assistant, "config_error", False)
    return assistant.load(tmp_path)


@pytest.mark.parametrize(
    "text,target",
    [
        ("Chat, open ChatGPT", "ChatGPT"),
        ("Yo chat, open GPT.", "ChatGPT"),
        ("Chat, open Blackboard", "https://blackboard.durham.ac.uk/"),
        ("Yo Chat, open Reels.", "https://www.instagram.com/reels/"),
        ("open TikTok", "https://www.tiktok.com/"),
        ("Open Tik Tok!", "https://www.tiktok.com/"),
        ("Chat, open tick tock", "https://www.tiktok.com/"),
        ("Chat, open Gmail", "https://mail.google.com/mail/u/0/"),
        ("Chat, open G mail", "https://mail.google.com/mail/u/0/"),
        ("Open Safari", "Safari"),
        ("Pull up Downloads", "Downloads"),
        ("Bring up Documents", "Documents"),
        ("Chat, open the browser", "Firefox"),
        ("Chat open Claude", "Claude"),
        ("open-clawed.", "Claude"),
        ("Yo chat, open clawed.", "Claude"),
        ("Your chair, open blackboard.", "https://blackboard.durham.ac.uk/"),
        ("Your chat, open DaVinci.", "DaVinci Resolve"),
        ("Your chat opened a venti.", "DaVinci Resolve"),
        ("Yo, Chat, open Blackboard.", "https://blackboard.durham.ac.uk/"),
        ("Chat, open Kitty", "kitty"),
        ("Chat, open the calendar", "Calendar"),
        ("Chat, open DaVinci", "DaVinci Resolve"),
        ("Chat, open Da Vinci", "DaVinci Resolve"),
        ("Open up the music folder", "~/Music"),
        ("Hey chat, open music", "~/Music"),
        ("switch to browser", "Firefox"),
        ("bring up gpt", "ChatGPT"),
    ],
)
def test_native(router, text, target):
    router.classify = AsyncMock(side_effect=AssertionError)
    intent, route, _ = asyncio.run(router.route(router.strip(text)))
    assert route == "Native" and intent == instant.Intent("open", text=target)
    assert target not in (assistant.ROOT / "logs/timings.jsonl").read_text()


def test_reload(router, caplog):
    cfg = SimpleNamespace(provider="openai-compatible:holo4-27b")
    before = assistant.current(cfg, "macos")
    path = assistant.ROOT / "config/aliases.json"
    data = json.loads(path.read_text())
    data["phrases"]["draw"] = "open Notes"
    path.write_text(json.dumps(data))
    after = assistant.current(cfg, "macos")
    assert after is not before and after.expand("draw") == "open Notes"
    path.write_text("{")
    assert assistant.current(cfg, "macos") is after and "unchanged" in caplog.text


def test_standalone_dictation(router, monkeypatch, tmp_path):
    monkeypatch.setattr(assistant, "OPENWHISPR_ENV", tmp_path / "missing")
    hint, route, _ = asyncio.run(router.route("transcribe"))
    assert route == "Native" and hint.kind == "clarify" and "type" in hint.text
    action, route, _ = asyncio.run(router.route("type hello world"))
    assert route == "Native" and action.kind == "type" and action.text == "hello world"


def test_preserve_text(router):
    assert router.strip("ChatGPT") == "ChatGPT"
    intent, _, _ = asyncio.run(router.route("Type Chat, open Safari"))
    assert intent.text == "Chat, open Safari" and intent.kind == "type"


@pytest.mark.parametrize("answer,route", [("open", "Local"), ("pass", "Spark"), ("rm", "Spark"), ("timeout", "Spark")])
def test_classifier(router, answer, route, monkeypatch):
    (assistant.ROOT / "runtime/router.pid").touch()

    async def respond(self, url, **kwargs):
        assert url == "http://127.0.0.1:18179/v1/chat/completions"
        if answer == "timeout":
            raise httpx.ReadTimeout("timeout")
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={"choices": [{"message": {"content": json.dumps({"action": answer})}}]},
        )

    monkeypatch.setattr(httpx.AsyncClient, "post", respond)
    result, actual, _ = asyncio.run(router.route("Bring up the OpenAI application"))
    assert actual == route
    assert (result.text if result else None) == ("ChatGPT" if answer == "open" else None)


def test_fallback(router, monkeypatch):
    assert asyncio.run(router.route("Bring up the OpenAI application"))[1] == "Spark"
    (assistant.ROOT / "runtime/router.pid").touch()
    monkeypatch.setattr(httpx.AsyncClient, "post", AsyncMock(side_effect=AssertionError))
    for s in ("Open Safari and research laptops", "Find the settings button on this page", "Open Safari or Firefox"):
        assert asyncio.run(router.route(s))[1] == "Spark"


def test_element(router):
    table = SimpleNamespace(truncated=False, elements={2: {"role": "AXButton", "title": "Settings"}})
    assert asyncio.run(router.route("Click the Settings button", table=table))[0].text == "2"
    table.elements[3] = table.elements[2]
    assert asyncio.run(router.route("Click the Settings button", table=table))[0] is None


def test_first_turn(router):
    provider = OpenAICompatibleProvider("holo4-27b", None, "http://127.0.0.1:8002/v1")
    router.tune(provider, "Click the settings button")
    assert provider.payload([], [], 55)["reasoning_effort"] == "none"
    assert "reasoning_effort" not in provider.payload([], [], 55)


def test_cli_direct(router):
    brain, _, backend, _ = make("", dry_run=True)

    async def go():
        text, intent, route = await assistant.cli_route(router, "Chat open GPT", brain, brain.executor)
        assert route == "Native"
        return await brain.run_shortcut(text, intent)

    result = asyncio.run(go())
    assert result.status == "done" and backend.posted == []
    assert result.timings[0].command == 'open "ChatGPT"'


def test_wire(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("dry-run") as (ws, s):
            await send(ws, "input.text.append", text="Chat, open the browser")
            await until(ws, "computer.label.updated", label="Working", detail="Native · open")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'open "Firefox"'
            await ack(ws, c)
            await until(ws, "computer.label.updated", label="Listening")
            await s.job
            s.stop = AsyncMock()
            await s.start("Chat, stop", user=True)
            s.stop.assert_awaited_once()

    asyncio.run(asyncio.wait_for(go(), 3))


def test_cli_firefox_dispatch(router, monkeypatch):
    brain, _, backend, _ = make("", dry_run=False)
    brain.executor.live = True
    launch = AsyncMock(return_value=SimpleNamespace(wait=AsyncMock(return_value=0)))
    monkeypatch.setattr(asyncio, "create_subprocess_exec", launch)

    async def go():
        text, intent, route = await assistant.cli_route(router, "Chat, open Gmail", brain, brain.executor)
        assert route == "Native"
        return await brain.run_shortcut(text, intent)

    result = asyncio.run(go())
    assert result.status == "done" and backend.posted == []
    launch.assert_awaited_once_with(
        "/usr/bin/open",
        "-b",
        "org.mozilla.firefox",
        "https://mail.google.com/mail/u/0/",
        stderr=asyncio.subprocess.DEVNULL,
    )
    assert brain.executor.direct_open is None


def test_profile(tmp_path, monkeypatch):
    from freefall.config import load_config

    root = tmp_path / "local"
    monkeypatch.setattr(assistant, "ROOT", root)
    (tmp_path / ".env").write_text(
        "OPENAI_COMPATIBLE_API_KEY=fixture\nOPENAI_API_KEY=do-not-use\nFREEFALL_OPENAI_COMPATIBLE_BASE_URL=https://example.org"
    )
    env = assistant.spark_environment()
    assert "OPENAI_API_KEY" not in env
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    cfg = load_config(overrides=dict(provider="openai-compatible:holo4-27b", stt="whisper-local", decider="local"))
    assert cfg.api_key("openai-compatible") == "fixture"
    assert cfg.base_url("openai-compatible") == "http://127.0.0.1:8002/v1"
    assert cfg.data_dir == str(root / "runtime/brain") and cfg.runs_dir == str(root / "logs/runs")


def test_unsafe_site_edit(router):
    file = assistant.ROOT / "config/aliases.json"
    aliases = json.loads(file.read_text())
    aliases["websites"]["gmail"] = "file:///etc/passwd"
    file.write_text(json.dumps(aliases))
    with pytest.raises(ValueError):
        assistant.load(assistant.ROOT)


def test_remove_and_uninstall_keep_user_config(tmp_path, monkeypatch):
    from freefall.assistant import manage

    model = tmp_path / "models/qwen3-4b/model.gguf"
    model.parent.mkdir(parents=True)
    model.write_bytes(b"fixture")
    config = tmp_path / "config/aliases.json"
    config.parent.mkdir()
    config.write_text("personal")
    monkeypatch.setattr(manage, "ROOT", tmp_path)
    monkeypatch.setattr(manage, "MODEL", model)
    monkeypatch.setattr(manage, "ENGINE", tmp_path / "engines/llama.cpp")
    monkeypatch.setattr(manage, "PID", tmp_path / "runtime/router.pid")
    manage.main(["models", "remove", "qwen3-4b"])
    assert not model.exists() and config.read_text() == "personal"
    manage.main(["uninstall"])
    assert config.read_text() == "personal" and (tmp_path / "disabled").exists()


def test_launch_warms_only_when_enabled(router, monkeypatch):
    from freefall.assistant import manage
    from unittest.mock import Mock

    model = assistant.ROOT / "model"
    model.touch()
    monkeypatch.setattr(manage, "ROOT", assistant.ROOT)
    monkeypatch.setattr(manage, "MODEL", model)
    monkeypatch.setattr(manage, "SERVER", model)
    monkeypatch.setattr(manage, "start", Mock())
    monkeypatch.setattr(manage.threading, "Thread", lambda **kwargs: SimpleNamespace(start=kwargs["target"]))
    manage.warm()
    manage.start.assert_called_once()
    model.unlink()
    manage.warm()
    manage.start.assert_called_once()


def test_remember_only_successful_named_app(router, monkeypatch):
    (assistant.ROOT / "runtime/router.pid").touch()
    post = AsyncMock(
        return_value=httpx.Response(
            200,
            request=httpx.Request("POST", "http://127.0.0.1/"),
            json={"choices": [{"message": {"content": '{"action":"open"}'}}]},
        )
    )
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    for phrase in ("Bring up that OpenAI app", "bring up THAT OpenAI app"):
        intent, source, _ = asyncio.run(router.route(phrase))
        assert source == "Local" and intent.text == "ChatGPT"
        router.acknowledge(phrase, intent, True)
    assert post.await_count == 1
    assert "OpenAI" not in repr(router.cache)
    assert not assistant.load(assistant.ROOT).cache


def test_voice_busy_and_stop(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("dry-run") as (ws, s):
            s.acting = True
            early = SimpleNamespace(take=AsyncMock(return_value="Your chair, open Blackboard."))
            await s.listen(b"", early)
            msg = await until(ws, "live.transcript")
            assert "Chat, stop" in msg["text"]
            assert s.job is None
            s.stop = AsyncMock()
            early.take.return_value = "Your chat, stop."
            await s.listen(b"", early)
            s.stop.assert_awaited_once()
            s.acting = False

    asyncio.run(asyncio.wait_for(go(), 4))


def test_voice_feedback(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            await s.listen(b"", SimpleNamespace(take=AsyncMock(return_value="Your chair, open Blackboard.")))
            await until(ws, "computer.label.updated", label="Working", detail="Transcribing…")
            assert "Your chair" in (await until(ws, "live.transcript"))["text"]
            await until(ws, "computer.label.updated", label="Working", detail="Opening Blackboard…")
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'open "https://blackboard.durham.ac.uk/"'
            await ack(ws, c)
            assert (await until(ws, "live.transcript"))["text"] == "Requested · Blackboard"
            await s.job

    asyncio.run(asyncio.wait_for(go(), 4))


def test_approve_alias(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            s.owner = True
            await s.start("Chat, when I say uni, I mean Blackboard.", user=True)
            offer = await until(ws, "assistant.offer")
            assert offer["action"] == "Save"
            await s.choices.choose({"id": "wrong", "choice": "Save"})
            assert "uni" not in assistant.load(assistant.ROOT).phrases
            await s.choices.choose({"id": offer["id"], "choice": "Save"})
            r = assistant.load(assistant.ROOT)
            for phrase in ("uni", "open uni", "Could you please open Blackboard?"):
                assert (await r.route(phrase))[0].text == r.websites["blackboard"]
            await s.start("open blackbord", user=True)
            assert s.choices.pending[1] == "Open" and not s.job

    asyncio.run(asyncio.wait_for(go(), 5))


def test_uncached_and_denied(router):
    intent = instant.Intent("open", text="Claude")
    router.acknowledge("Show Claude", intent, True)
    assert router.cache
    router.acknowledge("Show Claude", intent, False)
    assert not router.cache


def test_health_conflict(monkeypatch):
    from freefall.assistant import health

    monkeypatch.setattr(health, "owns", lambda *a: False)
    assert health.check(18178, ("1", "wrong"), "", None) == "conflict"
    assert health.check(18178, None, "", None) == "offline"


def test_do_next_only_after_ack(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            s.owner = True
            await s.start("open Blackboard", user=True)
            first = (await until(ws, "computer.commands"))["cmds"][0]
            await s.start("open Gmail", user=True)
            offer = await until(ws, "assistant.offer")
            await s.choices.choose({"id": offer["id"], "choice": "Do next"})
            assert s.choices.queued and not s.job.done()
            await ack(ws, first)
            second = (await until(ws, "computer.commands"))["cmds"][0]
            assert "mail.google.com" in second["line"]
            await ack(ws, second)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize(
    "words,first,action",
    [
        ("Yo Chat", True, "awake"),
        ("Your Chair, open Blackboard", True, "command"),
        ("open Gmail", False, "command"),
        ("open Gmail", True, "ignore"),
        ("you", True, "awake"),
        ("", True, "awake"),
        ("Yo", True, "awake"),
        ("I was talking about dinner tonight", True, "ignore"),
        ("I was talking about dinner", False, "ignore"),
        ("that's enough", False, "sleep"),
        ("Chat, stop", False, "stop"),
        ("Type Chat, open Safari", False, "command"),
    ],
)
def test_wake_interpretation(router, words, first, action):
    from freefall.assistant.wake import interpret

    assert interpret(router, words, first) == action


def test_wake_buffer_and_expiry():
    from freefall.assistant.wake import Window

    detector = SimpleNamespace(reset=lambda: None, hit=lambda pcm: False)
    w = Window(detector)
    for i in range(100):
        assert w.feed(bytes(1920), i * 0.04) is None
    assert len(w.pre) == 50 and not w.until
    detector.hit = lambda pcm: True
    w.feed(bytes(1920), 4)
    assert w.until == 19
    detector.hit = lambda pcm: False
    w.feed(bytes(1920), 19)
    assert not w.until and len(w.pre) == 1


def test_handsfree_wire(router, monkeypatch):
    from freefall.assistant import wake
    from freefall.server.session import HEADER
    from freefall.audio.stt import LocalWhisper

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(wake, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)
    monkeypatch.setattr(wake, "Detector", lambda phrase: SimpleNamespace(reset=lambda: None, hit=lambda pcm: any(pcm)))
    transcribe = AsyncMock(side_effect=["Yo Chat, open Blackboard.", "open Gmail.", "That's enough."])
    monkeypatch.setattr(LocalWhisper, "transcribe", transcribe)

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            await send(ws, "assistant.handsfree", enabled="yes", token="test", seconds="30")
            await until(ws, "assistant.state", state="waiting")
            assert s.handsfree.window.seconds == 30
            silence = HEADER.pack(4, 1, 1) + bytes(1920)
            speech = HEADER.pack(4, 1, 2) + b"\x00\x08" * 960
            for _ in range(10):
                s.media(silence)
            assert not s.audio and not transcribe.called
            for target in ("blackboard", "mail.google", "sleep"):
                for _ in range(6):
                    s.media(speech)
                for _ in range(15):
                    s.media(silence)
                if target == "sleep":
                    await until(ws, "assistant.state", state="waiting")
                    break
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert target in cmd["line"]
                await ack(ws, cmd)
                await s.job
            assert not s.handsfree.window.until
            await send(ws, "assistant.handsfree", enabled="no", token="test")
            await until(ws, "assistant.state", state="off")
            s.media(speech)
            assert not s.audio and not s.handsfree.window and transcribe.await_count == 3

    asyncio.run(asyncio.wait_for(go(), 6))


@pytest.mark.parametrize(
    "task",
    [
        "Find why this is broken",
        "Click Send",
        "Press Delete",
        "Click OK then close",
        "Find and compare two hotels",
        "Click it again",
    ],
)
def test_spark_preserves_reasoning(router, task):
    provider = OpenAICompatibleProvider("holo4-27b", None, "http://127.0.0.1:8002/v1")
    router.tune(provider, task)
    payload = provider.payload([], [], 100)
    assert "reasoning_effort" not in payload and payload["cache_prompt"]
    other = OpenAICompatibleProvider("another-model", None, "http://127.0.0.1:8002/v1")
    router.tune(other, task)
    assert "cache_prompt" not in other.payload([], [], 100)


def test_spark_timings_without_content(router, monkeypatch):
    from freefall.providers import openai_compatible as api

    async def fake(url, *, payload, timing, **kw):
        assert payload["reasoning_effort"] == "none" and payload["cache_prompt"]
        timing.mark_headers()
        yield {"choices": [{"delta": {"content": "private answer"}}]}
        yield {
            "timings": {"prompt_ms": 30, "predicted_ms": 12, "cache_n": 7, "prompt": "private"},
            "usage": {"prompt_tokens": 10, "completion_tokens": "private"},
        }

    monkeypatch.setattr(api, "sse_json", fake)
    provider = OpenAICompatibleProvider("holo4-27b", None, "http://127.0.0.1:8002/v1")
    router.tune(provider, "Find the settings button")

    async def run():
        return [
            t
            async for t in provider.stream([api.Message("user", "private")], images=[api.Frame(b"private", 30, 20, 0)])
        ]

    assert asyncio.run(run()) == ["private answer"]
    raw = (assistant.ROOT / "logs/timings.jsonl").read_text()
    assert "private" not in raw
    data = json.loads(raw)
    assert (data["image_pixels"], data["cached_tokens"], data["prefill_ms"], data["generation_ms"]) == (600, 7, 30, 12)
    assert data["first_text_ms"] >= 0 and "reasoning_effort" not in provider.payload([], [], 10)


def test_exact_button_only(router):
    table = SimpleNamespace(truncated=False, elements={4: {"role": "AXButton", "title": "Settings"}})
    for task in ("Click Settings", "Please click on the Settings button", "Tap Settings"):
        assert asyncio.run(router.route(task, table=table))[0] == instant.Intent("element", text="4")
    for task in ("click Settings and close", "click Set", "click Settings then quit"):
        assert asyncio.run(router.route(task, table=table))[0] is None
    table.truncated = True
    assert asyncio.run(router.route("click Settings", table=table))[0] is None


def test_page_references_use_vision(router):
    assert asyncio.run(router.route("Open the second module"))[:2] == (None, "Spark")
    assert asyncio.run(router.route("Open Blackboard"))[1] == "Native"


def test_wake_options_and_clock():
    from freefall.assistant import wake

    async def go():
        session = SimpleNamespace(emit=AsyncMock())
        h = wake.HandsFree(session)
        for seconds, phrase in (("90", "Yo Chat"), ("15", "other")):
            with pytest.raises(ValueError):
                await h.enable("token", seconds, phrase)
        h.window = wake.Window(SimpleNamespace(reset=lambda: None, hit=lambda _: False), seconds=5)
        h.token = "a"
        h.window.extend(wake.time.monotonic())
        await h.report()
        assert session.emit.await_args.kwargs["seconds"] == "5"
        h.window.until = wake.time.monotonic() - 1
        await h.report()
        assert session.emit.await_args.kwargs["state"] == "waiting"
        assert not h.window.until
        await h.disable()

    asyncio.run(go())


def test_new_keyword_prefix(router):
    from freefall.assistant.wake import interpret

    assert interpret(router, "Hey Chat, open Gmail", True) == "command"
    assert interpret(router, "Hey, Chat.", True) == "awake"


@pytest.mark.parametrize("phrase", ["close-cord!", "Close-clude!", "close Claude", "close clawed."])
def test_claude_window(router, phrase):
    intent, route, _ = asyncio.run(router.route(phrase))
    assert route == "Native" and intent.kind == "close_claude"
    assert instant.plan(intent, 100, 100, None) == ["press cmd+w"]


@pytest.mark.parametrize("first_ok", [True, False])
def test_music_pair(router, monkeypatch, first_ok):
    path = assistant.ROOT / "config/aliases.json"
    cfg = json.loads(path.read_text())
    song = assistant.ROOT / "Olivia Rodrigo - the cure Official Music Video.mp3"
    song.touch()
    cfg["folders"]["music"] = str(song.parent)
    cfg["songs"] = {"the cure": song.name}
    path.write_text(json.dumps(cfg))
    r = assistant.load(assistant.ROOT)
    monkeypatch.setattr(assistant, "current", lambda *a: r)
    assert asyncio.run(r.route("Play the cure!"))[0].text == str(song)
    assert asyncio.run(r.route("open Claude and research cars"))[1] == "Spark"
    dictated = asyncio.run(r.route("type open Claude and play the cure"))[0]
    assert dictated is None or dictated.kind == "type"

    async def go():
        async with client("drive") as (ws, s):
            await send(ws, "input.text.append", text="Yo Chat, open Claude, and play the cure.")
            first = (await until(ws, "computer.commands"))["cmds"][0]
            assert first["line"] == 'open "Claude"'
            await ack(ws, first, ok=first_ok, error=None if first_ok else "open_failed")
            if first_ok:
                second = (await until(ws, "computer.commands"))["cmds"][0]
                assert second["line"] == f'open "{song}"'
                await ack(ws, second)
                assert "The Cure" in (await until(ws, "live.transcript"))["text"]
            else:
                await until(ws, "error", code="instant")
            await s.job

    asyncio.run(asyncio.wait_for(go(), 4))
    cfg["songs"]["the cure"] = "../wrong.mp3"
    path.write_text(json.dumps(cfg))
    with pytest.raises(ValueError):
        assistant.load(assistant.ROOT)


REPLY_CASES = [
    ("Yes.", "yes"), ("Yeah!", "yes"), ("YEP", "yes"), ("Sure.", "yes"), ("Go   ahead!", "yes"),
    ("Absolutely!", "yes"), ("Please do", "yes"), ("Go ahead", "yes"), ("Do it", "yes"),
    ("Not now", "no"), ("Never mind", "no"), ("Leave it", "no"),
    ("No.", "no"), ("Nah", "no"), ("Nope!", "no"), ("Cancel.", "no"),
]


@pytest.mark.parametrize(("spoken", "reply"), REPLY_CASES + [("Yo Chat, no!", "no"), ("Chat, cancel", "no")])
def test_voice_confirmation_requires_visible_prompt_and_mac_reply(router, monkeypatch, spoken, reply):
    from freefall.assistant import wake
    from freefall.server.session import HEADER
    from freefall.audio.stt import LocalWhisper

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)
    monkeypatch.setattr(LocalWhisper, "transcribe", AsyncMock(return_value=spoken))

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            s.capabilities.update({"assistant.voiceAnswers", "assistant.closeClaude"})
            await s.start("close Claude", user=True)
            q = await until(ws, "confirm.request")
            key = q["confirm_id"]
            assert q["voice_answers"] and s.voice_prompt() is None
            frame = HEADER.pack(2, 1, 1) + b"\x00\x08" * 12000
            s.media(frame)
            await s.receive(json.dumps({"type": "assistant.promptShown", "data": {"id": key}}))
            assert s.audio_prompt is None and s.voice_prompt() == key
            assert s.voice_prompt(0) is None
            s.drop_audio()
            for words, token in [("yes", None), ("yes", "old"), ("yes but wait", key), ("thank you", key)]:
                await s.listen(b"", SimpleNamespace(take=AsyncMock(return_value=words)), prompt=token)
                await until(ws, "live.transcript")
                assert not s.pending[key].done()
            s.media(frame)
            assert s.audio_prompt == key
            await send(ws, "input.audio.end")
            assert await until(ws, "assistant.voiceAnswer") == {"id": key, "answer": reply}
            assert not s.pending[key].done()
            await send(ws, "confirm.reply", confirm_id=key, approved=reply == "yes")
            if reply == "yes":
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["close_claude"]
                await ack(ws, cmd)
            await s.job
            assert s.voice_prompt() is None

    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize(("spoken", "answer"), REPLY_CASES)
def test_automatic_reply_isolated_from_commands_and_wake(router, monkeypatch, spoken, answer):
    from freefall.assistant import wake
    from freefall.server.session import HEADER
    from freefall.audio.stt import LocalWhisper

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)
    monkeypatch.setattr(wake, "current", lambda *a: router)
    monkeypatch.setattr(wake, "load_speech_detector", lambda: None)
    stt = AsyncMock(side_effect=["go ahead and open Safari", "yeah, but wait", spoken])
    monkeypatch.setattr(LocalWhisper, "transcribe", stt)

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            s.capabilities.update({"assistant.voiceAnswers", "assistant.closeClaude"})
            await s.start("close Claude", user=True)
            key = (await until(ws, "confirm.request"))["confirm_id"]
            s.start = AsyncMock()

            def feed(token):
                for chunk in [b"\x00\x08" * 960] * 6 + [bytes(1920)] * 11:
                    s.media(HEADER.pack(5, 1, 1) + token.encode() + chunk)

            feed(key)
            assert s.replies.task is None
            await s.receive(json.dumps({"type": "assistant.promptShown", "data": {"id": key}}))
            feed("b" * 32)
            assert s.replies.task is None
            for _ in range(2):
                feed(key)
                await s.replies.task
                await until(ws, "live.transcript", text="Please say just yes or no")
            feed(key)
            await s.replies.task
            response = await until(ws, "assistant.voiceAnswer")
            assert response == {"id": key, "answer": answer, "automatic": "yes"}
            assert not s.pending[key].done() and not s.handsfree.window and not s.audio
            s.start.assert_not_called()
            s.replies.deadline = 0
            feed(key)
            assert stt.await_count == 3
            await s.receive(json.dumps({"type": "assistant.replyClosed", "data": {"id": key}}))
            assert s.replies.key is None and s.voice_prompt() == key
            await send(ws, "confirm.reply", confirm_id=key, approved=False)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 5))


def test_automatic_offer_cancel_during_inference(router, monkeypatch):
    from freefall.assistant import wake
    from freefall.audio.stt import LocalWhisper

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            s.capabilities.add("assistant.voiceAnswers")
            await s.start("when I say uni, I mean Blackboard", user=True)
            key = (await until(ws, "assistant.offer"))["id"]
            await s.receive(json.dumps({"type": "assistant.promptShown", "data": {"id": key}}))
            started = asyncio.Event()

            async def delayed(*args):
                started.set()
                await asyncio.Event().wait()

            monkeypatch.setattr(LocalWhisper, "transcribe", delayed)
            task = s.replies.task = asyncio.create_task(s.replies.transcribe(key, bytes(1920)))
            await started.wait()
            await s.receive(json.dumps({"type": "assistant.replyClosed", "data": {"id": key}}))
            with pytest.raises(asyncio.CancelledError):
                await task
            assert s.voice_prompt() == key and "uni" not in assistant.load(assistant.ROOT).phrases
            monkeypatch.setattr(LocalWhisper, "transcribe", AsyncMock(return_value="yes"))
            await s.replies.transcribe(key, bytes(1920))
            assert s.choices.pending
            await s.choices.clear()
            await until(ws, "assistant.offer")

    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize(("yes", "no"), [("yes", "no"), ("go ahead", "cancel"), ("sure", "nah"), ("yep", "nope"), ("yeah", "no")])
def test_handsfree_offer_cannot_reuse_yes_or_approve_outside_window(router, monkeypatch, yes, no):
    from freefall.assistant import wake

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.add("assistant.voiceAnswers")
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            s.handsfree.window = wake.Window(SimpleNamespace(reset=lambda: None))
            s.handsfree.token = "test"

            async def offer():
                await s.start("Chat, when I say uni, I mean Blackboard.", user=True)
                key = s.choices.pending[0]
                await s.receive(json.dumps({"type": "assistant.promptShown", "data": {"id": key}}))
                assert s.voice_prompt() == key
                return key

            async def speak(text, key, first=False):
                await s.listen(b"", SimpleNamespace(take=AsyncMock(return_value=text)), prompt=key, handsfree=first)

            old = await offer()
            await speak(yes, old, first=True)
            assert s.voice_prompt() == old
            await speak(no, old)
            assert s.handsfree.token == "test"
            assert not s.choices.pending
            key = await offer()
            await speak(yes, old)
            assert s.voice_prompt() == key
            assert "uni" not in assistant.load(assistant.ROOT).phrases
            await speak(yes, key)
            assert not s.choices.pending and "uni" in assistant.load(assistant.ROOT).phrases
            s.start = AsyncMock()
            await speak(yes, None)
            s.start.assert_not_called()
            await s.handsfree.disable()
            await until(ws, "assistant.state", state="off")

    asyncio.run(asyncio.wait_for(go(), 5))


def test_claude_close_is_confirmed_and_scoped(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.closeClaude")
            await send(ws, "input.text.append", text="Chat, close-cord!")
            q = await until(ws, "confirm.request")
            assert "Close Claude window" in q["summary"]
            await send(ws, "confirm.reply", confirm_id=q["confirm_id"], approved=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["close_claude"] and c["line"] == "press cmd+w"
            await ack(ws, c)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 4))


def test_title_index_and_youtube(router):
    from freefall.assistant import music

    root = assistant.ROOT
    router.folders["music"] = str(root)
    song = root / "ABBA - SOS (Official Lyric Video) [aKXAN-bcwRo].mp3"
    song.touch()
    assert router.shortcut("play SOS").text == str(song)
    assert router.voice_action("play SOS on YouTube").text == "https://www.youtube.com/watch?v=aKXAN-bcwRo"
    assert router.shortcut("play SOS by ABBA").text == str(song)
    assert router.shortcut("play ABBA") is None
    (root / "Example - SOS.mp3").touch()
    music.index.cache_clear()
    assert router.shortcut("play SOS") is None
    assert router.shortcut("play SOS by ABBA").text == str(song)
    assert router.shortcut("play ../SOS") is None
    for phrase in ["go on YouTube and play A & B", "search YouTube for A & B", "play A & B on YouTube"]:
        result, route, _ = asyncio.run(router.route(phrase))
        assert route == "Native"
        assert result.text == "https://www.youtube.com/results?search_query=A+%26+B"
    for phrase in ["pull up GPT", "pop open GPT", "fire up GPT", "take me to ChatGPT"]:
        assert asyncio.run(router.route(phrase))[0].text == "ChatGPT"


def test_youtube_followup(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            await s.start("search up this song", user=True)
            assert "Which song" in (await until(ws, "live.transcript"))["text"]
            await s.start("play the cure", user=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["line"] == 'open "https://www.youtube.com/results?search_query=the+cure"'
            await ack(ws, c)
            await s.job
            assert not s.youtube_until

    asyncio.run(asyncio.wait_for(go(), 4))


def test_parallel_song_never_touches_desktop(router, monkeypatch):
    from unittest.mock import Mock
    from freefall.server import session

    song = assistant.ROOT / "Artist - The Cure.mp3"
    song.touch()
    router.songs["the cure"] = str(song)
    player = assistant.ROOT / ".nix-profile/bin/mpv"
    player.parent.mkdir(parents=True)
    player.touch()
    monkeypatch.setattr(session.Path, "home", lambda: assistant.ROOT)
    popen = Mock()
    popen.return_value.poll.return_value = None
    monkeypatch.setattr(session.subprocess, "Popen", popen)

    async def go():
        async with client("drive") as (ws, s):
            gate = session.WireGate(s, None)
            s.planning = SimpleNamespace(assistant_router=router, gate=gate)
            assert not await s.parallel_song(router, "open Claude")
            s.mode = "dry-run"
            assert not await s.parallel_song(router, "play the cure")
            s.mode = "drive"
            assert not popen.called
            assert await s.parallel_song(router, "play the cure")
            args = popen.call_args.args[0]
            assert args[0] == str(player) and args[-1] == str(song) and "--no-video" in args
            s.stop_music()
            popen.return_value.terminate.assert_called_once()
            s.planning = None

    asyncio.run(asyncio.wait_for(go(), 4))


@pytest.mark.parametrize("address", [
    "https://www.youtube.com/watch?v=B402rKl4bUg&list=RDB402rKl4bUg&start_radio=1",
    "https://youtube.com/watch?list=abc&v=B402rKl4bUg&t=30",
    "https://youtu.be/B402rKl4bUg?si=xx",
])
def test_download_single_video(address):
    from freefall.assistant import download
    args = download.arguments("yt-dlp", download.video_id(address))
    assert args[-1] == "https://www.youtube.com/watch?v=B402rKl4bUg"
    assert "--no-playlist" in args and args[args.index("-t") + 1] == "mp3"


@pytest.mark.parametrize("address", [
    "https://www.youtube.com/playlist?list=123",
    "https://youtube.com/watch?v=B402rKl4bUg&v=aaaaaaaaaaa",
    "https://youtube.com.evil.test/watch?v=B402rKl4bUg",
    "https://youtube.com/watch?v=bad;id",
    "https://youtu.be/../../etc/passwd",
])
def test_invalid_video(address):
    from freefall.assistant import download
    assert download.video_id(address) is None


def test_download_from_firefox(router, monkeypatch):
    from freefall.assistant import download
    from pathlib import Path

    root = assistant.ROOT
    monkeypatch.setattr(download, "ROOT", root)
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    router.folders["music"] = str(root)
    binary = root / ".local/bin/yt-dlp"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o700)
    monkeypatch.setattr(Path, "home", lambda: root)
    filename = "Track [B402rKl4bUg].mp3"

    async def launch(*args, **opts):
        assert args[0] == str(binary)
        assert args[-1] == "https://www.youtube.com/watch?v=B402rKl4bUg"
        (Path(opts["cwd"]) / filename).write_bytes(b"music")
        return SimpleNamespace(returncode=0, wait=AsyncMock(return_value=0))

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.youtube")
            monkeypatch.setattr(download.asyncio, "create_subprocess_exec", AsyncMock(side_effect=launch))
            await s.start("Yo Chat, download this song.", user=True)
            event = await until(ws, "assistant.video.request")
            await send(ws, "assistant.video.reply", id=event["id"], video="B402rKl4bUg")
            await s.download_job
            assert (root / filename).read_bytes() == b"music"
            await s.start("download https://youtu.be/B402rKl4bUg", user=True)
            await s.download_job
            assert download.asyncio.create_subprocess_exec.await_count == 1
            s.mode = "dry-run"
            assert not download.allowed(s)

    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize("spoken", ["open dash blackboard", "Open-Blackboard!", "open — Black Board.", "open black-board"])
def test_blackboard_dash_variants(router, spoken):
    intent, route, _ = asyncio.run(router.route(spoken))
    assert route == "Native" and intent.text == "https://blackboard.durham.ac.uk/"
    assert router.expand("type " + spoken) == "type " + spoken
    assert router.voice_action(router.expand(spoken + " and research laptops")) is None


@pytest.mark.parametrize("spoken,kind", [
    ("pause", "pause_media"), ("pause the music", "pause_media"), ("close the terminal", "close_window"),
    ("close Kitty", "close_window"), ("Close this window.", "close_window"), ("turn down the volume", "press"),
    ("turn the volume down!", "press")
])
def test_voice_controls(router, spoken, kind):
    intent, route, _ = asyncio.run(router.route(spoken))
    assert route == "Native" and intent.kind == kind
    if kind == "press":
        assert intent.keys == ("volumedown",)


def test_early_transcription_is_discarded_after_a_pause():
    from freefall.audio.early import EarlyTranscriber

    async def go():
        stt = SimpleNamespace(transcribe=AsyncMock(side_effect=["open", "open Blackboard"]))
        early = EarlyTranscriber(stt, 24000, pause_ms=200)
        early.endpoint(160, lambda: b"first")
        assert early.stats.started == 0
        early.endpoint(200, lambda: b"first")
        await asyncio.sleep(0)
        early.endpoint(0, lambda: b"resuming")
        assert early.stats.discarded == 1
        early.endpoint(200, lambda: b"both")
        assert await early.take() == "open Blackboard"
        assert stt.transcribe.await_args.args == (b"both", 24000)

    asyncio.run(go())


def test_music_is_not_speech_and_short_pauses_preserve_words():
    from freefall.assistant.wake import Window

    music = b"\x00\x18" * 960
    speech = b"\x00\x28" * 960
    vad = SimpleNamespace(reset=lambda: None, voiced=lambda chunk: chunk == speech)
    detector = SimpleNamespace(reset=lambda: None, hit=lambda _: True, speech=vad)
    window = Window(detector)
    for i, chunk in enumerate([music] * 15 + [speech] * 5 + [music] * 11 + [speech] * 5 + [music] * 12):
        assert window.feed(chunk, i * 0.04) is None
    audio, first = window.feed(music, 2.0)
    assert first and audio.count(speech) == 10


@pytest.mark.parametrize("spoken,action", [("close this window", "front"), ("close the terminal", "kitty")])
def test_thanks_cannot_approve_a_close(router, monkeypatch, spoken, action):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.windowActions")
            await send(ws, "input.text.append", text=spoken)
            q = await until(ws, "confirm.request")
            assert q["window_action"] == action
            await s.start("Thank you!", user=True)
            assert "welcome" in (await until(ws, "live.transcript"))["text"]
            assert not s.pending[q["confirm_id"]].done()
            await send(ws, "confirm.reply", confirm_id=q["confirm_id"], approved=True)
            c = (await until(ws, "computer.commands"))["cmds"][0]
            assert c["window_action"] == action and c["line"] == "press cmd+w"
            await ack(ws, c)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 4))


def test_voice_caption_and_privacy(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("dry-run") as (ws, s):
            for spoken, caption in [("open dash Blackboard", "open dash Blackboard"), ("type secret", "Voice command")]:
                await s.listen(b"", SimpleNamespace(take=AsyncMock(return_value=spoken)))
                assert (await until(ws, "assistant.caption"))["heard"] == caption
                c = (await until(ws, "computer.commands"))["cmds"][0]
                await ack(ws, c)
                await s.job

    asyncio.run(asyncio.wait_for(go(), 5))


def test_early_preview_never_executes_or_survives_resumed_speech(router, monkeypatch):
    from freefall.assistant import wake
    from freefall.audio.early import EarlyTranscriber

    async def go():
        session = SimpleNamespace(emit=AsyncMock(), cfg=None, platform="macos", start=AsyncMock())
        hands = wake.HandsFree(session)
        hands.window = SimpleNamespace(first=True)
        monkeypatch.setattr(hands, "allowed", lambda: True)
        monkeypatch.setattr(wake, "current", lambda *a: router)
        hands.early = EarlyTranscriber(SimpleNamespace(transcribe=AsyncMock(return_value="Yo Chat, open Safari")), 24000)
        task = hands.early.endpoint(260, lambda: b"speech")
        await task
        await hands._preview(task)
        session.emit.assert_awaited_once_with("assistant.caption", heard="Yo Chat, open Safari", preview="yes")
        hands.early.endpoint(0, lambda: b"more speech")
        await hands._preview(task)
        assert session.emit.await_count == 1
        assert not session.start.called
        assert await hands.early.take() is None

    asyncio.run(go())


def test_pause_and_volume_use_native_controls(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("dry-run") as (ws, s):
            s.capabilities.add("assistant.windowActions")
            await send(ws, "input.text.append", text="Chat, pause, turn the volume down.")
            for action in ("pause", "volumedown"):
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["window_action"] == action
                await ack(ws, cmd)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 4))


@pytest.mark.parametrize("phrase,fmt", [
    ("Download this song", "mp3"), ("Download this audio", "mp3"),
    ("Download this video", "mp4"), ("Save this video!", "mp4"),
    ("Download this as MP3", "mp3"), ("Download this as MP4", "mp4"),
    ("save the video as an MP3", "mp3"), ("download this song as MP 4.", "mp4"),
    ("download video https://youtu.be/B402rKl4bUg", "mp4"),
])
def test_download_formats(phrase, fmt):
    from freefall.assistant import download
    match = download.REQUEST.fullmatch(phrase)
    assert match and download.requested_format(match) == fmt


def test_video_and_audio_downloads_are_independent(router, monkeypatch):
    from freefall.assistant import download
    from pathlib import Path
    from unittest.mock import Mock

    root = assistant.ROOT
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(Path, "home", lambda: root)
    monkeypatch.setattr(router, "classify", AsyncMock(side_effect=AssertionError("Unexpected Qwen call")))
    router.folders["music"] = str(root)
    binary = root / ".local/bin/yt-dlp"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o700)
    video = "B402rKl4bUg"
    link = f"https://www.youtube.com/watch?v={video}"
    formats = []
    waiting = asyncio.Event()
    killed = Mock()
    monkeypatch.setattr(download.os, "killpg", killed)

    async def launch(*args, **opts):
        fmt = args[args.index("-t") + 1]
        formats.append(fmt)
        assert args[-1] == link and "--no-playlist" in args
        (Path(opts["cwd"]) / f"Song [{video}].{fmt}").write_bytes(b"media")
        if len(formats) == 4:
            async def wait():
                if not killed.called:
                    waiting.set()
                    await asyncio.Event().wait()
                return -9
            return SimpleNamespace(returncode=None, pid=12345, wait=wait)
        return SimpleNamespace(returncode=0, wait=AsyncMock(return_value=0))

    async def go():
        async with client("drive") as (ws, s):
            monkeypatch.setattr(download.asyncio, "create_subprocess_exec", launch)
            s.capabilities.add("assistant.youtube")
            for phrase in ["download this video", "download this song", "save this video"]:
                await s.start(phrase, user=True)
                event = await until(ws, "assistant.video.request")
                await send(ws, "assistant.video.reply", id=event["id"], video=video)
                await s.download_job
            assert formats == ["mp4", "mp3"]
            for fmt in formats:
                assert (root / f"Song [{video}].{fmt}").read_bytes() == b"media"
            videos = root / "Videos"
            videos.mkdir()
            router.folders["videos"] = str(videos)
            await s.start(f"download video {link}&list=RDxyz&start_radio=1", user=True)
            await s.download_job
            output = videos / f"Song [{video}].mp4"
            assert output.is_file()
            output.unlink()
            await s.start("download https://www.youtube.com/playlist?list=abc", user=True)
            await s.download_job
            assert len(formats) == 3
            await s.start("download video " + link, user=True)
            await waiting.wait()
            await s.start("save this video", user=True)
            assert len(formats) == 4 and not s.download_job.done()
            await s.start("open Claude", user=True)
            command = (await until(ws, "computer.commands"))["cmds"][0]
            assert command["line"] == 'open "Claude"'
            await ack(ws, command)
            await s.job
            await s.stop()
            assert killed.called and not list(videos.iterdir())
            assert s.download_job.cancelled()

    asyncio.run(asyncio.wait_for(go(), 6))


@pytest.mark.parametrize("prefix", ["", "Please ", "Could you ", "Can you please ", "Would you "])
@pytest.mark.parametrize("suffix", ["", ".", ", please", "?"])
@pytest.mark.parametrize("phrase,keys", [
    ("open a new tab", "cmd+t"), ("open another tab", "cmd+t"),
    ("restore the last closed tab", "cmd+shift+t"), ("switch to the next tab", "control+tab"),
    ("previous tab", "control+shift+tab"), ("reload this page", "cmd+r"),
    ("go back", "cmd+["), ("go forward", "cmd+]"), ("select the address bar", "cmd+l"),
    ("find on this page", "cmd+f"), ("reset zoom", "cmd+0"),
])
def test_contextual_native(router, prefix, suffix, phrase, keys):
    router.classify = AsyncMock(side_effect=AssertionError)
    action, route, _ = asyncio.run(router.route(prefix + phrase + suffix, contextual=True, app="Firefox"))
    assert route == "Native" and action.text == "org.mozilla.firefox"
    assert instant.plan(action, 800, 600, None) == ["press " + keys]


def test_browser_memory_and_fallback(router):
    from freefall.assistant import context
    history = context.History()
    bundle = context.browser("Firefox")
    tab = context.match("open a new tab", bundle)
    history.remember(tab, 1)
    assert context.match("another one", bundle, history.last(60, bundle)) == tab
    assert context.match("another one", bundle, history.last(61, bundle)).kind == "clarify"
    history.remember(tab, 64)
    assert history.last(65, context.browser("Safari")) is None
    assert context.match("go back", None).kind == "clarify"
    assert context.match("open a new tab", None).steps[-1] == tab
    assert context.match("search for rock & roll", bundle).text.endswith("rock+%26+roll")
    assert context.match("go back twice", bundle).steps == (context.action("back", bundle),) * 2
    for text in ("don't open a new tab", "type open a new tab", "open a new tab and research laptops"):
        assert context.match(text, bundle) is None


def test_browser_wire_and_followup(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    router.classify = AsyncMock(side_effect=AssertionError)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.browser")
            s.state["frontmost_bundle"] = "org.mozilla.firefox"
            for phrase in ("Chat, open a new tab", "another one"):
                await s.start(phrase, user=True)
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["line"] == "press cmd+t" and cmd["browser_bundle"] == "org.mozilla.firefox"
                await ack(ws, cmd)
                await s.job
            await s.stop()
            assert not s.browser_history.actions
    asyncio.run(asyncio.wait_for(go(), 4))


def test_browser_classifier_is_constrained_and_scoped(router, monkeypatch):
    (assistant.ROOT / "runtime/router.pid").touch()
    def answer(action):
        return httpx.Response(200, request=httpx.Request("POST", "http://127.0.0.1/"),
                              json={"choices": [{"message": {"content": json.dumps({"action": action})}}]})
    post = AsyncMock(side_effect=[answer("next_tab"), answer("shell")])
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    text = "jump one tab to the right"
    intent, route, _ = asyncio.run(router.route(text, contextual=True, app="Firefox"))
    assert route == "Local" and intent.keys == ("control", "tab")
    router.acknowledge(text, intent, True)
    assert asyncio.run(router.route(text, contextual=True, app="Firefox"))[0] == intent
    assert asyncio.run(router.route(text, contextual=True, app="Safari"))[1] == "Spark"
    assert post.await_count == 2


def test_parallel_formats_and_failure_captions(router, monkeypatch):
    from pathlib import Path
    from freefall.assistant import download

    root = assistant.ROOT
    monkeypatch.setattr(download, "ROOT", root)
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(Path, "home", lambda: root)
    router.folders["music"] = str(root)
    binary = root / ".local/bin/yt-dlp"
    binary.parent.mkdir(parents=True)
    binary.touch(mode=0o700)
    running = set()
    both = asyncio.Event()

    async def launch(*args, **opts):
        fmt = args[args.index("-t") + 1]
        running.add(fmt)
        if len(running) == 2:
            both.set()
        await both.wait()
        if fmt == "mp3":
            (Path(opts["cwd"]) / "Track [B402rKl4bUg].mp3").write_bytes(b"audio")
        code = int(fmt == "mp4")
        return SimpleNamespace(returncode=code, wait=AsyncMock(return_value=code))

    async def go():
        async with client("drive") as (_, s):
            monkeypatch.setattr(download.asyncio, "create_subprocess_exec", launch)
            monkeypatch.setattr(s, "assistant_notice", AsyncMock())
            for fmt in ("mp3", "mp4"):
                await s.start(f"download https://youtu.be/B402rKl4bUg as {fmt}", user=True)
            await asyncio.gather(*s.downloads.values())
            assert running == {"mp3", "mp4"}
            messages = [call.args[0] for call in s.assistant_notice.await_args_list]
            for prefix in ("Downloading one MP3", "Downloading one MP4", "Saved MP3", "MP4 download failed"):
                assert any(m.startswith(prefix) for m in messages)
            assert not list(root.glob(".yochat-*")) and not list(root.glob("*.mp4"))

    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.fixture
def library():
    # Keep fixture paths within the 200-character open command limit even
    # when pytest nests its temporary base in a long worktree path.
    from pathlib import Path
    from tempfile import TemporaryDirectory
    with TemporaryDirectory(dir=Path.cwd()) as folder:
        yield Path(folder)


def test_music_versions_and_bare_titles(router, library):
    from freefall.assistant import music, wake
    router.folders["music"] = str(library)
    files = [
        "Artist - Waka Waka (This Time for Africa) (Official World Cup Song) [pRpeEdMmmQ0].mp3",
        "waka_waka_piano.mp3", "Band - Boys Don't Cry (Lyrics) [QRtZq39aMas].mp3",
        "Band - Boys Don't Cry (Instrumental) [O20U69TTUIA].mp3", "Sarà perché ti amo.mp3",
    ]
    for filename in files:
        (library / filename).touch()
    router.classify = AsyncMock(side_effect=AssertionError("Qwen called"))
    for text, idx in [
        ("play Waka Waka", 0), ("play This Time For Africa", 0), ("put on waka waka piano", 1),
        ("Boys Don’t Cry", 2), ("play boys dont cry by band", 2), ("play boys don't cry instrumental", 3),
        ("could you play the song Waka Waka please?", 0), ("play Sara Perche Ti Amo", 4),
    ]:
        intent, route, _ = asyncio.run(router.route(text, contextual=True))
        assert route == "Native" and intent.kind == "song" and intent.text == str(library / files[idx])
    assert wake.interpret(router, "boys don't cry", False) == "command"
    assert wake.interpret(router, "boys don't cry", True) == "ignore"
    assert router.voice_action("play Waka Waka on YouTube").text.endswith("v=pRpeEdMmmQ0")
    assert asyncio.run(router.route("type play Waka Waka", contextual=True))[0].kind == "type"
    assert music.matches(library, "Waka") == ()
    (library / "Second - Waka Waka.mp3").touch()
    music.index.cache_clear()
    for phrase in ("play Waka Waka", "play an unknown track"):
        assert asyncio.run(router.route(phrase, contextual=True))[0].kind == "clarify"
    assert router.shortcut("play Waka Waka by Artist").text.endswith(files[0])
    assert router.shortcut("play ../Waka Waka") is None


def test_library_wire_never_plans(router, monkeypatch, library):
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    router.folders["music"] = str(library)
    song = library / "Band - Boys Don't Cry (Lyrics) [QRtZq39aMas].mp3"
    song.touch()
    router.classify = AsyncMock(side_effect=AssertionError)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.browser")
            for phrase in ("Yo Chat, boys don't cry", "play Boys Don't Cry"):
                await s.start(phrase, user=True)
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["line"] == f'open "{song}"'
                await ack(ws, cmd)
                await s.job
                assert "Boys Don't Cry" in (await until(ws, "live.transcript"))["text"]
            await s.start("play a missing song", user=True)
            assert "No MUSIC match" in (await until(ws, "live.transcript"))["text"]
    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize("text,expected", [
    ("bring up a fresh tab", ["press cmd+t"]),
    ("go back two pages", ["press cmd+["] * 2),
    ("go forward four times", ["press cmd+]"] * 4),
    ("restore that tab", ["press cmd+shift+t"]),
    ("find the word deadline", ["press cmd+f", 'type "deadline"']),
    ("go to the bottom", ["press end"]),
    ("next page", ["press pagedown"]),
    ("next tab and zoom in", ["press control+tab", "press cmd+="]),
    ("Could you get another tab going and look up the weather in Durham?",
     ['open "https://www.google.com/search?q=the+weather+in+Durham"']),
    ("search for laptops under £800", ['open "https://www.google.com/search?q=laptops+under+%C2%A3800"']),
    ("search up the weather in Durham", ['open "https://www.google.com/search?q=the+weather+in+Durham"']),
    ("move this window to the left", ["press fn+control+left"]),
    ("maximise this window", ["press fn+control+up"]),
    ("minimize the window", ["press cmd+m"]),
    ("toggle fullscreen", ["press control+cmd+f"]),
    ("next window", ["press cmd+grave"]),
    ("copy the selected text", ["press cmd+c"]),
    ("paste it", ["press cmd+v"]),
    ("select all", ["press cmd+a"]),
    ("redo", ["press cmd+shift+z"]),
    ("next song", ["press cmd+right"]),
    ("previous track", ["press cmd+left"]),
    ("mute", ["press mute"]),
])
def test_desktop_registry(router, text, expected):
    from freefall.commands import parse_line, Command
    router.classify = AsyncMock(side_effect=AssertionError)
    intent, route, _ = asyncio.run(router.route(text, contextual=True, app="Firefox",
                                               editing=("org.mozilla.firefox", "AXTextArea")))
    assert route == "Native"
    assert instant.plan(intent, 800, 600, None) == expected
    assert all(isinstance(parse_line(line), Command) for line in expected)


@pytest.mark.parametrize("actions,accepted", [
    (["next_tab", "zoom_in"], True), (["zoom_in", "next_tab"], False),
    (["next_tab"], False), (["next_tab", "shell"], False),
    (["next_tab", "pass"], False), (["next_tab", "zoom_in"] * 3, False),
])
def test_qwen_bounded_plan(router, monkeypatch, actions, accepted):
    (assistant.ROOT / "runtime/router.pid").touch()
    post = AsyncMock(return_value=httpx.Response(
        200, request=httpx.Request("POST", "http://127.0.0.1/"),
        json={"choices": [{"message": {"content": json.dumps({"actions": actions})}}]}))
    monkeypatch.setattr(httpx.AsyncClient, "post", post)
    text = "jump one tab to the right and increase magnification"
    intent, route, _ = asyncio.run(router.route(text, contextual=True, app="Firefox"))
    assert post.await_count == 1
    assert post.await_args.kwargs["json"]["response_format"]["json_schema"]["schema"]["properties"]["actions"]["maxItems"] == 2
    if accepted:
        assert route == "Local" and instant.plan(intent, 800, 600, None) == ["press control+tab", "press cmd+="]
        router.acknowledge(text, intent, True)
        assert asyncio.run(router.route(text, contextual=True, app="Firefox"))[0] == intent
        assert asyncio.run(router.route(text, contextual=True, app="Firefox", local_ready=False))[0] == intent
        assert asyncio.run(router.route(text, contextual=True, app="Safari", local_ready=False))[0] is None
        assert post.await_count == 1
    else:
        assert route == "Spark" and not intent


def test_scoped_edit_and_focus(router):
    for bundle, role in [("com.apple.Terminal", "AXTextArea"), ("com.apple.Notes", None), (None, None)]:
        assert asyncio.run(router.route("paste", contextual=True, editing=(bundle, role)))[0].kind == "clarify"
    assert asyncio.run(router.route("find the settings button on this page", app="Firefox", contextual=True))[1] == "Spark"


def test_artist_and_history(router, library):
    from freefall.assistant import context
    router.folders["music"] = str(library)
    (library / "Artist - Track (Lyrics).mp3").touch()
    (library / "Artist - Another (Instrumental).mp3").touch()
    song = asyncio.run(router.route("play something by Artist", contextual=True))[0]
    assert song.text.endswith("Track (Lyrics).mp3")
    history = context.History()
    for i in range(7):
        history.remember(song, i)
    assert len(history.actions) == 5 and "Artist" not in repr(history.actions)
    assert history.last(66, None) is None and not history.actions


def test_wire_focus_and_clear(router, monkeypatch):
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.update(["assistant.browser", "assistant.edit"])
            s.state.update(frontmost_bundle="com.apple.Notes", ax_focus={"role": "AXTextArea"})
            await s.start("select all", user=True)
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["edit_bundle"] == "com.apple.Notes" and cmd["scoped_kind"] == "edit"
            await ack(ws, cmd)
            await s.job
            assert s.browser_history.actions
            await s.start("clear context", user=True)
            assert not s.browser_history.actions
    asyncio.run(asyncio.wait_for(go(), 6))


def test_local_player_transport(router, library, monkeypatch):
    from unittest.mock import Mock
    from freefall.server import session

    router.folders["music"] = str(library)
    first = library / "Band - Boys Don't Cry (Lyrics).mp3"
    second = library / "Shakira - Waka Waka (This Time for Africa).mp3"
    first.touch()
    second.touch()
    mpv = library / ".nix-profile/bin/mpv"
    mpv.parent.mkdir(parents=True)
    mpv.touch()
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(session.Path, "home", lambda: library)
    proc = Mock()
    proc.poll.return_value = None
    launch = Mock(return_value=proc)
    monkeypatch.setattr(session.subprocess, "Popen", launch)
    router.classify = AsyncMock(side_effect=AssertionError)

    async def go():
        async with client("drive") as (ws, s):
            s.capabilities.update(["assistant.player", "assistant.browser"])
            for spoken, expected in [("play Waka Waka", second), ("next song", first), ("previous track", second)]:
                await s.start(spoken, user=True)
                assert await s.job
                assert launch.call_args.args[0][-2:] == ["--", str(expected)]
                assert "Playing" in (await until(ws, "live.transcript"))["text"]
            await s.start("pause", user=True)
            proc.send_signal.assert_called_with(session.signal.SIGSTOP)
            await s.start("resume", user=True)
            proc.send_signal.assert_called_with(session.signal.SIGCONT)
            await s.stop()
            assert s.music_file is None and proc.terminate.called
    asyncio.run(asyncio.wait_for(go(), 5))


def test_metrics_are_numeric_only(library):
    from freefall.assistant.metrics import report
    path = library / "timings.jsonl"
    path.write_text("bad line\n" + "".join(json.dumps(dict(route="Native", ack_ms=i, outcome="done",
                                                           secret="do not expose")) + "\n" for i in range(1, 21)))
    summary = report(path)
    assert "10.50" in summary and "19.00" in summary and "20/20" in summary
    assert "expose" not in summary


@pytest.mark.parametrize("preview,answers,calls", [
    ("[BLANK_AUDIO]", ["open Firefox"], 1),
    (None, ["(music)", "open Firefox"], 2),
    (None, ["open Firefox"], 1),
    ("open Firefox", [], 0),
])
def test_loopback_speech_recovery(router, monkeypatch, preview, answers, calls):
    from freefall.audio.stt import LocalWhisper
    from freefall.assistant import services
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", services.SPEECH_URL)
    transcribe = AsyncMock(side_effect=answers)
    monkeypatch.setattr(LocalWhisper, "transcribe", transcribe)
    assert "--prompt" not in services.commands()[services.SPEECH_PORT]

    async def go():
        async with client("drive", stt="whisper-local") as (_, s):
            s.start = AsyncMock()
            clip = b"\x00\x01" * 12000
            early = SimpleNamespace(take=AsyncMock(return_value=preview)) if preview else None
            await s.listen(clip, early)
            s.start.assert_awaited_once_with("open Firefox", user=True)
            assert transcribe.await_count == calls
            if calls == 2 or preview == "[BLANK_AUDIO]":
                padded, rate = transcribe.await_args.args
                assert rate == 24000 and len(padded) == len(clip) + 16800
                assert padded[7200:7202] == b"\x00\x08"

    asyncio.run(asyncio.wait_for(go(), 4))


def test_quiet_input_and_unclear_words_never_execute(router, monkeypatch):
    from freefall.audio.stt import LocalWhisper
    from freefall.assistant import services
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", services.SPEECH_URL)
    transcribe = AsyncMock(return_value="[BLANK_AUDIO]")
    monkeypatch.setattr(LocalWhisper, "transcribe", transcribe)

    async def go():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.start = AsyncMock()
            for clip, message in [(bytes(4800), "Hold"), (bytes(48000), "Mic quiet"),
                                  (b"\x00\x01" * 12000, "Audio heard")]:
                await s.listen(clip)
                assert (await until(ws, "error", code="audio"))["message"].startswith(message)
            assert transcribe.await_count == 2 and not s.start.called
    asyncio.run(asyncio.wait_for(go(), 5))


@pytest.mark.parametrize("available", [False, True])
def test_spark_outage_keeps_shortcuts_working(router, monkeypatch, available):
    from freefall.brain.loop import Brain, RunResult

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    run = AsyncMock(return_value=RunResult("error", failed_model="Spark", error="connection refused"))
    monkeypatch.setattr(Brain, "run", run)

    async def go():
        async with client("drive", provider="openai-compatible:spark", decider="fake:demo") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: False, wait=AsyncMock(return_value=available))
            await s.assistant_progress("Checking command…")
            await s.start("find the settings button on this page", user=True)
            await until(ws, "live.transcript", role="agent", text="Unable to figure that out right now.")
            await until(ws, "computer.label.updated", label="Listening")
            assert run.await_count == int(available)
            await s.start("open Gmail", user=True)
            command = (await until(ws, "computer.commands"))["cmds"][0]
            assert "mail.google.com" in command["line"]
            await ack(ws, command)
            await s.job
            s.health.wait.assert_awaited_once_with("spark", 1)

    asyncio.run(asyncio.wait_for(go(), 5))


def test_offline_speech_and_classifier(router, monkeypatch):
    from freefall.assistant import health, services
    from freefall.audio.stt import LocalWhisper

    monkeypatch.setenv("FREEFALL_ASSISTANT_SPARK", "1")
    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", services.SPEECH_URL)
    monkeypatch.setattr(health, "ROOT", assistant.ROOT)
    (assistant.ROOT / "spark-disabled").touch()
    (assistant.ROOT / "runtime/router.pid").touch()
    monkeypatch.setattr(health, "listeners", lambda: {})
    ports = []

    def check(port, *args):
        ports.append(port)
        return "ready"

    monkeypatch.setattr(health, "check", check)
    monkeypatch.setattr(LocalWhisper, "transcribe", AsyncMock(return_value="Bring up the OpenAI application"))

    async def respond(self, url, **kwargs):
        assert url == "http://127.0.0.1:18179/v1/chat/completions"
        return httpx.Response(200, request=httpx.Request("POST", url),
                              json={"choices": [{"message": {"content": '{"action":"open"}'}}]})

    monkeypatch.setattr(httpx.AsyncClient, "post", respond)

    async def go():
        async with client("drive", provider="openai-compatible:holo4-27b", decider="local", stt="whisper-local") as (ws, s):
            await until(ws, "assistant.services", speech="ready", local="ready", spark="disabled")
            assert set(ports) == {services.SPEECH_PORT, assistant.PORT}
            await s.listen(b"\x00\x08" * 12000)
            command = (await until(ws, "computer.commands"))["cmds"][0]
            assert 'open "ChatGPT"' == command["line"]
            await ack(ws, command)
            await s.job

    asyncio.run(asyncio.wait_for(go(), 5))


def test_offline_routine_handoff(router, monkeypatch):
    from freefall.server import routines
    from freefall.brain import Brain

    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(routines, "replay", AsyncMock(return_value=None))
    run = AsyncMock()
    monkeypatch.setattr(Brain, "run", run)

    async def go():
        async with client("drive", provider="openai-compatible:spark", decider="local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: False)
            s.target_app = "com.apple.Safari"
            s.capture_mode = "app"
            s.routines["example"] = SimpleNamespace(target=s.target_app)
            await s.start("run example", user=True)
            await until(ws, "live.transcript", role="agent", text="Unable to figure that out right now.")
            await s.job
            routines.replay.assert_awaited_once()
            run.assert_not_awaited()
            assert not s.turn_busy()

    asyncio.run(asyncio.wait_for(go(), 5))


def test_spark_disconnect_interrupts_read_and_recovers(router, monkeypatch):
    from freefall.assistant import health
    from freefall.providers import openai_compatible as api

    async def go():
        monitor = health.Health(SimpleNamespace(provider="openai-compatible:holo4-27b", api_key=lambda _: None))
        session = SimpleNamespace(emit=AsyncMock())
        statuses = iter(["ready", "offline", "ready"])
        monkeypatch.setattr(health, "check", lambda *args: next(statuses))
        provider = OpenAICompatibleProvider("holo4-27b", None, "http://127.0.0.1:8002/v1")
        provider.spark_read = monitor.spark_read
        started = asyncio.Event()

        async def stream(*args, **kwargs):
            if not started.is_set():
                started.set()
                await asyncio.Event().wait()
            yield {"choices": [{"delta": {"content": "done"}}]}

        monkeypatch.setattr(api, "sse_json", stream)

        async def request():
            return [part async for part in provider.stream([])]

        await monitor.probe(session, "spark", 8002, None)
        task = asyncio.create_task(request())
        await started.wait()
        await monitor.probe(session, "spark", 8002, None)
        with pytest.raises(TimeoutError):
            await task
        assert not monitor.spark_reads
        await monitor.probe(session, "spark", 8002, None)
        assert await request() == ["done"]

    asyncio.run(asyncio.wait_for(go(), 3))


@pytest.fixture
def configured_dictation(monkeypatch, tmp_path):
    config = tmp_path / "dictation.env"
    config.write_text("DICTATION_KEY=fn+f5\n")
    monkeypatch.setattr(assistant, "OPENWHISPR_ENV", config)


def test_transcribe_routes_natively_to_dictation_hotkey(router, configured_dictation):
    intent, route, _ = asyncio.run(router.route("transcribe this"))
    assert (intent.kind, route) == ("press", "Native") and intent.keys[-1].startswith("f")


def test_click_by_text_in_a_table(router):
    table = SimpleNamespace(truncated=False, elements={5: {"role": "AXLink", "title": "Applied Security"}})
    intent, route, _ = asyncio.run(router.route("click applied security", table=table))
    assert (intent.kind, intent.text, route) == ("element", "5", "Native")


def test_open_app_then_transcribe_is_one_native_sequence(router, configured_dictation):
    intent, route, _ = asyncio.run(router.route("open Obsidian and transcribe this"))
    assert route == "Native" and intent.kind == "sequence"
    assert [s.kind for s in intent.steps] == ["open", "press"] and intent.steps[0].text == "Obsidian"


def test_place_resolves_apps_sites_and_folders(router, tmp_path):
    from freefall.assistant import place

    assert place.resolve(router, "reels") == ("url", "https://www.instagram.com/reels/")
    assert place.resolve(router, "tiktok") == ("url", "https://www.tiktok.com/")
    assert place.resolve(router, "blackboard") == ("url", "https://blackboard.durham.ac.uk/")
    assert place.resolve(router, "claude") == ("app", "Claude")
    assert place.resolve(router, "obsidian")[0] == "app" and place.resolve(router, "obsidian")[1].casefold() == "obsidian"
    assert place.parse("Open reels on the second monitor") == ("reels", "second")
    assert place.parse("open tik tok on the other screen") == ("tik tok", "other")
    assert place.parse("open blackboard on the second display") == ("blackboard", "second")


def test_placing_requests_reach_the_place_job_from_a_session(router, monkeypatch):
    from freefall.assistant import place

    calls = []

    async def fake_job(s, r, request):
        calls.append(request)

    monkeypatch.setattr(place, "job", fake_job)
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive") as (ws, s):
            for phrase in ("Yo Chat, open reels on the second monitor",
                           "Yo Chat, open Blackboard and open reels on the second monitor.",
                           "Yo Chat, open Claude on the second monitor"):
                await s.start(phrase, user=True)
                await asyncio.sleep(0.05)

    asyncio.run(asyncio.wait_for(go(), 5))
    assert len(calls) == 3 and all("second monitor" in c for c in calls), calls


def test_place_plan_chains_clauses(router):
    from freefall.assistant import place

    assert place.plan(router, "open Blackboard and open reels on the second monitor") == [
        ("open", "Blackboard"), ("place", "reels", "second")]
    assert place.plan(router, "open reels on the second monitor, then open tiktok on the main screen") == [
        ("place", "reels", "second"), ("place", "tiktok", "main")]
    assert place.plan(router, "open Blackboard") is None
    assert place.plan(router, "open reels on the second monitor and delete everything") is None

def test_local_dictation_after_open(router, monkeypatch, tmp_path):
    monkeypatch.setattr(assistant, "OPENWHISPR_ENV", tmp_path / "missing")
    monkeypatch.setattr(assistant, "current", lambda *a: router)

    async def go():
        async with client("drive", provider="openai-compatible:holo4-27b", decider="local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: False)
            await s.start("open Safari and transcribe this", user=True)
            commands = (await until(ws, "computer.commands"))["cmds"]
            assert [c["line"] for c in commands] == ['open "Safari"']
            await ack(ws, commands[0])
            await until(ws, "live.transcript", role="agent", text=assistant.DICTATION_HINT)
            assert await s.job

    asyncio.run(asyncio.wait_for(go(), 5))


def test_local_voice_routes_only_verified_owner_commands(router, monkeypatch):
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    recog = SimpleNamespace(transcribe=AsyncMock(return_value="Open Blackboard."))
    monkeypatch.setattr(session, "make_stt", lambda *_: recog)
    agent = SimpleNamespace(closed=False)
    s = SimpleNamespace(
        owner=True, live=agent, guard_tripped=lambda: False, platform="macos",
        cfg=SimpleNamespace(stt="whisper-local"), stopping=False, confirm_key=None,
        pending_prompt=lambda: None, turn_busy=lambda: False, start=AsyncMock(), emit=AsyncMock(), mode="dry-run",
    )

    def speak(text, pcm=b"\x40\x01" * 12000):
        return asyncio.run(session.Session.local_voice_command(s, agent, text, pcm))

    assert speak("What color is the sky?") is None
    s.owner = False
    assert speak("Open Blackboard.") is None
    s.owner = True
    assert "verify" in speak("Open Blackboard.", b"")
    recog.transcribe.assert_not_awaited()
    s.confirm_key = "pending"
    assert "prompt" in speak("Open Blackboard.")
    s.start.assert_not_awaited()
    s.confirm_key = None
    assert speak("Open Safari.")["outcome"] == "preview only"
    s.start.assert_awaited_once_with("Open Blackboard.", user=True)


def test_voice_conversation_and_scoped_feedback(router, monkeypatch):
    from freefall.assistant import voice_result
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    phrase = "I'd like Safari on screen."
    recog = SimpleNamespace(transcribe=AsyncMock(return_value=phrase))
    monkeypatch.setattr(session, "make_stt", lambda *_: recog)
    router.classify = AsyncMock(return_value=instant.Intent("open", text="Safari"))
    agent = SimpleNamespace(closed=False)
    s = SimpleNamespace(
        owner=True, live=agent, guard_tripped=lambda: False, platform="macos",
        cfg=SimpleNamespace(stt="whisper-local"), stopping=False, confirm_key=None,
        pending_prompt=lambda: None, turn_busy=lambda: False, emit=AsyncMock(), mode="drive", job=None,
    )

    async def finish():
        await asyncio.sleep(0)
        await session.Session.assistant_notice(s, "Opened Safari")

    async def start(text, user):
        assert user and text == phrase
        s.job = asyncio.create_task(finish())

    s.start = start

    async def exercise():
        async def speak(text):
            return await session.Session.local_voice_command(s, agent, text, b"\x40\x01" * 12000)

        assert await speak("Explain gravity.") is None
        assert await speak("Thanks!") is None
        recog.transcribe.assert_not_awaited()
        assert await speak(phrase) == "I couldn't verify the result."
        assert voice_result.current.get() is None
        router.classify = AsyncMock(side_effect=[instant.Intent("open", text="Safari"), None])
        assert await speak(phrase) is None

    asyncio.run(exercise())


@pytest.mark.parametrize("width", [512, 576])
def test_silero_uses_model_window_and_preserves_context(width):
    from freefall.assistant.wake import SpeechDetector

    np = pytest.importorskip("numpy")
    detector = SpeechDetector.__new__(SpeechDetector)
    detector.np, detector.frame, detector.step = np, width, 512
    frames = []
    detector.model = SimpleNamespace(reset=lambda: None, is_speech=lambda x: frames.append(x.copy()) or False)
    detector.reset()
    for _ in range(4):
        detector.voiced(b"\x00\x08" * 960)
    assert len(frames) == 5
    assert all(len(frame) == width for frame in frames)
    context = width - 512
    assert not frames[0][:context].any()
    assert frames[0][context:].all()
    assert frames[1].all()
    detector.reset()
    assert len(detector.pending) == context and not detector.pending.any()


@pytest.mark.parametrize("phrase,url", [
    ("Open GitHub.", "https://github.com/"),
    ("Search up github.com.", "https://www.google.com/search?q=github.com"),
])
def test_web_voice_dispatch(router, monkeypatch, phrase, url):
    from freefall.assistant.voice_result import VoiceResult, current

    monkeypatch.setattr(assistant, "current", lambda *_: router)

    async def run():
        async with client("drive") as (ws, s):
            s.capabilities.add("assistant.browser")
            feedback = VoiceResult()
            current.set(feedback)
            await s.start(phrase, user=True)
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["line"] == f'open "{url}"'
            assert "couldn't verify" in feedback.facts("drive")
            await ack(ws, cmd)
            await s.job
            target = "the search" if phrase.startswith("Search") else "the link"
            assert feedback.facts("drive") == f"I asked the browser to open {target}."

    asyncio.run(asyncio.wait_for(run(), 5))


def test_voice_badge_choice_requires_verified_number(router, monkeypatch):
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    recog = SimpleNamespace(transcribe=AsyncMock(return_value="One."))
    monkeypatch.setattr(session, "make_stt", lambda *_: recog)
    agent = SimpleNamespace(closed=False)
    s = SimpleNamespace(
        owner=True, live=agent, guard_tripped=lambda: False, platform="macos",
        cfg=SimpleNamespace(stt="whisper-local"), stopping=False, confirm_key=None,
        pending_prompt=lambda: None, turn_busy=lambda: False, start=AsyncMock(), emit=AsyncMock(),
        mode="drive", consent=True, local=False, private_capture=False, frames_held=False, target_app=None,
        picks=SimpleNamespace(waiting=True, places=[{}, {}]),
    )

    def speak():
        return asyncio.run(session.Session.local_voice_command(s, agent, "two", b"\x40\x01" * 12000))

    assert "verify" in speak()
    s.start.assert_not_awaited()
    recog.transcribe.return_value = "Two."
    speak()
    s.start.assert_awaited_once_with("Two.", user=True)


@pytest.mark.parametrize("phrase", ["Yo Chat, click the gear icon.", "wait until Settings is enabled then click Settings"])
def test_voice_screen_without_provider(router, monkeypatch, phrase):
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    monkeypatch.setattr(router, "route", AsyncMock(side_effect=AssertionError("unexpected inference route")))

    async def go():
        async with client("drive") as (ws, s):
            s.owner = True
            s.capabilities = {"ax.query"}
            s.ax_snapshot = AsyncMock(return_value=dict(
                app="Finder", windows=[[0, 0, 128, 96]], complete=True, frame=[128, 96],
                elements=[dict(role="AXButton", title="Settings", x=50, y=30, w=20, h=20, enabled=True)]))
            await s.start(phrase, user=True)
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["line"] == "click 60 40"
            await ack(ws, cmd)
            await s.job
            router.route.assert_not_awaited()

    asyncio.run(go())


@pytest.mark.parametrize("mode", ["handsfree", "ptt"])
def test_voice_latency_to_first_ack_without_content(router, monkeypatch, mode):
    from freefall.assistant import metrics
    monkeypatch.setattr(assistant, "current", lambda *a: router)
    router.settings["timings"] = True

    async def go():
        async with client("drive") as (ws, s):
            s.owner = True
            s.capabilities = {"ax.query"}
            monkeypatch.setattr(s.handsfree, "accept", AsyncMock(return_value=True))
            early = SimpleNamespace(take=AsyncMock(return_value="Yo Chat, click the gear icon"))
            await s.listen(b"", early, handsfree=True if mode == "handsfree" else None)
            assert metrics.voice.get() is None
            query = await until(ws, "ax.query")
            await send(ws, "ax.result", query_id=query["query_id"], app="PrivateApp",
                       windows=[[0, 0, 128, 96]], complete=True, frame=[128, 96],
                       elements=[dict(role="AXButton", title="Settings", x=50, y=30, w=20, h=20, enabled=True)])
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            await ack(ws, cmd)
            await s.job

    asyncio.run(go())
    path = assistant.ROOT / "logs/timings.jsonl"
    raw = path.read_text()
    assert all(secret not in raw for secret in ("PrivateApp", "Settings", "gear icon"))
    rows = [json.loads(line) for line in raw.splitlines()]
    first, = [r for r in rows if "to_send_ms" in r]
    assert first["first_ack_ms"] >= first["to_send_ms"] >= first["text_to_send_ms"] >= 0
    assert first["mode"] == mode and first["acknowledged"]
    assert any("ax_ms" in r for r in rows)
    assert f"{mode} acknowledged 1/1" in metrics.report(path)


def test_count_transcribed_routes_once_and_keep_unclassified(tmp_path):
    from freefall.assistant.metrics import report

    path = tmp_path / "timings.jsonl"
    rows = [
        dict(route="Voice", request="a", transcription_ms=10),
        dict(route="Voice", request="b", transcription_ms=20),
        dict(route="Spark", request="a", routing_ms=4),
        dict(route="Native", request="a", action="ocr_click"),
        dict(route="Spark", request="typed", outcome="done"),
    ]
    path.write_text("".join(json.dumps(row) + "\n" for row in rows))
    assert "Native 1, Local 0, Spark 0, unclassified 1" in report(path)
