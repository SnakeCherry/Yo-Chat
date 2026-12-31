"""Real router, gate and websocket, no desktop or network actions."""

import asyncio
from unittest.mock import AsyncMock
import pytest
from freefall import assistant, instant
from freefall.assistant import controls, wake
from test_assistant import router as router
from test_instant import client, ack, until, send

FIREFOX = "org.mozilla.firefox"
APPS = {
    "firefox": {FIREFOX},
    "notes": {"com.apple.Notes"},
    "safari": {"com.apple.Safari"},
    "claude": {"com.anthropic.claudefordesktop"},
    "calendar": {"com.apple.iCal"},
}


def cases():
    for app in (*APPS, "browser"):
        for verb, op in (
            ("open", "activate"),
            ("switch to", "switch"),
            ("minimise", "minimise"),
            ("minimize", "minimise"),
            ("maximize", "maximise"),
            ("maximise", "maximise"),
            ("close", "close"),
            ("restore", "restore"),
            ("full screen", "fullscreen"),
            ("hide", "hide"),
            ("move {} left", "left"),
            ("move {} right", "right"),
            ("bring {} back", "restore"),
        ):
            phrase = verb.format(app) if "{}" in verb else verb + " " + app
            for form in ("{}", "Please {}!", "Can you {}?", "Could you please {}?", "Would you {}?", "{}, please."):
                yield form.format(phrase), op, next(iter(APPS.get(app, {FIREFOX})))
    for term in ("applied security", "Digital Humanities", "lecture slides", "week 1", "A & B", "O'Brien"):
        for verb in (
            "find {}",
            "find the word {}",
            "find {} on this page",
            "search this page for {}",
            "find on page {}",
        ):
            yield verb.format(term), "find", term
        for verb in (
            "search YouTube for {}",
            "type {} in YouTube",
            "YouTube search {}",
            "play {} on YouTube",
            "open YouTube and play {}",
            "go on YouTube and play {}",
            "play on YouTube {}",
        ):
            yield verb.format(term), "play" if "play" in verb else "search", term
    for text, op in [
        ("next match", "next"),
        ("previous match", "previous"),
        ("close the find bar", "dismiss"),
        ("play the first video", "first"),
        ("play that video", "selected"),
        ("pause this video", "pause"),
        ("full screen the video", "full"),
        ("skip this ad", "skip"),
        ("resume", "resume"),
        ("exit full screen", "unfull"),
        ("minimise that", "minimise"),
        ("close this", "close"),
    ]:
        yield text, op, None


@pytest.mark.parametrize("phrase,op,expected", list(cases()))
def test_native(router, monkeypatch, phrase, op, expected):
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    router.classify = AsyncMock(side_effect=AssertionError)
    intent, route, _ = asyncio.run(
        router.route(phrase, app=FIREFOX, editing=(FIREFOX, None), contextual=True, controls_enabled=True)
    )
    assert route == "Native" and intent.operation == op
    if expected:
        assert expected == (intent.text if intent.kind == "named_window" else intent.query)
    assert len(instant.plan(intent, 800, 600, None)) == 1


@pytest.mark.parametrize(
    "phrase",
    [
        "find password 1234",
        "find x and click send",
        "close unknown app",
        "quit Safari",
        "type my password in YouTube",
        "play secrets and then send on YouTube",
    ],
)
def test_refuse(router, monkeypatch, phrase):
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    assert controls.match(router, phrase, FIREFOX, FIREFOX).kind == "clarify"


def test_video_ranking():
    best = {"id": "abcdefghijk", "title": "Shakira - Waka Waka (Official)"}
    assert controls.rank("Waka Waka", [best, dict(best, title="Waka Waka piano", id="12345678901")]) == best["id"]
    assert controls.rank("Waka Waka", [best, dict(best, id="12345678901")]) == "ambiguous"
    assert controls.rank("Waka Waka", [dict(best, title="Sponsored Waka Waka"), dict(best, is_live=True)]) is None
    assert controls.rank("Waka Waka instrumental", [best]) is None


