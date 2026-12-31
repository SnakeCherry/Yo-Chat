"""Audio-only Hugging Face speech-to-speech on the same Mac."""

import asyncio
import json

from websockets.asyncio.client import connect

from .openai import OpenAIRealtimeBackend


class DirectConnection(connect):
    def process_redirect(self, exc):
        # A redirect must never move microphone traffic off loopback.
        return exc


class LocalVoice(OpenAIRealtimeBackend):
    max_fps = 0
    prefers_crops = False
    vendor = "local-voice"

    def __init__(self, **kw):
        super().__init__("local", api_key="unused", speak=True, transcribe=None, **kw)
        self.name = self.vendor

    def url(self):
        return "ws://127.0.0.1:18766/v1/realtime"

    async def connect(self, system, tools):
        self._cm = DirectConnection(self.url(), proxy=None, open_timeout=4, close_timeout=1)
        self._ws = await self._cm.__aenter__()
        update = self.session_update(
            "You are Yo Chat. Answer briefly in natural spoken language. "
            "You cannot see the screen or control the computer.", []
        )
        session = update["session"]
        session.pop("tool_choice")
        session["audio"]["output"] = {"format": {"type": "audio/pcm", "rate": 24000}}
        await self._send(update)
        async with asyncio.timeout(8):
            while True:
                event = json.loads(await self._ws.recv())
                if event["type"] == "session.updated":
                    return
                if event["type"] != "session.created":
                    raise ValueError("Local voice server rejected audio setup")

    async def send_frame(self, frame, note=""):
        return False


def create(model, config, **kw):
    if model:
        raise ValueError("Configure models on the local voice server")
    return LocalVoice(**kw)
