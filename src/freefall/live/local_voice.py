"""Audio-only Hugging Face speech-to-speech on the same Mac."""

import asyncio
import json
from collections import deque

from websockets.asyncio.client import connect

from ..assistant import TRANSCRIBE
from .voice_guard import missed_command, safe_chat
from .base import LiveEvent
from .openai import OpenAIRealtimeBackend


def action_prompt(transcript, report):
    """Only speak the bounded result supplied by the action handler."""
    if isinstance(report, dict) and "outcome" in report:
        outcome = report["outcome"]
        if outcome == "preview only":
            target = report.get("target") if report.get("action") == "open" else None
            report = f"Dry run. I would open {target}." if target else "This is just a preview. Nothing ran."
        elif outcome == "guidance only":
            report = "Follow the steps on screen."
        elif outcome == "failed":
            report = {
                "timeout": "That took too long. I couldn't verify the result.",
                "denied": "I didn't get permission to do that.",
                "blocked": "That action was blocked.",
            }.get(report.get("reason"), "That didn't work. Check the error on screen.")
        else:
            report = "Please confirm on screen."
    if isinstance(report, str):
        return "Repeat exactly this sentence and nothing else: " + report
    return "Repeat exactly this sentence and nothing else: I couldn't verify the result."


class DirectConnection(connect):
    def process_redirect(self, exc):
        # A redirect must never move microphone traffic off loopback.
        return exc