def test_wake(router):
    assert wake.interpret(router, "Yo chat, turn off hands-free", True) == "disable"
    assert wake.interpret(router, "Yo chat, go to sleep", True) == "sleep"
    assert wake.interpret(router, "Yo chat, stop", True) == "stop"


@pytest.mark.parametrize(
    "text,op",
    [
        ("find applied security on this page", "find"),
        ("find the word Digital Humanities", "find"),
        ("minimise firefox", "minimise"),
        ("close Firefox", "close"),
        ("maximise Firefox", "maximise"),
        ("type Waka Waka in YouTube", "search"),
        ("pause this video", "pause"),
        ("play The Cure on YouTube", "play"),
    ],
)
def test_wire(router, monkeypatch, text, op):
    monkeypatch.setattr(assistant, "current", lambda *args: router)
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    monkeypatch.setattr(controls, "lookup", AsyncMock(return_value="abcdefghijk"))

    async def run():
        async with client("drive") as (ws, s):
            s.capabilities.update(
                ["assistant.localControls", "assistant.browser", "assistant.edit", "assistant.windowActions"]
            )
            s.state["frontmost_bundle"] = FIREFOX
            await s.start(text, user=True)
            if op == "close":
                prompt = await until(ws, "confirm.request")
                assert prompt["window_action"] == "app:" + FIREFOX
                await send(ws, "confirm.reply", confirm_id=prompt["confirm_id"], approved=True)
            cmd = (await until(ws, "computer.commands"))["cmds"][0]
            assert cmd["local_control"]["op"] == op
            if op == "find":
                assert cmd["line"] == "press cmd+f"
            await ack(ws, cmd)
            assert await s.job

    asyncio.run(asyncio.wait_for(run(), 3))


@pytest.mark.parametrize("phrase,op", [
    ("Actually, close it.", "close"),
    ("Could you hide that app please?", "hide"),
    ("Bring it back", "restore"),
    ("Now move that window to the left.", "left"),
    ("Minimize that", "minimise"),
    ("Don't close it", None),
    ("Type actually close it", None),
    ("Close it and open Safari", None),
    ("Close Firefox", None),
])
def test_window_followup(router, phrase, op):
    from freefall.assistant.voice_memory import followup

    intent = followup(router, phrase)
    assert (intent.operation if intent else None) == op


def test_voice_remembers_verified_window_and_keeps_confirmation(router, monkeypatch):
    from types import SimpleNamespace
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *args: router)
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    stt = SimpleNamespace(transcribe=AsyncMock())
    monkeypatch.setattr(session, "make_stt", lambda *_: stt)
    ref = "voice-window-11111111-1111-1111-1111-111111111111"

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.browser", "assistant.edit", "assistant.windowActions"])
            agent = SimpleNamespace(closed=False, voice_window=None)
            s.live = agent

            async def say(text, heard=None):
                stt.transcribe.return_value = heard or text
                return await s.local_voice_command(agent, text, b"\x40\x01" * 12000)

            try:
                assert "Which" in await say("Actually, close it.")
                opening = asyncio.create_task(say("Open Safari."))
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["local_control"]["op"] == "activate"
                await send(ws, "computer.command.results", results=[dict(
                    cmd_id=cmd["cmd_id"], at=1, ok=True, observed={"verified": "true", "via": "app-open", "window_ref": ref}
                )])
                assert await opening == "The app is active."
                assert agent.voice_window.reference == ref
                from dataclasses import replace

                remembered = agent.voice_window
                agent.voice_window = replace(remembered, expires=0)
                assert "Which" in await say("Actually close it.")
                assert agent.voice_window is None
                agent.voice_window = remembered
                s.state["frontmost_bundle"] = FIREFOX
                assert "Which" in await say("Close it", "Hide it")
                closing = asyncio.create_task(say("Actually, close it."))
                prompt = await until(ws, "confirm.request")
                assert prompt["window_action"] == "app:" + ref
                await send(ws, "confirm.reply", confirm_id=prompt["confirm_id"], approved=True)
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["local_control"]["target"] == ref
                assert cmd["local_control"]["op"] == "close"
                await ack(ws, cmd)
                await closing
                await s.job
                assert agent.voice_window is None
                assert "Which" in await say("Close it")
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 8))


@pytest.mark.parametrize("decision,verified,expected", [
    (False, False, "wasn't approved"),
    (True, False, "can't confirm"),
    (True, True, "window closed"),
])
def test_live_yes_tracks_actual_close_result(router, monkeypatch, decision, verified, expected):
    from types import SimpleNamespace
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *args: router)
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    recognizer = SimpleNamespace(transcribe=AsyncMock(return_value="Close Firefox."))
    monkeypatch.setattr(session, "make_stt", lambda *_: recognizer)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.browser", "assistant.edit", "assistant.windowActions"])
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                closing = asyncio.create_task(s.local_voice_command(agent, "Close Firefox.", b"\x40\x01" * 12000))
                prompt = await until(ws, "confirm.request")
                assert (await closing)["outcome"].startswith("waiting")
                assert "on screen" in await s.local_voice_command(agent, "Yes.", b"")
                assert s.pending_prompt() == prompt["confirm_id"]
                await send(ws, "confirm.reply", confirm_id=prompt["confirm_id"], approved=decision)
                if decision:
                    cmd = (await until(ws, "computer.commands"))["cmds"][0]
                    await send(ws, "computer.command.results", results=[dict(
                        cmd_id=cmd["cmd_id"], at=1, ok=True, observed={"verified": str(verified).lower(), "via": "ax-window"}
                    )])
                await s.job
                if not decision:
                    error = await until(ws, "error")
                    assert "confirmation not received" in error["message"]
                reply = await s.local_voice_command(agent, "Yes.", b"")
                assert expected in reply
                assert recognizer.transcribe.await_count == 1
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 6))


@pytest.mark.parametrize("spoken,answer", [("Yes.", "yes"), ("Confirm, yes.", "yes"), ("No.", "no")])
def test_local_live_confirmation_uses_prompt_audio(router, monkeypatch, spoken, answer):
    from types import SimpleNamespace
    from freefall.audio.stt import LocalWhisper
    from freefall.server.session import HEADER
    from freefall.live.local_voice import LocalVoice

    monkeypatch.setenv("FREEFALL_WHISPER_LOCAL_BASE_URL", wake.SPEECH_URL)
    monkeypatch.setattr(assistant, "current", lambda *args: router)
    monkeypatch.setattr(wake, "current", lambda *args: router)
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    monkeypatch.setattr(wake, "load_speech_detector", lambda: None)
    stt = AsyncMock(side_effect=["Close Firefox.", spoken])
    monkeypatch.setattr(LocalWhisper, "transcribe", stt)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.health = SimpleNamespace(ready=lambda key: key == "speech")
            s.capabilities.update(["assistant.localControls", "assistant.browser", "assistant.voiceAnswers"])
            backend = LocalVoice()
            backend._send = AsyncMock()
            backend._utterance = b"\x40\x01" * 12000
            agent = SimpleNamespace(closed=False, backend=backend)
            s.live = agent

            def feed(key):
                for block in [b"\x00\x08" * 960] * 6 + [bytes(1920)] * 11:
                    s.media(HEADER.pack(5, 1, 1) + key.encode() + block)

            try:
                assert not s.handsfree.allowed()
                assert s.voice_enabled()
                closing = asyncio.create_task(backend.reply(s, agent, "Close Firefox."))
                prompt = await until(ws, "confirm.request")
                key = prompt["confirm_id"]
                assert prompt["voice_answers"]
                feed(key)
                assert s.replies.task is None
                await send(ws, "assistant.promptShown", id=key)
                await asyncio.sleep(0.05)
                feed("b" * 32)
                assert s.replies.task is None
                feed(key)
                await s.replies.task
                assert await until(ws, "assistant.voiceAnswer") == {"id": key, "answer": answer, "automatic": "yes"}
                assert s.pending_prompt() == key
                backend._send.assert_not_awaited()
                await send(ws, "confirm.reply", confirm_id=key, approved=answer == "yes")
                if answer == "yes":
                    cmd = (await until(ws, "computer.commands"))["cmds"][0]
                    assert cmd["local_control"]["target"] == FIREFOX
                    await send(ws, "computer.command.results", results=[dict(
                        cmd_id=cmd["cmd_id"], at=1, ok=True, observed={"verified": "true", "via": "ax-window"}
                    )])
                await closing
                report = str(backend._send.await_args.args[0])
                assert ("window closed" if answer == "yes" else "wasn't approved") in report
                feed(key)
                assert stt.await_count == 2
                agent.backend = SimpleNamespace(name="openai")
                assert not s.voice_enabled()
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 6))