class LocalVoice(OpenAIRealtimeBackend):
    max_fps = 0
    prefers_crops = False
    vendor = "local-voice"

    speakers = ("Aiden", "Dylan", "Eric", "Ono_Anna", "Ryan", "Serena", "Sohee", "Uncle_Fu", "Vivian")

    def __init__(self, voice="Aiden", **kw):
        if voice not in self.speakers:
            raise ValueError("Unknown local voice")
        self.voice = voice
        self._required_line = None
        self.turn = 0
        self._responses = deque()
        self._late = None
        super().__init__("local", api_key="unused", speak=True, transcribe=None, **kw)
        self.name = self.vendor
        self._mic = bytearray()
        self._in_speech = False
        self._mute_input = False
        self._dictating = False
        self._dictation_task = None
        self._utterance = b""

    def url(self):
        return "ws://127.0.0.1:18766/v1/realtime"

    async def connect(self, system, tools):
        self._cm = DirectConnection(self.url(), proxy=None, open_timeout=4, close_timeout=1)
        self._ws = await self._cm.__aenter__()
        update = self.session_update(
            "You are Yo Chat. Answer briefly in natural spoken language. "
            "Answer questions directly. Mac actions run separately. Never promise to act or claim you performed an action in conversation. Do not append verification disclaimers.", []
        )
        session = update["session"]
        session.pop("tool_choice")
        # Wait for local command routing before generating a spoken answer.
        session["audio"]["input"]["turn_detection"]["create_response"] = False
        session["audio"]["output"] = {"voice": self.voice, "format": {"type": "audio/pcm", "rate": 24000}}
        await self._send(update)
        async with asyncio.timeout(8):
            while True:
                event = json.loads(await self._ws.recv())
                if event["type"] == "session.updated":
                    return
                if event["type"] != "session.created":
                    raise ValueError("Local voice server rejected audio setup")

    def prepare_dictation(self):
        # Drop audio during command verification and while the Mac releases its mic.
        self._mic.clear()
        self._utterance = b""
        self._mute_input = True

    def start_dictation(self, session, agent):
        self.prepare_dictation()
        self._dictating = True
        task = asyncio.create_task(session.dictate_openwhispr(agent))
        self._dictation_task = task
        agent.tasks.add(task)

        def finished(done):
            agent.tasks.discard(done)
            self._dictation_task = None
            self._mute_input = False
            self._dictating = False

        task.add_done_callback(finished)

    def invalidate_turn(self):
        self.turn += 1
        if self._late:
            self._late.cancel()
            self._late = None

    async def close(self):
        self.invalidate_turn()
        task = self._dictation_task
        if task is not None:
            if not task.cancelling():
                task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await super().close()

    async def send_audio(self, pcm, rate):
        if self._mute_input:
            return
        # Keep only microphone data, never audio supplied by the model.
        if rate == self.audio_rate:
            self._mic.extend(pcm)
            limit = 48000 * (30 if self._in_speech else 2)
            if len(self._mic) > limit:
                del self._mic[:-limit]
        await super().send_audio(pcm, rate)

    async def events(self):
        # Action reports must match exactly. Never play a model's paraphrase
        # that could turn a refusal or timeout into a success.
        spoken = ""
        audio = bytearray()
        overflow = False
        sent = 0
        async for event in super().events():
            if event.kind in ("transcript_out", "audio_out"):
                if not self._responses or self._responses[0][0] != self.turn:
                    continue
                if len(spoken) > 8192:
                    overflow = True
                    continue
                spoken += event.text if event.kind == "transcript_out" else ""
                if event.kind == "audio_out":
                    overflow |= len(audio) + len(event.audio) > 48000 * 30
                    if not overflow:
                        audio.extend(event.audio)
                # The local server sends text ahead of synthesis. Release chat
                # at sentence boundaries, keeping exact action reports atomic.
                turn, required = self._responses[0]
                if not required and audio and not overflow and spoken.rstrip().endswith((".", "!", "?", "。", "！", "？")):
                    if not safe_chat(spoken):
                        overflow = True
                        audio.clear()
                        continue
                    if len(spoken) > sent:
                        yield LiveEvent("transcript_out", text=spoken[sent:])
                        sent = len(spoken)
                    for offset in range(0, len(audio), 24000):
                        if turn != self.turn:
                            break
                        yield LiveEvent("audio_out", audio=bytes(audio[offset:offset + 24000]))
                    audio.clear()
                continue
            if event.kind in ("turn_complete", "interrupted", "error", "closed"):
                # Realtime emits interrupted followed by turn_complete on cancellation.
                if event.kind == "interrupted" and self._responses:
                    self._responses[0] = (-1, None)
                    turn, required = -1, None
                else:
                    turn, required = self._responses.popleft() if self._responses else (-1, None)
                self._required_line = self._responses[-1][1] if self._responses else None
                if event.kind == "turn_complete" and turn == self.turn:
                    valid = spoken.strip() == required if required else safe_chat(spoken)
                    line = required or (spoken[sent:] if valid else "")
                    if line:
                        yield LiveEvent("transcript_out", text=line)
                    if valid and audio and not overflow and (not required or len(audio) <= 48000 * 12):
                        # Respect the transport frame limit after verifying the full transcript.
                        for offset in range(0, len(audio), 24000):
                            if turn != self.turn:
                                break
                            yield LiveEvent("audio_out", audio=bytes(audio[offset:offset + 24000]))
                    elif not sent or not valid or overflow:
                        yield LiveEvent("interrupted")
                spoken = ""
                sent = 0
                audio.clear()
                overflow = False
            if event.kind == "activity":
                if event.active:
                    self.invalidate_turn()
                    self._utterance = b""
                elif self._in_speech:
                    self._utterance = bytes(self._mic)
                    self._mic.clear()
                self._in_speech = event.active
            yield event

    async def reply(self, session, agent, transcript):
        pcm, self._utterance = self._utterance, b""
        if not transcript.strip():
            return
        if self._dictating:
            return
        self.invalidate_turn()
        turn = self.turn
        if TRANSCRIBE.fullmatch(transcript.strip()):
            self.prepare_dictation()
        try:
            status = await session.local_voice_command(agent, transcript, pcm)
            # The app routes prompt-tagged microphone frames to local Whisper
            # independently. Don't speak over the answer or report a decision
            # until the Mac has applied its countdown and verification checks.
            feedback = getattr(agent, "last_confirmation", None)
            if (isinstance(status, dict) and status.get("outcome") == "waiting for the user to confirm on screen"
                    and feedback and feedback.confirmation and session.voice_enabled() and session.job):
                job = session.job
                await asyncio.wait({job}, timeout=12)
                if job.done():
                    status = feedback.facts(session.mode)
                else:
                    status = (feedback, job)
        except Exception:
            status = "I couldn't process that command. Check Yo Chat."
        finally:
            if not self._dictating:
                self._mute_input = False
        if turn != self.turn or agent.closed or session.live is not agent:
            return
        if status is None and missed_command(transcript):
            status = "I couldn't verify that command. Please try again."
        if isinstance(status, tuple):
            feedback, job = status
            async def finish():
                await asyncio.wait({job}, timeout=90)
                if self.turn == turn and session.live is agent and not agent.closed:
                    await self.respond(transcript, feedback.facts(session.mode))
            self._late = asyncio.create_task(finish())
            return
        if status == {}:
            await session.emit("live.activity", who="agent", active=False)
            return
        await self.respond(transcript, status)

    async def respond(self, transcript, status):
        self._required_line = None
        if status is None:
            self._responses.append((self.turn, None))
            await self._send({"type": "response.create"})
        elif status:
            # Isolate the result from past instructions and future conversation.
            prompt = action_prompt(transcript, status)
            # A generated paraphrase can turn a failed or pending request into success.
            self._required_line = prompt.removeprefix("Repeat exactly this sentence and nothing else: ")
            self._responses.append((self.turn, self._required_line))
            await self._send({
                "type": "response.create",
                "response": {
                    "conversation": "none",
                    "input": [{"type": "message", "role": "user",
                               "content": [{"type": "input_text", "text": prompt}]}],
                },
            })

    async def send_frame(self, frame, note=""):
        return False


def create(model, config, **kw):
    if model:
        raise ValueError("Configure models on the local voice server")
    return LocalVoice(**kw)