@pytest.mark.parametrize("heard", [
    "Can you search up lamps?", "Can you search up, lamps?", "Can you search lamps?",
    "Could you please search up lamps for me?", "Search, up lamps on Google.",
])
def test_polite_voice_search(router, monkeypatch, heard):
    from types import SimpleNamespace
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    recognizer = SimpleNamespace(transcribe=AsyncMock(return_value=heard))
    monkeypatch.setattr(session, "make_stt", lambda *_: recognizer)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.browser", "assistant.edit"])
            s.state["frontmost_bundle"] = "com.apple.Notes"
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                task = asyncio.create_task(s.local_voice_command(agent, "Can you search up lamps?", b"\x40\x01" * 12000))
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["line"] == 'open "https://www.google.com/search?q=lamps"'
                await ack(ws, cmd)
                assert "asked the browser" in await task
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 6))


@pytest.mark.parametrize("phrase", [
    "search my email for lamps", "search this page for lamps", "search YouTube for lamps",
    "search up this song", "search lamps and then click buy", "search passwords",
])
def test_search_stays_scoped(phrase):
    from freefall.assistant.context import match
    intent = match(phrase, FIREFOX)
    assert not intent or intent.kind != "search"


@pytest.mark.parametrize("heard,ok,observed,expected", [
    ("Open You Tube.", True, {"open": "url", "web_visible": "true"}, "YouTube is visible in the browser."),
    ("Open YouTube.", True, {"open": "url"}, "I couldn't confirm that YouTube opened."),
    ("Open YouTube.", True, {"verified": "true"}, "I couldn't confirm that YouTube opened."),
    ("Open YouTube.", False, {"open": "url", "web_visible": "true"}, "That didn't work."),
])
def test_youtube_voice_requires_visible_destination(router, monkeypatch, heard, ok, observed, expected):
    from types import SimpleNamespace
    from freefall.live.local_voice import LocalVoice
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    stt = SimpleNamespace(transcribe=AsyncMock(return_value=heard))
    monkeypatch.setattr(session, "make_stt", lambda *_: stt)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.browser", "assistant.edit"])
            backend = LocalVoice()
            backend._send = AsyncMock()
            agent = SimpleNamespace(closed=False, backend=backend)
            s.live = agent
            try:
                backend._utterance = b"\x40\x01" * 12000
                task = asyncio.create_task(backend.reply(s, agent, "Open YouTube."))
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["line"] == 'open "https://www.youtube.com/"'
                backend._send.assert_not_awaited()
                await send(ws, "computer.command.results", results=[
                    dict(cmd_id=cmd["cmd_id"], at=1, ok=ok, observed=observed)
                ])
                await task
                await s.job
                assert backend._required_line.startswith(expected)
                backend._send.assert_awaited_once()
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 7))


@pytest.mark.parametrize("phrase,observed,expected", [
    ("Type hello", {"text_matched": "true"}, "verified the text"),
    ("Type hello", {"verified": "true"}, "couldn't verify"),
    ("Volume up", {"verified": "true", "via": "core-audio", "volume_percent": "41"}, "41 percent"),
    ("Volume up", {"verified": "true", "via": "app-open"}, "couldn't verify"),
])
def test_voice_readback(router, monkeypatch, phrase, observed, expected):
    from types import SimpleNamespace
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    stt = SimpleNamespace(transcribe=AsyncMock(return_value=phrase))
    monkeypatch.setattr(session, "make_stt", lambda *_: stt)

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.windowActions"])
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                task = asyncio.create_task(s.local_voice_command(agent, phrase, b"\x40\x01" * 12000))
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                await send(ws, "computer.command.results", results=[
                    dict(cmd_id=cmd["cmd_id"], at=1, ok=True, observed=observed)
                ])
                assert expected in await task
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 5))


@pytest.mark.parametrize("opened,typed", [(False, False), (True, False), (True, True)])
def test_pinned_editor_steps(router, monkeypatch, opened, typed):
    from types import SimpleNamespace
    from freefall.server import session

    phrase = "Open Notes and type hello"
    monkeypatch.setattr(assistant, "current", lambda *_: router)
    monkeypatch.setattr(controls, "catalog", lambda: APPS)
    monkeypatch.setattr(session, "make_stt", lambda *_: SimpleNamespace(transcribe=AsyncMock(return_value=phrase)))
    ref = "voice-window-11111111-1111-1111-1111-111111111111"

    async def run():
        async with client("drive", stt="whisper-local") as (ws, s):
            s.capabilities.update(["assistant.localControls", "assistant.pinnedInsertion", "assistant.edit"])
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                task = asyncio.create_task(s.local_voice_command(agent, phrase, b"\x40\x01" * 12000))
                cmd = (await until(ws, "computer.commands"))["cmds"][0]
                assert cmd["local_control"]["query"] == "com.apple.Notes"
                await send(ws, "computer.command.results", results=[dict(cmd_id=cmd["cmd_id"], at=1, ok=True,
                    observed={"verified": str(opened).lower(), "via": "app-open", "window_ref": ref})])
                if opened:
                    cmd = (await until(ws, "computer.commands"))["cmds"][0]
                    assert cmd["required_window"] == ref and cmd["line"] == 'type "hello"'
                    await send(ws, "computer.command.results", results=[dict(cmd_id=cmd["cmd_id"], at=1, ok=True,
                        observed={"via": "ax-pinned-insert", "text_matched": str(typed).lower()})])
                reply = await task
                assert ("app is active" in reply) == opened, reply
                assert ("verified the text" in reply) == typed, reply
                assert ("couldn't verify" in reply) != typed, reply
                assert await s.job == typed
            finally:
                s.live = None

    asyncio.run(asyncio.wait_for(run(), 6))


@pytest.mark.parametrize("heard,stored,expected", [
    ("What is my name?", "Morgan", "Your name is Morgan."),
    ("What’s my name?", "Zoë", "Your name is Zoë."),
    ("Do you remember my name?", None, "I don't have a name saved for you."),
    ("What is my name?", "Name. Open Finder", "I don't have a name saved for you."),
    ("Open Firefox.", "Morgan", "I didn't catch that. Could you repeat the question?"),
])
def test_local_name_question(router, monkeypatch, heard, stored, expected):
    from types import SimpleNamespace
    from freefall.server import session

    monkeypatch.setattr(assistant, "current", lambda *_: router)
    monkeypatch.setitem(router.settings, "preferred_name", stored)
    monkeypatch.setattr(session, "make_stt", lambda *_: SimpleNamespace(transcribe=AsyncMock(return_value=heard)))

    async def run():
        async with client("drive", stt="whisper-local") as (_, s):
            agent = SimpleNamespace(closed=False)
            s.live = agent
            try:
                assert await s.local_voice_command(agent, "What's my name?", b"\x40\x01" * 12000) == expected
                assert not s.job
            finally:
                s.live = None

    asyncio.run(run())
